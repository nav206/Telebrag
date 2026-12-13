from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from telebrag.db import Database, StandingRow
from telebrag.games.rules import rules_for
from telebrag.streaks import StreakInfo, compute_streaks, streak_marker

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


def _krillion_suffix(row: StandingRow) -> str:
    details = row.details or {}
    icons = details.get("icons")
    if icons:
        return f" · {''.join(icons)}"
    if row.rarity_score:
        return f" · rarity {row.rarity_score}"
    return ""


def _factmap_suffix(row: StandingRow) -> str:
    details = row.details or {}
    bits: list[str] = []
    title = details.get("title")
    if title:
        bits.append(str(title))
    hints = details.get("hints", row.hints)
    bits.append(f"💡{hints}")
    return " · " + " · ".join(bits) if bits else ""


def current_streaks_for_game(
    db: Database,
    chat_id: int,
    game: str,
    today: date,
) -> dict[int, int]:
    """user_id -> current streak length for a game."""
    by_user = db.puzzle_dates_by_user(chat_id, game)
    return {
        uid: compute_streaks(dates, today).current
        for uid, dates in by_user.items()
    }


def format_daily(
    game: str,
    puzzle_date: date,
    rows: list[StandingRow],
    streaks: dict[int, int] | None = None,
) -> str:
    header = f"📅 {game} — {puzzle_date.isoformat()}"
    if not rows:
        return f"{header}\nNo scores yet."
    streaks = streaks or {}
    lines = [header, ""]
    rules = rules_for(game)
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        name = display_name(row) + streak_marker(streaks.get(row.user_id, 0))
        if game == "wordle":
            line = f"{prefix} {name} — {_wordle_guess_label(row)}"
            line += _tiles_suffix(row)
        elif game == "krillion":
            line = f"{prefix} {name} — {row.total_score}"
            line += _krillion_suffix(row)
        elif game == "factmap":
            line = f"{prefix} {name} — {row.total_score}"
            line += _factmap_suffix(row)
        elif game == "anthropeum":
            line = (
                f"{prefix} {name} — {row.total_score}"
                f" · 🟩{row.greens} 🟨{row.yellows} 🟥{row.reds}"
            )
        else:
            line = f"{prefix} {name} — {row.total_score}"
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
    streaks: dict[int, int] | None = None,
) -> str:
    header = f"📊 {game} — {title} ({start.isoformat()} → {end.isoformat()})"
    if not rows:
        return f"{header}\nNo scores yet."
    streaks = streaks or {}
    rules = rules_for(game)
    lines = [header, ""]
    for i, row in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        name = display_name(row) + streak_marker(streaks.get(row.user_id, 0))
        avg = f"{row.average:.1f}"
        if rules.period_metric == "avg":
            line = (
                f"{prefix} {name} — "
                f"avg {avg} · {row.days_played}d · total {row.total_score}"
            )
            if row.hard_mode_count:
                line += f" · 🔒{row.hard_mode_count}"
        else:
            line = (
                f"{prefix} {name} — "
                f"{row.total_score} total · {row.days_played}d · avg {avg}"
            )
        if rules.tile_tiebreakers:
            line += _tiles_suffix(row)
            if game == "anthropeum" or row.reds:
                line += f" 🟥{row.reds}"
        elif rules.rarity_tiebreakers and row.rarity_score:
            line += f" · rarity {row.rarity_score}"
        elif rules.hint_tiebreakers:
            line += f" · 💡{row.hints}"
        lines.append(line)
    return "\n".join(lines)


def format_streaks_board(
    game: str,
    rows: list[tuple[str, StreakInfo]],
) -> str:
    """rows: (display label, StreakInfo), already sorted."""
    header = f"🔥 {game} streaks"
    if not rows:
        return f"{header}\nNo scores yet."
    lines = [header, ""]
    for i, (label, info) in enumerate(rows):
        prefix = _MEDALS[i] if i < 3 else f"{i + 1}."
        if info.current >= 2:
            current_bit = f"🔥{info.current}"
        else:
            current_bit = f"current {info.current}"
        lines.append(f"{prefix} {label} — {current_bit} · best {info.best}")
    return "\n".join(lines)


def build_daily_message(
    db: Database,
    chat_id: int,
    tz_name: str,
    puzzle_date: date,
    *,
    label: str = "today",
) -> str:
    """Standings for a single puzzle date (shared by /today and /yesterday)."""
    today = today_in_tz(tz_name)
    games = db.games_with_scores(chat_id, puzzle_date)
    if not games:
        return f"No scores for {label} ({puzzle_date.isoformat()}) yet."
    blocks = []
    for game in games:
        # Streak markers use the live calendar "today", same as /week and /month.
        streaks = current_streaks_for_game(db, chat_id, game, today)
        blocks.append(
            format_daily(
                game,
                puzzle_date,
                db.standings_daily(chat_id, game, puzzle_date),
                streaks=streaks,
            )
        )
    return "\n\n".join(blocks)


