from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator

from telebrag.games.rules import StandingsRules, rules_for


SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    chat_id     INTEGER PRIMARY KEY,
    title       TEXT,
    -- Reserved for future named leagues / join codes.
    join_code   TEXT UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    username    TEXT,
    display_name TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS scores (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    game        TEXT NOT NULL,
    puzzle_date TEXT NOT NULL,  -- ISO date YYYY-MM-DD
    final_score INTEGER NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    message_id  INTEGER NOT NULL,
    raw_text    TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (chat_id) REFERENCES chats(chat_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    UNIQUE (chat_id, user_id, game, puzzle_date)
);

CREATE INDEX IF NOT EXISTS idx_scores_chat_game_date
    ON scores (chat_id, game, puzzle_date);

CREATE TABLE IF NOT EXISTS monthly_recaps (
    chat_id     INTEGER NOT NULL,
    year_month  TEXT NOT NULL,  -- YYYY-MM in TZ_NAME
    posted_at   TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (chat_id, year_month),
    FOREIGN KEY (chat_id) REFERENCES chats(chat_id)
);
"""


@dataclass(frozen=True)
class StandingRow:
    user_id: int
    display_name: str
    username: str | None
    total_score: int
    days_played: int
    average: float
    greens: int = 0
    yellows: int = 0
    reds: int = 0
    rarity_score: int = 0
    hints: int = 0
    hard_mode_count: int = 0
    details: dict | None = None


# JSON true/1 for hard_mode on a non-failure solve.
_HARD_SOLVE = """(
    s.final_score < 7
    AND COALESCE(json_extract(s.details_json, '$.failed'), 0) NOT IN (1, 'true')
    AND COALESCE(json_extract(s.details_json, '$.hard_mode'), 0) IN (1, 'true')
)"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self.connection() as conn:
            conn.executescript(SCHEMA)

    def upsert_chat(self, chat_id: int, title: str | None) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO chats (chat_id, title) VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    title = COALESCE(excluded.title, chats.title)
                """,
                (chat_id, title),
            )

    def upsert_user(
        self,
        user_id: int,
        username: str | None,
        display_name: str,
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, username, display_name)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    display_name = excluded.display_name,
                    updated_at = datetime('now')
                """,
                (user_id, username, display_name),
            )

    def insert_score(
        self,
        *,
        chat_id: int,
        user_id: int,
        game: str,
        puzzle_date: date,
        final_score: int,
        details: dict,
        message_id: int,
        raw_text: str,
    ) -> bool:
        """Insert a score. Returns True if inserted, False if duplicate (kept first)."""
        try:
            with self.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO scores (
                        chat_id, user_id, game, puzzle_date, final_score,
                        details_json, message_id, raw_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chat_id,
                        user_id,
                        game,
                        puzzle_date.isoformat(),
                        final_score,
                        json.dumps(details),
                        message_id,
                        raw_text,
                    ),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def standings_daily(
        self,
        chat_id: int,
        game: str,
        puzzle_date: date,
    ) -> list[StandingRow]:
        rules = rules_for(game)
        order = _daily_order_sql(rules)
        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    s.user_id,
                    u.display_name,
                    u.username,
                    s.final_score AS total_score,
                    1 AS days_played,
                    CAST(s.final_score AS REAL) AS average,
                    COALESCE(CAST(json_extract(s.details_json, '$.greens') AS INTEGER), 0) AS greens,
                    COALESCE(CAST(json_extract(s.details_json, '$.yellows') AS INTEGER), 0) AS yellows,
                    COALESCE(CAST(json_extract(s.details_json, '$.reds') AS INTEGER), 0) AS reds,
                    COALESCE(CAST(json_extract(s.details_json, '$.rarity_score') AS INTEGER), 0) AS rarity_score,
                    COALESCE(CAST(json_extract(s.details_json, '$.hints') AS INTEGER), 0) AS hints,
                    s.details_json
                FROM scores s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.chat_id = ? AND s.game = ? AND s.puzzle_date = ?
                ORDER BY {order}
                """,
                (chat_id, game, puzzle_date.isoformat()),
            ).fetchall()
        return [_row_to_standing(r, include_details=True) for r in rows]

    def standings_range(
        self,
        chat_id: int,
        game: str,
        start: date,
        end: date,
    ) -> list[StandingRow]:
        """Period standings using per-game aggregation and sort direction."""
        rules = rules_for(game)
        order = _period_order_sql(rules)
        average_expr = _period_average_sql(rules)
        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    s.user_id,
                    u.display_name,
                    u.username,
                    SUM(s.final_score) AS total_score,
                    COUNT(*) AS days_played,
                    {average_expr} AS average,
                    COALESCE(SUM(CAST(json_extract(s.details_json, '$.greens') AS INTEGER)), 0) AS greens,
                    COALESCE(SUM(CAST(json_extract(s.details_json, '$.yellows') AS INTEGER)), 0) AS yellows,
                    COALESCE(SUM(CAST(json_extract(s.details_json, '$.reds') AS INTEGER)), 0) AS reds,
                    COALESCE(SUM(CAST(json_extract(s.details_json, '$.rarity_score') AS INTEGER)), 0) AS rarity_score,
                    COALESCE(SUM(CAST(json_extract(s.details_json, '$.hints') AS INTEGER)), 0) AS hints,
                    COALESCE(SUM(CASE WHEN {_HARD_SOLVE} THEN 1 ELSE 0 END), 0) AS hard_mode_count
                FROM scores s
                JOIN users u ON u.user_id = s.user_id
                WHERE s.chat_id = ?
                  AND s.game = ?
                  AND s.puzzle_date >= ?
                  AND s.puzzle_date <= ?
                GROUP BY s.user_id
                ORDER BY {order}
                """,
                (chat_id, game, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [_row_to_standing(r) for r in rows]

    def games_with_scores(
        self,
        chat_id: int,
        start: date,
        end: date | None = None,
    ) -> list[str]:
        end = end or start
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT game FROM scores
                WHERE chat_id = ?
                  AND puzzle_date >= ?
                  AND puzzle_date <= ?
                ORDER BY game
                """,
                (chat_id, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [r["game"] for r in rows]

    def games_in_chat(self, chat_id: int) -> list[str]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT game FROM scores
                WHERE chat_id = ?
                ORDER BY game
                """,
                (chat_id,),
            ).fetchall()
        return [r["game"] for r in rows]

    def puzzle_dates_by_user(
        self,
        chat_id: int,
        game: str,
    ) -> dict[int, list[date]]:
        """Map user_id -> sorted unique puzzle dates for a chat/game."""
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT user_id, puzzle_date
                FROM scores
                WHERE chat_id = ? AND game = ?
                ORDER BY user_id, puzzle_date
                """,
                (chat_id, game),
            ).fetchall()
        out: dict[int, list[date]] = {}
        for row in rows:
            uid = int(row["user_id"])
            out.setdefault(uid, []).append(date.fromisoformat(row["puzzle_date"]))
        return out

    def users_by_id(self, user_ids: list[int]) -> dict[int, tuple[str, str | None]]:
        """Map user_id -> (display_name, username)."""
        if not user_ids:
            return {}
        placeholders = ",".join("?" for _ in user_ids)
        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT user_id, display_name, username
                FROM users
                WHERE user_id IN ({placeholders})
                """,
                tuple(user_ids),
            ).fetchall()
        return {
            int(r["user_id"]): (r["display_name"], r["username"])
            for r in rows
        }

    def find_users_by_display_name(
        self, display_name: str
    ) -> list[tuple[int, str | None, str]]:
        """Case-insensitive exact match on stored display_name. Returns (id, username, display_name)."""
        needle = display_name.strip()
        if not needle:
            return []
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT user_id, username, display_name
                FROM users
                WHERE lower(display_name) = lower(?)
                """,
                (needle,),
            ).fetchall()
        return [
            (int(r["user_id"]), r["username"], r["display_name"])
            for r in rows
        ]

    def find_users_by_username(
        self, username: str
    ) -> list[tuple[int, str | None, str]]:
        """Case-insensitive match on stored username (with or without leading @)."""
        needle = username.strip().lstrip("@")
        if not needle:
            return []
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT user_id, username, display_name
                FROM users
                WHERE username IS NOT NULL AND lower(username) = lower(?)
                """,
                (needle,),
            ).fetchall()
        return [
            (int(r["user_id"]), r["username"], r["display_name"])
            for r in rows
        ]

    def user_has_scores(self, chat_id: int, user_id: int) -> bool:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM scores
                WHERE chat_id = ? AND user_id = ?
                LIMIT 1
                """,
                (chat_id, user_id),
            ).fetchone()
        return row is not None

    def find_player_in_chat(
        self,
        chat_id: int,
        *,
        user_id: int | None = None,
        username: str | None = None,
        display_name: str | None = None,
    ) -> tuple[int, str | None, str] | None:
        """Resolve a player who has scores in this chat.

        Preference: exact user_id → username → display name.
        Returns (user_id, username, display_name) or None.
        """
        if user_id is not None:
            if self.user_has_scores(chat_id, user_id):
                info = self.users_by_id([user_id]).get(user_id)
                if info:
                    return (user_id, info[1], info[0])
            return None

        candidates: list[tuple[int, str | None, str]] = []
        if username:
            candidates = self.find_users_by_username(username)
        if not candidates and display_name:
            candidates = self.find_users_by_display_name(display_name)
        if not candidates and username:
            # Fall back: treat the token as a display name when no username match.
            candidates = self.find_users_by_display_name(username.lstrip("@"))

        in_chat = [c for c in candidates if self.user_has_scores(chat_id, c[0])]
        if len(in_chat) == 1:
            return in_chat[0]
        if len(in_chat) > 1:
            # Prefer exact username match if multiple display-name hits.
            return in_chat[0]
        return None

    def user_games(self, chat_id: int, user_id: int) -> list[str]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT game FROM scores
                WHERE chat_id = ? AND user_id = ?
                ORDER BY game
                """,
                (chat_id, user_id),
            ).fetchall()
        return [r["game"] for r in rows]

    def user_puzzle_dates_any_game(self, chat_id: int, user_id: int) -> list[date]:
        """Sorted unique puzzle dates where the user logged any game."""
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT puzzle_date FROM scores
                WHERE chat_id = ? AND user_id = ?
                ORDER BY puzzle_date
                """,
                (chat_id, user_id),
            ).fetchall()
        return [date.fromisoformat(r["puzzle_date"]) for r in rows]

    def user_scores(
        self,
        chat_id: int,
        user_id: int,
        game: str,
    ) -> list[tuple[date, int, dict]]:
        """Scores for one user/game, oldest first. Each item: (puzzle_date, final_score, details)."""
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT puzzle_date, final_score, details_json
                FROM scores
                WHERE chat_id = ? AND user_id = ? AND game = ?
                ORDER BY puzzle_date ASC, created_at ASC
                """,
                (chat_id, user_id, game),
            ).fetchall()
        out: list[tuple[date, int, dict]] = []
        for r in rows:
            details = json.loads(r["details_json"]) if r["details_json"] else {}
            out.append(
                (date.fromisoformat(r["puzzle_date"]), int(r["final_score"]), details)
            )
        return out

    def list_chats(self) -> list[tuple[int, str | None]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT chat_id, title FROM chats ORDER BY chat_id"
            ).fetchall()
        return [(int(r["chat_id"]), r["title"]) for r in rows]

    def score_counts_in_range(
        self, chat_id: int, start: date, end: date
    ) -> list[tuple[int, int]]:
        """(user_id, score_count) for scores in [start, end], highest count first."""
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT user_id, COUNT(*) AS n
                FROM scores
                WHERE chat_id = ?
                  AND puzzle_date >= ?
                  AND puzzle_date <= ?
                GROUP BY user_id
                ORDER BY n DESC, user_id ASC
                """,
                (chat_id, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [(int(r["user_id"]), int(r["n"])) for r in rows]

    def puzzle_dates_by_user_in_range(
        self, chat_id: int, start: date, end: date
    ) -> dict[int, list[date]]:
        """Any-game unique puzzle dates per user within [start, end]."""
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT user_id, puzzle_date
                FROM scores
                WHERE chat_id = ?
                  AND puzzle_date >= ?
                  AND puzzle_date <= ?
                ORDER BY user_id, puzzle_date
                """,
                (chat_id, start.isoformat(), end.isoformat()),
            ).fetchall()
        out: dict[int, list[date]] = {}
        for row in rows:
            uid = int(row["user_id"])
            d = date.fromisoformat(row["puzzle_date"])
            dates = out.setdefault(uid, [])
            if not dates or dates[-1] != d:
                dates.append(d)
        return out

    def monthly_recap_posted(self, chat_id: int, year_month: str) -> bool:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM monthly_recaps
                WHERE chat_id = ? AND year_month = ?
                """,
                (chat_id, year_month),
            ).fetchone()
        return row is not None

    def mark_monthly_recap_posted(self, chat_id: int, year_month: str) -> bool:
        """Record that the monthly recap was posted. Returns True if newly marked."""
        try:
            with self.connection() as conn:
                conn.execute(
                    """
                    INSERT INTO monthly_recaps (chat_id, year_month)
                    VALUES (?, ?)
                    """,
                    (chat_id, year_month),
                )
            return True
        except sqlite3.IntegrityError:
            return False



def _daily_order_sql(rules: StandingsRules) -> str:
    parts = [f"s.final_score {rules.daily_direction.value}"]
    if rules.hard_mode_daily_tiebreak:
        # Prefer hard-mode solves at equal guesses; failures get no hard boost.
        parts.append(f"CASE WHEN {_HARD_SOLVE} THEN 1 ELSE 0 END DESC")
    if rules.tile_tiebreakers:
        parts.append(
            "COALESCE(CAST(json_extract(s.details_json, '$.greens') AS INTEGER), 0) DESC"
        )
        parts.append(
            "COALESCE(CAST(json_extract(s.details_json, '$.yellows') AS INTEGER), 0) DESC"
        )
        # Fewer reds is better (Anthropeum); Wordle leaves reds at 0.
        parts.append(
            "COALESCE(CAST(json_extract(s.details_json, '$.reds') AS INTEGER), 0) ASC"
        )
    if rules.rarity_tiebreakers:
        parts.append(
            "COALESCE(CAST(json_extract(s.details_json, '$.rarity_score') AS INTEGER), 0) DESC"
        )
    if rules.hint_tiebreakers:
        parts.append(
            "COALESCE(CAST(json_extract(s.details_json, '$.hints') AS INTEGER), 0) ASC"
        )
    parts.append("s.created_at ASC")
    return ", ".join(parts)


def _period_average_sql(rules: StandingsRules) -> str:
    if rules.period_hard_mode_bonus is None:
        return "AVG(s.final_score)"
    bonus = float(rules.period_hard_mode_bonus)
    # Controlled float constant only — not user input.
    return f"""AVG(
        CASE
            WHEN {_HARD_SOLVE} THEN s.final_score - {bonus}
            ELSE s.final_score
        END
    )"""


def _period_order_sql(rules: StandingsRules) -> str:
    primary = "average" if rules.period_metric == "avg" else "total_score"
    parts = [f"{primary} {rules.period_direction.value}"]
    if rules.tile_tiebreakers:
        parts.append("greens DESC")
        parts.append("yellows DESC")
        parts.append("reds ASC")
    elif rules.rarity_tiebreakers:
        parts.append("rarity_score DESC")
        parts.append("days_played DESC")
    elif rules.hint_tiebreakers:
        parts.append("hints ASC")
        parts.append("days_played DESC")
    elif rules.period_metric == "sum":
        parts.append("days_played DESC")
        parts.append("average DESC")
    else:
        parts.append("days_played DESC")
    return ", ".join(parts)


def _row_to_standing(row: sqlite3.Row, include_details: bool = False) -> StandingRow:
    keys = row.keys()
    details = None
    if include_details and "details_json" in keys and row["details_json"]:
        details = json.loads(row["details_json"])
    return StandingRow(
        user_id=row["user_id"],
        display_name=row["display_name"],
        username=row["username"],
        total_score=int(row["total_score"]),
        days_played=int(row["days_played"]),
        average=float(row["average"]),
        greens=int(row["greens"]) if "greens" in keys and row["greens"] is not None else 0,
        yellows=int(row["yellows"]) if "yellows" in keys and row["yellows"] is not None else 0,
        reds=int(row["reds"]) if "reds" in keys and row["reds"] is not None else 0,
        rarity_score=(
            int(row["rarity_score"])
            if "rarity_score" in keys and row["rarity_score"] is not None
            else 0
        ),
        hints=int(row["hints"]) if "hints" in keys and row["hints"] is not None else 0,
        hard_mode_count=(
            int(row["hard_mode_count"])
            if "hard_mode_count" in keys and row["hard_mode_count"] is not None
            else 0
        ),
        details=details,
    )
