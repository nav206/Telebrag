from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from telegram.constants import ChatMemberStatus, ChatType

from telebrag.db import Database
from telebrag.handlers import recap_command
from telebrag.recap import (
    CLOSING_LINE,
    best_run_length,
    build_monthly_recap,
    is_final_day_of_month,
    past_recap_clock,
    post_due_monthly_recaps,
    should_post_recap_now,
    year_month_key,
)

CHAT = -10077
TZ = "America/Los_Angeles"


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "recap.db")
    database.upsert_chat(CHAT, "league")
    database.upsert_user(1, "alice", "Alice")
    database.upsert_user(2, "bob", "Bob")
    database.upsert_user(3, "carol", "Carol")
    return database


def _add(db, uid, game, day, score, msg=1, details=None):
    db.insert_score(
        chat_id=CHAT,
        user_id=uid,
        game=game,
        puzzle_date=day,
        final_score=score,
        details=details or {},
        message_id=msg,
        raw_text="x",
    )


def test_final_day_and_clock_helpers():
    assert is_final_day_of_month(date(2026, 12, 31))
    assert not is_final_day_of_month(date(2026, 12, 30))
    assert is_final_day_of_month(date(2026, 2, 28))  # 2026 not leap
    assert year_month_key(date(2026, 12, 31)) == "2026-12"

    noon = datetime(2026, 12, 31, 12, 0, tzinfo=ZoneInfo(TZ))
    assert not past_recap_clock(noon, hour=20, minute=0)
    evening = datetime(2026, 12, 31, 20, 0, tzinfo=ZoneInfo(TZ))
    assert past_recap_clock(evening, hour=20, minute=0)
    assert past_recap_clock(
        datetime(2026, 12, 31, 20, 5, tzinfo=ZoneInfo(TZ)), hour=20, minute=0
    )


def test_should_post_recap_now():
    due, day = should_post_recap_now(
        tz_name=TZ,
        recap_hour=20,
        recap_minute=0,
        now=datetime(2026, 12, 31, 20, 1, tzinfo=ZoneInfo(TZ)),
    )
    assert due and day == date(2026, 12, 31)

    early, _ = should_post_recap_now(
        tz_name=TZ,
        recap_hour=20,
        recap_minute=0,
        now=datetime(2026, 12, 31, 19, 59, tzinfo=ZoneInfo(TZ)),
    )
    assert not early

    mid, _ = should_post_recap_now(
        tz_name=TZ,
        recap_hour=20,
        recap_minute=0,
        now=datetime(2026, 12, 15, 21, 0, tzinfo=ZoneInfo(TZ)),
    )
    assert not mid


def test_best_run_length():
    assert best_run_length([]) == 0
    assert best_run_length([date(2026, 12, 1)]) == 1
    assert (
        best_run_length(
            [
                date(2026, 12, 1),
                date(2026, 12, 2),
                date(2026, 12, 3),
                date(2026, 12, 5),
                date(2026, 12, 6),
            ]
        )
        == 3
    )


def test_build_monthly_recap_content_and_ties(db):
    # December 2026 activity
    _add(db, 1, "maptap", date(2026, 12, 1), 100, msg=1)
    _add(db, 1, "maptap", date(2026, 12, 2), 200, msg=2)
    _add(db, 1, "wordle", date(2026, 12, 2), 3, msg=3, details={"guesses": 3})
    # Bob: fewer games, longer streak window
    _add(db, 2, "maptap", date(2026, 12, 10), 50, msg=4)
    _add(db, 2, "maptap", date(2026, 12, 11), 50, msg=5)
    _add(db, 2, "maptap", date(2026, 12, 12), 50, msg=6)
    _add(db, 2, "maptap", date(2026, 12, 13), 50, msg=7)
    # Carol tied with Alice on maptap total? Alice 300, give Carol 300
    _add(db, 3, "maptap", date(2026, 12, 20), 300, msg=8)

    text = build_monthly_recap(
        db, CHAT, month_day=date(2026, 12, 31), tz_name=TZ
    )
    assert text.startswith("Telebrag rights")
    assert "December 2026" in text
    assert CLOSING_LINE in text
    assert "Most games played: Bob (@bob) (4)" in text
    assert "Longest streak: Bob (@bob) (🔥4)" in text
    assert "Leaderboard — maptap" in text
    assert "🥇 Top:" in text
    # Alice 300 and Carol 300 are co-leaders on maptap
    top_line = next(line for line in text.splitlines() if line.startswith("🥇 Top:"))
    assert "Alice" in top_line and "Carol" in top_line
    assert "😅 Bottom:" in text and "Bob" in text
    assert "Leaderboard — wordle" in text