def build_today_message(db: Database, chat_id: int, tz_name: str) -> str:
    return build_daily_message(
        db, chat_id, tz_name, today_in_tz(tz_name), label="today"
    )


def build_yesterday_message(db: Database, chat_id: int, tz_name: str) -> str:
    yesterday = today_in_tz(tz_name) - timedelta(days=1)
    return build_daily_message(
        db, chat_id, tz_name, yesterday, label="yesterday"
    )


def build_week_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    start, end = week_bounds(today)
    games = db.games_with_scores(chat_id, start, end)
    if not games:
        return f"No scores this week ({start.isoformat()} → {end.isoformat()})."
    blocks = []
    for game in games:
        streaks = current_streaks_for_game(db, chat_id, game, today)
        blocks.append(
            format_period(
                "this week",
                game,
                start,
                end,
                db.standings_range(chat_id, game, start, end),
                streaks=streaks,
            )
        )
    return "\n\n".join(blocks)


def build_month_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    start, end = month_bounds(today)
    games = db.games_with_scores(chat_id, start, end)
    if not games:
        return f"No scores this month ({start.isoformat()} → {end.isoformat()})."
    blocks = []
    for game in games:
        streaks = current_streaks_for_game(db, chat_id, game, today)
        blocks.append(
            format_period(
                "this month",
                game,
                start,
                end,
                db.standings_range(chat_id, game, start, end),
                streaks=streaks,
            )
        )
    return "\n\n".join(blocks)


def build_streaks_message(db: Database, chat_id: int, tz_name: str) -> str:
    today = today_in_tz(tz_name)
    games = db.games_in_chat(chat_id)
    if not games:
        return "No scores recorded in this chat yet."
    blocks: list[str] = []
    for game in games:
        by_user = db.puzzle_dates_by_user(chat_id, game)
        users = db.users_by_id(list(by_user.keys()))
        scored: list[tuple[str, StreakInfo, int]] = []
        for uid, dates in by_user.items():
            info = compute_streaks(dates, today)
            display, username = users.get(uid, (str(uid), None))
            label = f"{display} (@{username})" if username else display
            scored.append((label, info, uid))
        scored.sort(key=lambda t: (-t[1].current, -t[1].best, t[0].lower()))
        blocks.append(
            format_streaks_board(game, [(label, info) for label, info, _ in scored])
        )
    return "\n\n".join(blocks)


HELP_TEXT = """\
Telebrag — group puzzle leaderboards

Post your game result in the chat and I'll record it automatically.

Commands:
/today or /daily — standings for today's puzzle date
/yesterday — standings for yesterday's puzzle date
/week — week standings (Mon–Sun)
/month — calendar month standings
/streaks — current and best daily streaks per game
/reportcard [@user] — player report card (mention, reply, or yourself)
/add — reply to a missed score to record it (poster or admin)
/scrape — admin: import scores from a Telegram Desktop JSON export
/help — this message

Missed / forwarded scores:
• Forward a score into the group — credited to the original author (not the forwarder).
• Or reply to a score with /add (original poster or a chat admin).
• Privacy-hidden forwards need a matching known display name; otherwise ask that person to post or /add.
• Admins: /scrape → pick a time window → upload result.json (Export chat history, JSON, no media).

Games supported: maptap, wordle, krillion, factmap, anthropeum

Ranking:
• Maptap — higher final score is better; week/month = sum of dailies
• Wordle — fewer guesses is better; at equal guesses hard mode (*) ranks above normal, then greens/yellows. X/6 ranks last (counts as 7, no hard bonus). Week/month = avg effective guesses (hard solve = guesses − 0.5), lower better; ties by greens then yellows.
• Krillion — higher total is better; at equal totals, higher rarity_score wins (sum of icon rarity ranks). Week/month = sum of dailies; ties by rarity then days played.
• FactMap — higher total is better; at equal totals, fewer 💡 hints wins. Week/month = sum of dailies; ties by fewer hints then days played.
• Anthropeum — higher score is better; ties → more greens, then more yellows, then fewer reds. Week/month = sum; same tile tie-breaks.

Streaks:
• Per game (Maptap, Wordle, Krillion, FactMap, and Anthropeum counted separately).
• Consecutive puzzle days in TZ_NAME; still alive if you played today or yesterday.
• Standings show 🔥N next to a name when current streak is 2+.

Notes:
• One score per person per game per puzzle date (first post wins).
• "Today" uses the TZ_NAME timezone (default America/Los_Angeles).
"""
