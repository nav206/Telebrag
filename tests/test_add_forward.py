from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram import MessageOriginHiddenUser, MessageOriginUser, User
from telegram.constants import ChatMemberStatus

from telebrag.attribution import AuthorResolveStatus, resolve_forward_origin, resolve_score_author
from telebrag.db import Database
from telebrag.handlers import add_command, on_text_message

MAPTAP = """www.maptap.gg December 9
90🏆 91🏅 80🫢 85💫 70❄️
Final score: 918"""

WORDLE = """Wordle 1,234 3/6*

⬛🟨⬛⬛⬛
🟨⬛🟩⬛⬛
🟩🟩🟩🟩🟩"""


def _user(uid: int, first: str, username: str | None = None) -> User:
    return User(id=uid, first_name=first, is_bot=False, username=username)


def _dt() -> datetime:
    return datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def _context(db: Database, *, get_chat_member=None, confirm_mode: str = "reply"):
    bot = SimpleNamespace(
        set_message_reaction=AsyncMock(),
        get_chat_member=get_chat_member
        or AsyncMock(return_value=SimpleNamespace(status=ChatMemberStatus.MEMBER)),
    )
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "db": db,
                "tz_name": "America/Los_Angeles",
                "confirm_mode": confirm_mode,
            }
        ),
        bot=bot,
    )


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "add.db")
    database.upsert_chat(-100, "league")
    database.upsert_user(10, "diva", "Diva")
    database.upsert_user(20, "nav", "Navneet")
    database.upsert_user(30, "admin", "Admin")
    return database


def test_forward_origin_known_user(db):
    origin = MessageOriginUser(date=_dt(), sender_user=_user(10, "Diva", "diva"))
    res = resolve_forward_origin(db, origin)
    assert res.status == AuthorResolveStatus.OK
    assert res.author is not None
    assert res.author.user_id == 10


def test_forward_hidden_match_and_no_match(db):
    ok = resolve_forward_origin(
        db, MessageOriginHiddenUser(date=_dt(), sender_user_name="DIVA")
    )
    assert ok.status == AuthorResolveStatus.OK
    assert ok.author is not None and ok.author.user_id == 10

    bad = resolve_forward_origin(
        db, MessageOriginHiddenUser(date=_dt(), sender_user_name="Mystery Player")
    )
    assert bad.status == AuthorResolveStatus.HIDDEN_UNRESOLVED
    assert bad.author is None


def test_resolve_score_author_prefers_forward_over_from_user(db):
    msg = SimpleNamespace(
        forward_origin=MessageOriginUser(
            date=_dt(), sender_user=_user(10, "Diva", "diva")
        ),
        from_user=_user(20, "Navneet", "nav"),
    )
    res = resolve_score_author(db, msg)  # type: ignore[arg-type]
    assert res.author is not None and res.author.user_id == 10


@pytest.mark.asyncio
async def test_forwarded_message_credits_original_not_forwarder(db):
    chat = SimpleNamespace(id=-100, title="league", type="supergroup")
    forwarder = _user(20, "Navneet", "nav")
    message = SimpleNamespace(
        text=MAPTAP,
        date=_dt(),
        message_id=50,
        chat_id=-100,
        chat=chat,
        from_user=forwarder,
        forward_origin=MessageOriginUser(
            date=_dt(), sender_user=_user(10, "Diva", "diva")
        ),
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=message,
        effective_user=forwarder,
        effective_chat=chat,
        effective_message=message,
    )
    await on_text_message(update, _context(db))  # type: ignore[arg-type]
    rows = db.standings_daily(-100, "maptap", date(2026, 12, 9))
    assert len(rows) == 1
    assert rows[0].user_id == 10
    assert rows[0].total_score == 918


