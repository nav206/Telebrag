from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Literal

from telebrag.db import Database
from telebrag.games.rules import SortDirection, rules_for
from telebrag.standings import today_in_tz
from telebrag.streaks import StreakInfo, compute_streaks

TELEGRAM_MAX_MESSAGE = 4096
_RECENT_N = 8
# Krillion icon ranks considered "rare answers" (Rare and deeper).
_KRILLION_RARE_MIN_RANK = 4


@dataclass(frozen=True)
class ResolvedPlayer:
    user_id: int
    username: str | None
    display_name: str


def _player_label(player: ResolvedPlayer) -> str:
    if player.username:
        return f"{player.display_name} (@{player.username})"
    return player.display_name


def _is_better(
    game: str, candidate: int, incumbent: int, *, kind: Literal["best", "worst"]
) -> bool:
    rules = rules_for(game)
    higher_better = rules.daily_direction == SortDirection.DESC
    if kind == "best":
        return candidate > incumbent if higher_better else candidate < incumbent
    return candidate < incumbent if higher_better else candidate > incumbent


def _format_score(game: str, score: int, details: dict | None = None) -> str:
    details = details or {}
    if game == "wordle":
        if details.get("failed") or score >= 7:
            return "X/6"
        hard = "*" if details.get("hard_mode") else ""
        guesses = details.get("guesses", score)
        return f"{guesses}/6{hard}"
    if game == "factmap":
        hints = details.get("hints")
        title = details.get("title")
        bit = str(score)
        if hints is not None:
            bit += f" 💡{hints}"
        if title:
            bit += f" {title}"
        return bit
    if game == "anthropeum":
        bit = f"{score:,}" if isinstance(score, int) else str(score)
        pct = details.get("percentile")
        if pct is not None:
            bit += f" top {pct:g}%"
        return bit
    return str(score)


def _recent_line(game: str, scores: list[tuple[date, int, dict]], n: int = _RECENT_N) -> str:
    recent = scores[-n:]
    bits = [
        f"{d.strftime('%m-%d')} {_format_score(game, score, details)}"
        for d, score, details in recent
    ]
    return " · ".join(bits)


def _best_worst(
    game: str, scores: list[tuple[date, int, dict]]
) -> tuple[tuple[date, int, dict], tuple[date, int, dict]]:
    best = scores[0]
    worst = scores[0]
    for entry in scores[1:]:
        if _is_better(game, entry[1], best[1], kind="best"):
            best = entry
        if _is_better(game, entry[1], worst[1], kind="worst"):
            worst = entry
    return best, worst


def _count_first_places(
    db: Database, chat_id: int, user_id: int, game: str, scores: list[tuple[date, int, dict]]
) -> int:
    wins = 0
    for puzzle_date, _score, _details in scores:
        rows = db.standings_daily(chat_id, game, puzzle_date)
        if rows and rows[0].user_id == user_id:
            wins += 1
    return wins


def _wordle_extras(scores: list[tuple[date, int, dict]]) -> list[str]:
    fails = sum(1 for _d, s, det in scores if det.get("failed") or s >= 7)
    solves = len(scores) - fails
    hard = sum(
        1
        for _d, s, det in scores
        if det.get("hard_mode") and not det.get("failed") and s < 7
    )
    avg = sum(s for _d, s, _det in scores) / len(scores)
    success_pct = 100.0 * solves / len(scores)
    fail_pct = 100.0 * fails / len(scores)
    dist: Counter[str] = Counter()
    for _d, s, det in scores:
        if det.get("failed") or s >= 7:
            dist["X"] += 1
        else:
            dist[str(det.get("guesses", s))] += 1
    dist_bits = []
    for key in ["1", "2", "3", "4", "5", "6", "X"]:
        if dist.get(key):
            label = "X/6" if key == "X" else f"{key}/6"
            dist_bits.append(f"{label}×{dist[key]}")
    lines = [
        f"Avg guesses: {avg:.2f} · success {success_pct:.0f}% · fail {fail_pct:.0f}%",
        f"Hard mode: {hard}",
    ]
    if dist_bits:
        lines.append("Guesses: " + " · ".join(dist_bits))
    return lines


def _krillion_extras(scores: list[tuple[date, int, dict]]) -> list[str]:
    from telebrag.games.krillion import KRILLION_RARITY_RANK

    rare = 0
    rarity_sum = 0
    for _d, _s, det in scores:
        rarity_sum += int(det.get("rarity_score") or 0)
        for icon in det.get("icons") or []:
            if KRILLION_RARITY_RANK.get(icon, 0) >= _KRILLION_RARE_MIN_RANK:
                rare += 1
    avg = sum(s for _d, s, _det in scores) / len(scores)
    return [
        f"Avg: {avg:.1f} · rarity sum {rarity_sum} · rare+ answers {rare}",
    ]


