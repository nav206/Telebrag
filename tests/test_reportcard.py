from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram import MessageEntity, User
from telegram.constants import ChatType, MessageEntityType

from telebrag.db import Database
from telebrag.games.krillion import rarity_score_for
from telebrag.handlers import _extract_report_target, reportcard_command
from telebrag.reportcard import (
    ResolvedPlayer,
    build_report_card,
    resolve_report_target,
)

CHAT = -10099
TODAY = date(2026, 12, 13)


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "rc.db")
    database.upsert_chat(CHAT, "league")
    database.upsert_user(1, "alice", "Alice")
    database.upsert_user(2, "bob", "Bob")
    database.upsert_user(3, None, "NoHandle")
    return database


def _add(db: Database, uid: int, game: str, day: date, score: int, details=None, msg=1):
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


def test_resolve_username_case_insensitive(db):
    _add(db, 1, "maptap", date(2026, 12, 12), 100)
    p = resolve_report_target(db, CHAT, username="ALICE")
    assert p is not None and p.user_id == 1

    p2 = resolve_report_target(db, CHAT, username="nobody")
    assert p2 is None


def test_resolve_display_name_fallback(db):
    _add(db, 3, "maptap", date(2026, 12, 12), 100)
    p = resolve_report_target(db, CHAT, username="NoHandle")
    assert p is not None and p.user_id == 3


def test_resolve_no_scores_in_chat(db):
    # User exists globally but no scores here
    db.upsert_user(9, "ghost", "Ghost")
    assert resolve_report_target(db, CHAT, username="ghost") is None