def test_empty_month_note(db):
    text = build_monthly_recap(
        db, CHAT, month_day=date(2026, 11, 30), tz_name=TZ
    )
    assert "No scores this month" in text
    assert CLOSING_LINE in text


def test_marker_idempotent(db):
    assert not db.monthly_recap_posted(CHAT, "2026-12")
    assert db.mark_monthly_recap_posted(CHAT, "2026-12")
    assert db.monthly_recap_posted(CHAT, "2026-12")
    assert not db.mark_monthly_recap_posted(CHAT, "2026-12")


@pytest.mark.asyncio
async def test_post_due_posts_once_and_skips_empty(db, monkeypatch):
    _add(db, 1, "maptap", date(2026, 12, 1), 100, msg=1)
    empty_chat = -10088
    db.upsert_chat(empty_chat, "quiet")

    send = AsyncMock()
    app = SimpleNamespace(
        bot=SimpleNamespace(send_message=send),
        bot_data={
            "db": db,
            "tz_name": TZ,
            "recap_hour": 20,
            "recap_minute": 0,
        },
    )

    monkeypatch.setattr(
        "telebrag.recap.should_post_recap_now",
        lambda **kwargs: (True, date(2026, 12, 31)),
    )

    await post_due_monthly_recaps(app)
    assert send.await_count == 1
    posted_text = send.await_args.kwargs["text"]
    assert posted_text.startswith("Telebrag rights")
    assert db.monthly_recap_posted(CHAT, "2026-12")
    assert db.monthly_recap_posted(empty_chat, "2026-12")  # marked, no send

    # Second tick: no more sends
    await post_due_monthly_recaps(app)
    assert send.await_count == 1


@pytest.mark.asyncio
async def test_recap_command_admin_only(db):
    _add(db, 1, "maptap", date(2026, 12, 5), 400, msg=1)

    async def _member_admin(*_a, **_k):
        return SimpleNamespace(status=ChatMemberStatus.ADMINISTRATOR)

    async def _member_normal(*_a, **_k):
        return SimpleNamespace(status=ChatMemberStatus.MEMBER)

    context_admin = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"db": db, "tz_name": TZ, "confirm_mode": "reply"}
        ),
        bot=SimpleNamespace(get_chat_member=AsyncMock(side_effect=_member_admin)),
    )
    message = SimpleNamespace(reply_text=AsyncMock())
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=1),
        effective_chat=SimpleNamespace(id=CHAT, type=ChatType.SUPERGROUP, title="g"),
    )
    await recap_command(update, context_admin)
    assert message.reply_text.await_args.args[0].startswith("Telebrag rights")
    assert not db.monthly_recap_posted(CHAT, "2026-12")  # preview does not mark

    context_member = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"db": db, "tz_name": TZ, "confirm_mode": "reply"}
        ),
        bot=SimpleNamespace(get_chat_member=AsyncMock(side_effect=_member_normal)),
    )
    message2 = SimpleNamespace(reply_text=AsyncMock())
    update2 = SimpleNamespace(
        message=message2,
        effective_user=SimpleNamespace(id=2),
        effective_chat=SimpleNamespace(id=CHAT, type=ChatType.SUPERGROUP, title="g"),
    )
    await recap_command(update2, context_member)
    assert "admin" in message2.reply_text.await_args.args[0].lower()
