from __future__ import annotations

import asyncio
import calendar
import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from telebrag.db import Database, StandingRow
from telebrag.games.rules import rules_for
from telebrag.standings import month_bounds, resolve_zone, today_in_tz

if TYPE_CHECKING:
    from telegram.ext import Application

logger = logging.getLogger(__name__)

RECAP_CHECK_SECONDS = 60
CLOSING_LINE = "good luck next month! Let the games continue :)"


def year_month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def is_final_day_of_month(day: date) -> bool:
    last = calendar.monthrange(day.year, day.month)[1]
    return day.day == last


def past_recap_clock(
    now_local: datetime, *, hour: int, minute: int
) -> bool:
    return (now_local.hour, now_local.minute) >= (hour, minute)


def best_run_length(dates: list[date]) -> int:
    """Longest consecutive-day run in a sorted unique date list."""
    if not dates:
        return 0
    unique = sorted(set(dates))
    best = run = 1
    for i in range(1, len(unique)):
        if unique[i] == unique[i - 1] + timedelta(days=1):
            run += 1
            best = max(best, run)
        else:
            run = 1
    return best


def _format_people(
    db: Database, user_ids: list[int], *, suffix: str | None = None
) -> str:
    users = db.users_by_id(user_ids)
    labels: list[str] = []
    for uid in user_ids:
        display, username = users.get(uid, (str(uid), None))
        label = f"{display} (@{username})" if username else display
        labels.append(label)
    text = ", ".join(labels)
    if suffix:
        return f"{text} ({suffix})"
    return text


def _tied_edge(
    rows: list[StandingRow], game: str, *, top: bool
) -> list[StandingRow]:
    if not rows:
        return []
    rules = rules_for(game)
    edge = rows[0] if top else rows[-1]
    primary = edge.average if rules.period_metric == "avg" else edge.total_score
    out: list[StandingRow] = []
    seq = rows if top else reversed(rows)
    for row in seq:
        value = row.average if rules.period_metric == "avg" else row.total_score
        if value == primary:
            out.append(row)
        else:
            break
    if not top:
        out.reverse()
    return out


def _edge_suffix(rows: list[StandingRow], game: str) -> str:
    rules = rules_for(game)
    row = rows[0]
    if rules.period_metric == "avg":
        return f"avg {row.average:.1f}"
    return f"{row.total_score} total"


def build_monthly_recap(
    db: Database,
    chat_id: int,
    *,
    month_day: date | None = None,
    tz_name: str = "America/Los_Angeles",
) -> str:
    """Build the 'Telebrag rights' message for the calendar month of *month_day*."""
    day = month_day or today_in_tz(tz_name)
    start, end = month_bounds(day)
    month_label = day.strftime("%B %Y")

    games = db.games_with_scores(chat_id, start, end)
    lines = [
        "Telebrag rights",
        "",
        f"📅 {month_label}",
        "",
    ]

    if not games:
        lines.append(
            f"No scores this month ({start.isoformat()} → {end.isoformat()})."
        )
        lines.append("")
        lines.append(CLOSING_LINE)
        return "\n".join(lines)

    # Most games played (score rows this month).
    counts = db.score_counts_in_range(chat_id, start, end)
    top_n = counts[0][1] if counts else 0
    most_ids = [uid for uid, n in counts if n == top_n]
    lines.append(
        f"Most games played: {_format_people(db, most_ids, suffix=str(top_n))}"
    )

    # Longest streak reached during the month (any game / calendar day).
    by_user = db.puzzle_dates_by_user_in_range(chat_id, start, end)
    streak_scores = [
        (uid, best_run_length(dates)) for uid, dates in by_user.items()
    ]
    streak_scores.sort(key=lambda t: (-t[1], t[0]))
    best_streak = streak_scores[0][1] if streak_scores else 0
    streak_ids = [uid for uid, n in streak_scores if n == best_streak]
    lines.append(
        f"Longest streak: {_format_people(db, streak_ids, suffix=f'🔥{best_streak}')}"
    )
    lines.append("")

    for game in games:
        rows = db.standings_range(chat_id, game, start, end)
        lines.append(f"Leaderboard — {game}")
        if not rows:
            lines.append("  (no scores)")
            lines.append("")
            continue
        tops = _tied_edge(rows, game, top=True)
        bottoms = _tied_edge(rows, game, top=False)
        lines.append(
            f"🥇 Top: {_format_people(db, [r.user_id for r in tops], suffix=_edge_suffix(tops, game))}"
        )
        # Only show bottom separately when it isn't the same sole group as top.
        top_ids = {r.user_id for r in tops}
        bottom_ids = {r.user_id for r in bottoms}
        if len(rows) == 1 or top_ids == bottom_ids:
            lines.append("😅 Bottom: (everyone's tied at the top)")
        else:
            lines.append(
                f"😅 Bottom: {_format_people(db, [r.user_id for r in bottoms], suffix=_edge_suffix(bottoms, game))}"
            )
        lines.append("")

    lines.append(CLOSING_LINE)
    return "\n".join(lines).rstrip() + "\n"