def test_overall_streak_spans_games(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    # Alice: maptap Mon, wordle Tue, krillion Wed — overall streak 3 ending today-ish
    _add(db, 1, "maptap", date(2026, 12, 11), 500, msg=1)
    _add(db, 1, "wordle", date(2026, 12, 12), 3, {"guesses": 3, "failed": False}, msg=2)
    icons = list("🦑🦑🦑🐟🐟🐟🐟")
    _add(
        db,
        1,
        "krillion",
        date(2026, 12, 13),
        300,
        {"icons": icons, "rarity_score": rarity_score_for(icons)},
        msg=3,
    )
    card = build_report_card(
        db, CHAT, ResolvedPlayer(1, "alice", "Alice"), "America/Los_Angeles"
    )
    assert "current 3" in card
    assert "3 days played" in card
    assert "maptap" in card and "wordle" in card and "krillion" in card


def test_best_worst_direction_and_wordle_fail(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    _add(db, 1, "maptap", date(2026, 12, 10), 400, msg=1)
    _add(db, 1, "maptap", date(2026, 12, 11), 900, msg=2)
    _add(db, 1, "maptap", date(2026, 12, 12), 400, msg=3)  # tie worst → first date

    _add(
        db,
        1,
        "wordle",
        date(2026, 12, 10),
        2,
        {"guesses": 2, "failed": False, "hard_mode": True},
        msg=4,
    )
    _add(
        db,
        1,
        "wordle",
        date(2026, 12, 11),
        7,
        {"failed": True, "hard_mode": True},
        msg=5,
    )
    _add(
        db,
        1,
        "wordle",
        date(2026, 12, 12),
        4,
        {"guesses": 4, "failed": False, "hard_mode": False},
        msg=6,
    )

    card = build_report_card(
        db, CHAT, ResolvedPlayer(1, "alice", "Alice"), "UTC"
    )
    assert "Best: 900 (2026-12-11)" in card
    assert "Worst: 400 (2026-12-10)" in card
    assert "Best: 2/6*" in card
    assert "Worst: X/6" in card
    assert "fail" in card.lower()
    assert "Hard mode: 1" in card
    assert "2/6" in card and "X/6" in card


def test_krillion_rare_count(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    icons = list("🌟🌟🦑⬛⬛⬛⬛")  # 2 gems + 1 rare = 3 rare+
    _add(
        db,
        2,
        "krillion",
        date(2026, 12, 12),
        260,
        {"icons": icons, "rarity_score": rarity_score_for(icons)},
        msg=1,
    )
    card = build_report_card(
        db, CHAT, ResolvedPlayer(2, "bob", "Bob"), "UTC"
    )
    assert "rare+ answers 3" in card


def test_first_place_count(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    day = date(2026, 12, 12)
    _add(db, 1, "maptap", day, 800, msg=1)
    _add(db, 2, "maptap", day, 500, msg=2)
    card = build_report_card(
        db, CHAT, ResolvedPlayer(1, "alice", "Alice"), "UTC"
    )
    assert "🥇1" in card


def test_truncate_under_limit(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    # Many days to inflate recent lines — still should be under limit normally;
    # force truncation by monkeypatching the constant after import in module.
    import telebrag.reportcard as rc

    for i in range(30):
        _add(
            db,
            1,
            "maptap",
            date(2026, 11, 1) + timedelta(days=i),
            100 + i,
            msg=i + 1,
        )
    original = rc.TELEGRAM_MAX_MESSAGE
    try:
        rc.TELEGRAM_MAX_MESSAGE = 200
        card = build_report_card(
            db, CHAT, ResolvedPlayer(1, "alice", "Alice"), "UTC"
        )
        assert len(card) <= 200
        assert "truncated" in card
    finally:
        rc.TELEGRAM_MAX_MESSAGE = original


def test_extract_mention_reply_self():
    # args @user
    msg = SimpleNamespace(entities=[], text="/reportcard @Bob", reply_to_message=None)
    assert _extract_report_target(msg, ["@Bob"]) == (None, "Bob", None)

    # bare args token
    assert _extract_report_target(msg, ["NoHandle"])[1] == "NoHandle"

    # mention entity
    text = "/reportcard @alice"
    # bot_command is 0..11, mention follows — fabricate mention covering @alice
    mention = MessageEntity(
        type=MessageEntityType.MENTION,
        offset=text.index("@alice"),
        length=len("@alice"),
    )
    msg2 = SimpleNamespace(entities=[mention], text=text, reply_to_message=None)
    assert _extract_report_target(msg2, ["@alice"]) == (None, "alice", None)

    # text_mention
    u = User(id=42, first_name="Zed", is_bot=False, username="zed")
    ent = MessageEntity(
        type=MessageEntityType.TEXT_MENTION, offset=12, length=3, user=u
    )
    msg3 = SimpleNamespace(
        entities=[ent], text="/reportcard Zed", reply_to_message=None
    )
    uid, uname, _d = _extract_report_target(msg3, [])
    assert uid == 42 and uname == "zed"

    # reply
    reply_user = User(id=7, first_name="Rep", is_bot=False, username="rep")
    msg4 = SimpleNamespace(
        entities=[],
        text="/reportcard",
        reply_to_message=SimpleNamespace(from_user=reply_user),
    )
    assert _extract_report_target(msg4, [])[0] == 7

    # self
    msg5 = SimpleNamespace(entities=[], text="/reportcard", reply_to_message=None)
    assert _extract_report_target(msg5, []) == (None, None, None)


@pytest.mark.asyncio
async def test_reportcard_command_not_found_and_self(db, monkeypatch):
    monkeypatch.setattr(
        "telebrag.reportcard.today_in_tz", lambda _tz: TODAY
    )
    _add(db, 1, "maptap", date(2026, 12, 12), 700, msg=1)

    context = SimpleNamespace(
        args=["@missing"],
        application=SimpleNamespace(
            bot_data={"db": db, "tz_name": "UTC", "confirm_mode": "reply"}
        ),
        bot=SimpleNamespace(),
    )
    message = SimpleNamespace(
        reply_text=AsyncMock(),
        entities=[],
        text="/reportcard @missing",
        reply_to_message=None,
    )
    update = SimpleNamespace(
        message=message,
        effective_user=User(id=1, first_name="Alice", is_bot=False, username="alice"),
        effective_chat=SimpleNamespace(id=CHAT, type=ChatType.SUPERGROUP, title="g"),
    )
    await reportcard_command(update, context)
    assert "Couldn't find" in message.reply_text.await_args.args[0]

    # Self card
    context2 = SimpleNamespace(
        args=[],
        application=SimpleNamespace(
            bot_data={"db": db, "tz_name": "UTC", "confirm_mode": "reply"}
        ),
        bot=SimpleNamespace(),
    )
    message2 = SimpleNamespace(
        reply_text=AsyncMock(),
        entities=[],
        text="/reportcard",
        reply_to_message=None,
    )
    update2 = SimpleNamespace(
        message=message2,
        effective_user=User(id=1, first_name="Alice", is_bot=False, username="alice"),
        effective_chat=SimpleNamespace(id=CHAT, type=ChatType.SUPERGROUP, title="g"),
    )
    await reportcard_command(update2, context2)
    card = message2.reply_text.await_args.args[0]
    assert "Report card — Alice (@alice)" in card
    assert "maptap" in card
