from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.constants import ChatMemberStatus, ChatType

from telebrag.db import Database
from telebrag.handlers import on_document_message, scrape_callback, scrape_command
from telebrag.scrape import (
    MAX_EXPORT_BYTES,
    SCRAPE_WINDOWS,
    flatten_export_text,
    format_scrape_summary,
    make_pending,
    message_plain_text,
    parse_export_json,
    parse_export_user_id,
    pending_is_valid,
    pending_key,
    process_export,
    resolve_export_author,
)

FIXTURE = Path(__file__).parent / "fixtures" / "scrape_export.json"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
CHAT_ID = -1005816139736


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "scrape.db")
    database.upsert_chat(CHAT_ID, "Puzzle League")
    database.upsert_user(1001, "alice", "Alice")
    database.upsert_user(1002, "bob", "Bob")
    # Known display name for hidden-forward match
    database.upsert_user(2000, None, "HiddenFriend")
    return database


@pytest.fixture
def export():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_flatten_and_plain_text():
    assert flatten_export_text("hi") == "hi"
    assert flatten_export_text(["a", {"type": "bold", "text": "b"}, "c"]) == "abc"
    msg = {
        "text": "",
        "text_entities": [
            {"type": "plain", "text": "Hello "},
            {"type": "bold", "text": "world"},
        ],
    }
    assert message_plain_text(msg) == "Hello world"


def test_parse_export_user_id():
    assert parse_export_user_id("user123456789") == 123456789
    assert parse_export_user_id("channel99") is None
    assert parse_export_user_id(None) is None


def test_parse_export_json_rejects_bad():
    with pytest.raises(ValueError, match="valid JSON"):
        parse_export_json("{not json")
    with pytest.raises(ValueError, match="messages"):
        parse_export_json('{"name": "x"}')


def test_scrape_windows_include_30_and_60_days():
    assert list(SCRAPE_WINDOWS) == ["24h", "3d", "7d", "14d", "30d", "60d"]
    assert SCRAPE_WINDOWS["30d"] == (720, "Last 30 days")
    assert SCRAPE_WINDOWS["60d"] == (1440, "Last 60 days")
    pending = make_pending(chat_id=1, user_id=2, window_key="60d", now=NOW)
    assert pending.window_hours == 1440
    assert pending.window_label == "Last 60 days"


def test_pending_timeout():
    pending = make_pending(
        chat_id=1, user_id=2, window_key="24h", now=NOW
    )
    assert pending_is_valid(pending, now=NOW)
    assert not pending_is_valid(
        pending, now=NOW.replace(hour=23)
    )  # >10 minutes later same day... wait 11h later
    later = datetime(2026, 12, 13, 12, 11, tzinfo=timezone.utc)
    assert not pending_is_valid(pending, now=later)


def test_process_export_windows_duplicates_forwards(db, export):
    # 24h window from NOW: includes Dec 12–13 messages, not Dec 1.
    result = process_export(
        db,
        chat_id=CHAT_ID,
        chat_title="Puzzle League",
        export=export,
        window_hours=24,
        window_label="Last 24 hours",
        tz_name="America/Los_Angeles",
        now=NOW,
    )

    assert result.added >= 4
    assert result.duplicates >= 1  # Alice maptap posted twice
    assert result.unmatched >= 1  # Mystery Player
    assert result.no_score >= 1  # chatting

    # Alice maptap Dec 12 once
    rows = db.standings_daily(CHAT_ID, "maptap", date(2026, 12, 12))
    alice = [r for r in rows if r.user_id == 1001]
    assert len(alice) == 1
    assert alice[0].total_score == 703

    # Wordle credited to Bob
    wordle_rows = db.standings_daily(CHAT_ID, "wordle", date(2024, 11, 4))
    assert any(r.user_id == 1002 for r in wordle_rows)

    # Forward with forwarded_from_id → Dave (1004), not Carol
    krill = db.standings_daily(CHAT_ID, "krillion", date(2026, 12, 10))
    assert [r.user_id for r in krill] == [1004]

    # HiddenFriend matched by name → user 2000
    assert any(r.user_id == 2000 for r in rows)

    # Outside window (Dec 1) not imported
    old = db.standings_daily(CHAT_ID, "maptap", date(2026, 12, 1))
    assert old == []

    # text_entities-only Frank score
    assert any(r.user_id == 1006 and r.total_score == 350 for r in rows)

    summary = format_scrape_summary(result)
    assert "Added:" in summary
    assert "Duplicates skipped:" in summary
    assert "maptap" in summary