def should_post_recap_now(
    *,
    tz_name: str,
    recap_hour: int,
    recap_minute: int,
    now: datetime | None = None,
) -> tuple[bool, date]:
    """Return (should_post, local_today)."""
    tz = resolve_zone(tz_name)
    current = now.astimezone(tz) if now else datetime.now(tz)
    today = current.date()
    if not is_final_day_of_month(today):
        return False, today
    if not past_recap_clock(current, hour=recap_hour, minute=recap_minute):
        return False, today
    return True, today


async def post_due_monthly_recaps(application: Application) -> None:
    db: Database = application.bot_data["db"]
    tz_name: str = application.bot_data["tz_name"]
    hour: int = application.bot_data.get("recap_hour", 20)
    minute: int = application.bot_data.get("recap_minute", 0)

    due, today = should_post_recap_now(
        tz_name=tz_name, recap_hour=hour, recap_minute=minute
    )
    if not due:
        return

    ym = year_month_key(today)
    start, end = month_bounds(today)

    for chat_id, _title in db.list_chats():
        if db.monthly_recap_posted(chat_id, ym):
            continue
        games = db.games_with_scores(chat_id, start, end)
        if not games:
            # Nobody played — mark so we don't keep checking; no spam post.
            db.mark_monthly_recap_posted(chat_id, ym)
            logger.info(
                "Monthly recap skipped (no scores) for chat %s %s", chat_id, ym
            )
            continue

        text = build_monthly_recap(db, chat_id, month_day=today, tz_name=tz_name)
        try:
            await application.bot.send_message(chat_id=chat_id, text=text)
        except Exception:
            logger.exception(
                "Failed to send monthly recap to chat %s for %s", chat_id, ym
            )
            continue
        db.mark_monthly_recap_posted(chat_id, ym)
        logger.info("Posted monthly recap to chat %s for %s", chat_id, ym)


async def _recap_scheduler(application: Application) -> None:
    # Catch up immediately if we restarted on the final day after recap time.
    await post_due_monthly_recaps(application)
    while True:
        await asyncio.sleep(RECAP_CHECK_SECONDS)
        try:
            await post_due_monthly_recaps(application)
        except Exception:
            logger.exception("Monthly recap scheduler tick failed")


async def start_recap_scheduler(application: Application) -> None:
    """Application post_init hook: start the background recap loop."""
    task = asyncio.create_task(
        _recap_scheduler(application), name="telebrag-monthly-recap"
    )
    application.bot_data["recap_task"] = task
    logger.info(
        "Monthly recap scheduler started (hour=%s minute=%s tz=%s)",
        application.bot_data.get("recap_hour", 20),
        application.bot_data.get("recap_minute", 0),
        application.bot_data.get("tz_name"),
    )
