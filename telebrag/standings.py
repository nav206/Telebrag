from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from telebrag.db import Database, StandingRow

_MEDALS = ("🥇", "🥈", "🥉")


def today_in_tz(tz_name: str, now: datetime | None = None) -> date:
    tz = ZoneInfo(tz_name)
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


def format_daily(game: str, puzzle_date: date, rows: list[StandingRow]) -> str:
    header = f"📅 {game} — {puzzle_date.isoformat()}"
    if not rows:
        return f"{header}\nNo scores yet."
    lines = [header, ""]
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        lines.append(f"{prefix} {display_name(row)} — {row.total_score}")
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
    lines = [header, ""]
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        avg = f"{row.average:.1f}"
        lines.append(
            f"{prefix} {display_name(row)} — "
            f"{row.total_score} total · {row.days_played}d · avg {avg}"
        )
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
/week — week standings (Mon–Sun): total of daily scores, days played, average
/month — calendar month standings (same ranking)
/help — this message

Games supported: maptap

Notes:
• One score per person per game per puzzle date (first post wins).
• "Today" uses the TZ_NAME timezone (default America/Los_Angeles).
• Week/month rank by sum of daily final scores.
"""