def test_resolve_export_author_never_uses_importer_fields(db):
    # Importer is not in the message; author comes from from_id.
    msg = {"from": "Alice", "from_id": "user1001", "text": "x"}
    res = resolve_export_author(db, msg)
    assert res.author is not None
    assert res.author.user_id == 1001


def test_longer_window_includes_old(db, export):
    result = process_export(
        db,
        chat_id=CHAT_ID,
        chat_title="Puzzle League",
        export=export,
        window_hours=336,  # 14 days
        window_label="Last 14 days",
        tz_name="UTC",
        now=NOW,
    )
    assert result.added >= 5
    old = db.standings_daily(CHAT_ID, "maptap", date(2026, 12, 1))
    assert len(old) == 1
    assert old[0].total_score == 150


@pytest.mark.parametrize(
    ("hours", "label"),
    [(720, "Last 30 days"), (1440, "Last 60 days")],
)
def test_30_and_60_day_windows_include_old(db, export, hours, label):
    result = process_export(
        db,
        chat_id=CHAT_ID,
        chat_title="Puzzle League",
        export=export,
        window_hours=hours,
        window_label=label,
        tz_name="UTC",
        now=NOW,
    )
    assert result.added >= 5
    old = db.standings_daily(CHAT_ID, "maptap", date(2026, 12, 1))
    assert len(old) == 1
    again = process_export(
        db,
        chat_id=CHAT_ID,
        chat_title="Puzzle League",
        export=export,
        window_hours=hours,
        window_label=label,
        tz_name="UTC",
        now=NOW,
    )
    assert again.added == 0
    assert again.duplicates >= 1


def _context(db: Database, *, admin: bool = True):
    status = ChatMemberStatus.ADMINISTRATOR if admin else ChatMemberStatus.MEMBER
    bot = SimpleNamespace(
        get_chat_member=AsyncMock(return_value=SimpleNamespace(status=status)),
        get_file=AsyncMock(),
    )
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "db": db,
                "tz_name": "America/Los_Angeles",
                "confirm_mode": "reply",
                "scrape_pending": {},
            }
        ),
        bot=bot,
    )


@pytest.mark.asyncio
async def test_scrape_command_offers_all_windows(db):
    context = _context(db, admin=True)
    message = SimpleNamespace(reply_text=AsyncMock())
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=9),
        effective_chat=SimpleNamespace(id=CHAT_ID, type=ChatType.SUPERGROUP, title="g"),
    )
    await scrape_command(update, context)
    markup = message.reply_text.await_args.kwargs["reply_markup"]
    labels = [btn.text for row in markup.inline_keyboard for btn in row]
    data = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert labels == [
        "Last 24 hours",
        "Last 3 days",
        "Last 7 days",
        "Last 14 days",
        "Last 30 days",
        "Last 60 days",
    ]
    assert data == [
        "scrape:24h",
        "scrape:3d",
        "scrape:7d",
        "scrape:14d",
        "scrape:30d",
        "scrape:60d",
    ]


@pytest.mark.asyncio
async def test_scrape_command_rejects_non_admin(db):
    context = _context(db, admin=False)
    message = SimpleNamespace(
        reply_text=AsyncMock(),
        reply_markup=None,
    )
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=9),
        effective_chat=SimpleNamespace(id=CHAT_ID, type=ChatType.SUPERGROUP, title="g"),
    )
    await scrape_command(update, context)
    message.reply_text.assert_awaited()
    assert "admin" in message.reply_text.await_args.args[0].lower()