@pytest.mark.asyncio
async def test_forwarded_hidden_unresolved_does_not_credit_forwarder(db):
    chat = SimpleNamespace(id=-100, title="league", type="supergroup")
    forwarder = _user(20, "Navneet", "nav")
    message = SimpleNamespace(
        text=MAPTAP,
        date=_dt(),
        message_id=51,
        chat_id=-100,
        chat=chat,
        from_user=forwarder,
        forward_origin=MessageOriginHiddenUser(
            date=_dt(), sender_user_name="Mystery Player"
        ),
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=message,
        effective_user=forwarder,
        effective_chat=chat,
        effective_message=message,
    )
    await on_text_message(update, _context(db))  # type: ignore[arg-type]
    assert db.standings_daily(-100, "maptap", date(2026, 12, 9)) == []
    assert "Couldn't identify" in message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_add_by_author_admin_and_neither(db):
    chat = SimpleNamespace(id=-100, title="league", type="supergroup")
    author = _user(10, "Diva", "diva")
    stranger = _user(99, "Stranger", "x")
    source = SimpleNamespace(
        text=MAPTAP,
        date=_dt(),
        message_id=60,
        from_user=author,
        forward_origin=None,
    )

    async def run_as(actor, *, is_admin: bool):
        cmd = SimpleNamespace(
            text="/add",
            date=_dt(),
            message_id=70,
            chat_id=-100,
            reply_to_message=source,
            from_user=actor,
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            message=cmd,
            effective_user=actor,
            effective_chat=chat,
            effective_message=cmd,
        )

        async def get_chat_member(_cid, uid):
            status = (
                ChatMemberStatus.ADMINISTRATOR
                if is_admin and uid == actor.id
                else ChatMemberStatus.MEMBER
            )
            return SimpleNamespace(status=status)

        await add_command(
            update, _context(db, get_chat_member=get_chat_member)
        )  # type: ignore[arg-type]
        return cmd.reply_text

    reply = await run_as(stranger, is_admin=False)
    assert "Only the original poster or a chat admin" in reply.await_args.args[0]
    assert db.standings_daily(-100, "maptap", date(2026, 12, 9)) == []

    await run_as(author, is_admin=False)
    assert db.standings_daily(-100, "maptap", date(2026, 12, 9))[0].user_id == 10

    reply = await run_as(author, is_admin=False)
    assert "Already recorded" in reply.await_args.args[0]
    assert len(db.standings_daily(-100, "maptap", date(2026, 12, 9))) == 1

    # Admin (non-author) can /add a different game day for the same author via reply
    source_w = SimpleNamespace(
        text=WORDLE,
        date=_dt(),
        message_id=61,
        from_user=author,
        forward_origin=None,
    )

    async def run_admin():
        cmd = SimpleNamespace(
            text="/add",
            date=_dt(),
            message_id=71,
            chat_id=-100,
            reply_to_message=source_w,
            from_user=_user(30, "Admin", "admin"),
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            message=cmd,
            effective_user=_user(30, "Admin", "admin"),
            effective_chat=chat,
            effective_message=cmd,
        )

        async def get_chat_member(_cid, uid):
            return SimpleNamespace(
                status=(
                    ChatMemberStatus.ADMINISTRATOR
                    if uid == 30
                    else ChatMemberStatus.MEMBER
                )
            )

        await add_command(
            update, _context(db, get_chat_member=get_chat_member)
        )  # type: ignore[arg-type]

    await run_admin()
    assert db.standings_daily(-100, "wordle", date(2024, 11, 4))[0].user_id == 10


@pytest.mark.asyncio
async def test_add_by_admin_on_forwarded_message(db):
    chat = SimpleNamespace(id=-100, title="league", type="supergroup")
    admin = _user(30, "Admin", "admin")
    source = SimpleNamespace(
        text=WORDLE,
        date=_dt(),
        message_id=80,
        from_user=_user(20, "Navneet", "nav"),
        forward_origin=MessageOriginUser(
            date=_dt(), sender_user=_user(10, "Diva", "diva")
        ),
    )
    cmd = SimpleNamespace(
        text="/add",
        date=_dt(),
        message_id=81,
        chat_id=-100,
        reply_to_message=source,
        from_user=admin,
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=cmd,
        effective_user=admin,
        effective_chat=chat,
        effective_message=cmd,
    )

    async def get_chat_member(_cid, uid):
        return SimpleNamespace(
            status=(
                ChatMemberStatus.OWNER if uid == 30 else ChatMemberStatus.MEMBER
            )
        )

    await add_command(
        update, _context(db, get_chat_member=get_chat_member)
    )  # type: ignore[arg-type]
    rows = db.standings_daily(-100, "wordle", date(2024, 11, 4))
    assert len(rows) == 1
    assert rows[0].user_id == 10


@pytest.mark.asyncio
async def test_add_unrecognized_text(db):
    chat = SimpleNamespace(id=-100, title="league", type="supergroup")
    author = _user(10, "Diva", "diva")
    source = SimpleNamespace(
        text="hello not a score",
        date=_dt(),
        message_id=90,
        from_user=author,
        forward_origin=None,
    )
    cmd = SimpleNamespace(
        text="/add",
        date=_dt(),
        message_id=91,
        chat_id=-100,
        reply_to_message=source,
        from_user=author,
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=cmd,
        effective_user=author,
        effective_chat=chat,
        effective_message=cmd,
    )
    await add_command(update, _context(db))  # type: ignore[arg-type]
    assert "doesn't look like a recognized" in cmd.reply_text.await_args.args[0]
