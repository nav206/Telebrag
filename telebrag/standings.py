from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from telebrag.db import Database, StandingRow
from telebrag.games.rules import rules_for

_MEDALS = ("🥇", "🥈", "🥉")


def resolve_zone(tz_name: str) -> ZoneInfo:
    """Load an IANA zone. On Windows this needs the tzdata package."""
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ZoneInfoNotFoundError(
            f"No time zone found with key {tz_name!r}. "
            "Install the tzdata package (required on Windows): pip install tzdata"
        ) from exc


def today_in_tz(tz_name: str, now: datetime | None = None) -> date:
    tz = resolve_zone(tz_name)
    current = now.astimezone(tz) if now else datetime.now(tz)
    return current.date()


def week_bounds(day: date) -> tuple[date, date]:
    """Monday–Sunday week containing *day*."""
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=6)
    return start, end


def month_bounds(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    if day.month == 12:
        end = date(day.year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(day.year, day.month + 1, 1) - timedelta(days=1)
    return start, end


def display_name(row: StandingRow) -> str:
    if row.username:
        return f"{row.display_name} (@{row.username})"
    return row.display_name


def _wordle_guess_label(row: StandingRow) -> str:
    details = row.details or {}
    if details.get("failed") or row.total_score >= 7:
        return "X/6"
    guesses = details.get("guesses")
    if guesses is None:
        guesses = row.total_score
    hard = "*" if details.get("hard_mode") else ""
    return f"{guesses}/6{hard}"


def _tiles_suffix(row: StandingRow) -> str:
    return f" · 🟩{row.greens} 🟨{row.yellows}"


def format_daily(game: str, puzzle_date: date, rows: list[StandingRow]) -> str:
    header = f"📅 {game} — {puzzle_date.isoformat()}"
    if not rows:
        return f"{header}\nNo scores yet."
    lines = [header, ""]
    rules = rules_for(game)
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        if game == "wordle":
            line = f"{prefix} {display_name(row)} — {_wordle_guess_label(row)}"
            # Show greens/yellows when they matter for reading ties (always useful).
            line += _tiles_suffix(row)
        else:
            line = f"{prefix} {display_name(row)} — {row.total_score}"
            if rules.tile_tiebreakers:
                line += _tiles_suffix(row)
        lines.append(line)
    return "\n".join(lines)


def format_period(
    title: str,
    game: str,
    start: date,
    end: date,
    rows: list[StandingRow],
) -> str:
    header = f"📊 {game} — {title} ({start.isoformat()} → {end.isoformat()})"
    if not rows:
        return f"{header}\nNo scores yet."
    rules = rules_for(game)
    lines = [header, ""]
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        avg = f"{row.average:.1f}"
        if rules.period_metric == "avg":
            line = (
                f"{prefix} {display_name(row)} — "
                f"avg {avg} · {row.days_played}d · total {row.total_score}"
            )
            if row.hard_mode_count:
                line += f" · 🔒{row.hard_mode_count}"
        else:
            line = (
                f"{prefix} {display_name(row)} — "
                f"{row.total_score} total · {row.days_played}d · avg {avg}"
            )
        if rules.tile_tiebreakers:
            line += _tiles_suffix(row)
        lines.append(line)
    return "\n".join(lines)


def build_today_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    games = db.games_with_scores(chat_id, today)
    if not games:
        return f"No scores for today ({today.isoformat()}) yet."
    blocks = [
        format_daily(game, today, db.standings_daily(chat_id, game, today))
        for game in games
    ]
    return "\n\n".join(blocks)


def build_week_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    start, end = week_bounds(today)
    games = db.games_with_scores(chat_id, start, end)
    if not games:
        return f"No scores this week ({start.isoformat()} → {end.isoformat()})."
    blocks = [
        format_period(
            "this week",
            game,
            start,
            end,
            db.standings_range(chat_id, game, start, end),
        )
        for game in games
    ]
    return "\n\n".join(blocks)


def build_month_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    start, end = month_bounds(today)
    games = db.games_with_scores(chat_id, start, end)
    if not games:
        return f"No scores this month ({start.isoformat()} → {end.isoformat()})."
    blocks = [
        format_period(
            "this month",
            game,
            start,
            end,
            db.standings_range(chat_id, game, start, end),
        )
        for game in games
    ]
    return "\n\n".join(blocks)


HELP_TEXT = """\
Telebrag — group puzzle leaderboards

Post your game result in the chat and I'll record it automatically.

Commands:
/today or /daily — standings for today's puzzle date
/week — week standings (Mon–Sun)
/month — calendar month standings
/help — this message

Games supported: maptap, wordle

Ranking:
• Maptap — higher final score is better; week/month = sum of dailies
• Wordle — fewer guesses is better; at equal guesses hard mode (*) ranks above normal, then greens/yellows. X/6 ranks last (counts as 7, no hard bonus). Week/month = avg effective guesses (hard solve = guesses − 0.5), lower better; ties by greens then yellows.

Notes:
• One score per person per game per puzzle date (first post wins).
• "Today" uses the TZ_NAME timezone (default America/Los_Angeles).
"""