def _maptap_extras(scores: list[tuple[date, int, dict]]) -> list[str]:
    avg = sum(s for _d, s, _det in scores) / len(scores)
    total = sum(s for _d, s, _det in scores)
    return [f"Avg: {avg:.1f} · career total {total}"]


def _factmap_extras(scores: list[tuple[date, int, dict]]) -> list[str]:
    avg = sum(s for _d, s, _det in scores) / len(scores)
    total = sum(s for _d, s, _det in scores)
    hints = sum(int(det.get("hints") or 0) for _d, _s, det in scores)
    titles = Counter(
        str(det.get("title")) for _d, _s, det in scores if det.get("title")
    )
    lines = [f"Avg: {avg:.1f} · career total {total} · hints {hints}"]
    if titles:
        bits = [f"{name}×{n}" for name, n in titles.most_common()]
        lines.append("Ranks: " + " · ".join(bits))
    return lines


def _anthropeum_extras(scores: list[tuple[date, int, dict]]) -> list[str]:
    avg = sum(s for _d, s, _det in scores) / len(scores)
    total = sum(s for _d, s, _det in scores)
    greens = sum(int(det.get("greens") or 0) for _d, _s, det in scores)
    yellows = sum(int(det.get("yellows") or 0) for _d, _s, det in scores)
    reds = sum(int(det.get("reds") or 0) for _d, _s, det in scores)
    pcts = [
        float(det["percentile"])
        for _d, _s, det in scores
        if det.get("percentile") is not None
    ]
    lines = [
        f"Avg: {avg:.1f} · career total {total}",
        f"Tiles: 🟩{greens} 🟨{yellows} 🟥{reds}",
    ]
    if pcts:
        best_pct = min(pcts)  # lower % = better ("top 1%")
        avg_pct = sum(pcts) / len(pcts)
        lines.append(f"Percentile: best top {best_pct:g}% · avg top {avg_pct:.1f}%")
    return lines


def _game_section(
    db: Database,
    chat_id: int,
    user_id: int,
    game: str,
    today: date,
) -> str | None:
    scores = db.user_scores(chat_id, user_id, game)
    if not scores:
        return None
    dates = [d for d, _s, _det in scores]
    streak = compute_streaks(dates, today)
    best, worst = _best_worst(game, scores)
    wins = _count_first_places(db, chat_id, user_id, game, scores)

    lines = [
        f"—— {game} ——",
        f"Played: {len(scores)} · 🔥{streak.current} / best {streak.best}"
        + (f" · 🥇{wins}" if wins else ""),
        f"Recent: {_recent_line(game, scores)}",
        (
            f"Best: {_format_score(game, best[1], best[2])} ({best[0].isoformat()}) · "
            f"Worst: {_format_score(game, worst[1], worst[2])} ({worst[0].isoformat()})"
        ),
    ]
    if game == "wordle":
        lines.extend(_wordle_extras(scores))
    elif game == "krillion":
        lines.extend(_krillion_extras(scores))
    elif game == "factmap":
        lines.extend(_factmap_extras(scores))
    elif game == "anthropeum":
        lines.extend(_anthropeum_extras(scores))
    else:
        lines.extend(_maptap_extras(scores))
    return "\n".join(lines)


def build_report_card(
    db: Database,
    chat_id: int,
    player: ResolvedPlayer,
    tz_name: str,
) -> str:
    today = today_in_tz(tz_name)
    all_dates = db.user_puzzle_dates_any_game(chat_id, player.user_id)
    if not all_dates:
        return (
            f"No scores on file for {_player_label(player)} in this chat yet."
        )

    overall: StreakInfo = compute_streaks(all_dates, today)
    games = db.user_games(chat_id, player.user_id)

    parts = [
        f"📇 Report card — {_player_label(player)}",
        "",
        "Overall",
        (
            f"🔥 current {overall.current} · best {overall.best} · "
            f"{len(all_dates)} days played"
        ),
        "",
    ]
    for game in games:
        section = _game_section(db, chat_id, player.user_id, game, today)
        if section:
            parts.append(section)
            parts.append("")

    text = "\n".join(parts).rstrip() + "\n"
    if len(text) <= TELEGRAM_MAX_MESSAGE:
        return text
    # Truncate gracefully: drop oldest game sections first? Simpler: hard cut with note.
    keep = TELEGRAM_MAX_MESSAGE - 40
    return text[:keep].rstrip() + "\n… (truncated)"


def resolve_report_target(
    db: Database,
    chat_id: int,
    *,
    user_id: int | None = None,
    username: str | None = None,
    display_name: str | None = None,
) -> ResolvedPlayer | None:
    found = db.find_player_in_chat(
        chat_id,
        user_id=user_id,
        username=username,
        display_name=display_name,
    )
    if found is None:
        return None
    return ResolvedPlayer(user_id=found[0], username=found[1], display_name=found[2])