@pytest.mark.asyncio
async def test_scrape_callback_sets_pending(db):
    context = _context(db, admin=True)
    query = SimpleNamespace(
        data="scrape:7d",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    update = SimpleNamespace(
        callback_query=query,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=CHAT_ID, type=ChatType.SUPERGROUP, title="g"),
    )
    await scrape_callback(update, context)
    pending = context.application.bot_data["scrape_pending"][pending_key(42)]
    assert pending.chat_id == CHAT_ID
    assert pending.window_key == "7d"
    query.edit_message_text.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("window_key", ["30d", "60d"])
async def test_scrape_callback_30_and_60_day_windows(db, window_key):
    context = _context(db, admin=True)
    query = SimpleNamespace(
        data=f"scrape:{window_key}",
        answer=AsyncMock(),
        edit_message_text=AsyncMock(),
    )
    update = SimpleNamespace(
        callback_query=query,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=CHAT_ID, type=ChatType.SUPERGROUP, title="g"),
    )
    await scrape_callback(update, context)
    pending = context.application.bot_data["scrape_pending"][pending_key(42)]
    hours, label = SCRAPE_WINDOWS[window_key]
    assert pending.window_key == window_key
    assert pending.window_hours == hours
    assert label in query.edit_message_text.await_args.args[0]


@pytest.mark.asyncio
async def test_document_import_and_oversized(db, export):
    context = _context(db, admin=True)
    pending = make_pending(
        chat_id=CHAT_ID, user_id=42, window_key="24h", now=datetime.now(timezone.utc)
    )
    context.application.bot_data["scrape_pending"][pending_key(42)] = pending

    raw = json.dumps(export).encode("utf-8")
    tg_file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(raw)))
    context.bot.get_file = AsyncMock(return_value=tg_file)

    message = SimpleNamespace(
        document=SimpleNamespace(file_id="f1", file_size=len(raw)),
        reply_text=AsyncMock(),
        chat_id=CHAT_ID,
    )
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(
            id=CHAT_ID, type=ChatType.SUPERGROUP, title="Puzzle League"
        ),
    )
    await on_document_message(update, context)
    texts = [c.args[0] for c in message.reply_text.await_args_list]
    assert any("Scrape complete" in t for t in texts)
    assert pending_key(42) not in context.application.bot_data["scrape_pending"]

    # Oversized
    pending2 = make_pending(
        chat_id=CHAT_ID, user_id=42, window_key="24h", now=datetime.now(timezone.utc)
    )
    context.application.bot_data["scrape_pending"][pending_key(42)] = pending2
    message2 = SimpleNamespace(
        document=SimpleNamespace(file_id="f2", file_size=MAX_EXPORT_BYTES + 1),
        reply_text=AsyncMock(),
        chat_id=CHAT_ID,
    )
    update2 = SimpleNamespace(
        message=message2,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(
            id=CHAT_ID, type=ChatType.SUPERGROUP, title="Puzzle League"
        ),
    )
    await on_document_message(update2, context)
    assert "20 MB" in message2.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_document_bad_json(db):
    context = _context(db, admin=True)
    pending = make_pending(
        chat_id=CHAT_ID, user_id=42, window_key="24h", now=datetime.now(timezone.utc)
    )
    context.application.bot_data["scrape_pending"][pending_key(42)] = pending
    tg_file = SimpleNamespace(
        download_as_bytearray=AsyncMock(return_value=bytearray(b"{nope"))
    )
    context.bot.get_file = AsyncMock(return_value=tg_file)
    message = SimpleNamespace(
        document=SimpleNamespace(file_id="f3", file_size=5),
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(
            id=CHAT_ID, type=ChatType.SUPERGROUP, title="g"
        ),
    )
    await on_document_message(update, context)
    assert any(
        "JSON" in c.args[0] for c in message.reply_text.await_args_list
    )
