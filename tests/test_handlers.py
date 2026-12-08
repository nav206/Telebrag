from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from telebrag.db import Database
from telebrag.handlers import today_command


@pytest.mark.asyncio
async def test_today_command_replies_with_standings(tmp_path, monkeypatch):
    from telebrag import standings as st

    db = Database(tmp_path / "h.db")
    chat_id = -1001
    db.upsert_chat(chat_id, "tea? ☕️")
    db.upsert_user(1, "alice", "Alice & Co.")
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=date(2026, 12, 8),
        final_score=661,
        details={"rounds": [93, 95, 67, 84, 29]},
        message_id=1,
        raw_text="x",
    )
    monkeypatch.setattr(st, "today_in_tz", lambda tz, now=None: date(2026, 12, 8))

    message = AsyncMock()
    update = SimpleNamespace(
        message=message,
        effective_chat=SimpleNamespace(id=chat_id, type="supergroup"),
        effective_message=message,
    )
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"db": db, "tz_name": "America/Los_Angeles", "confirm_mode": "reaction"}
        )
    )

    await today_command(update, context)  # type: ignore[arg-type]
    message.reply_text.assert_awaited()
    sent = message.reply_text.await_args.args[0]
    assert "661" in sent
    assert "Alice & Co." in sent


@pytest.mark.asyncio
async def test_today_command_replies_on_failure(monkeypatch):
    message = AsyncMock()
    update = SimpleNamespace(
        message=message,
        effective_chat=SimpleNamespace(id=-1, type="supergroup"),
        effective_message=message,
    )
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"db": MagicMock(), "tz_name": "America/Los_Angeles"})
    )

    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated standings failure")

    monkeypatch.setattr("telebrag.handlers.build_today_message", boom)
    await today_command(update, context)  # type: ignore[arg-type]
    message.reply_text.assert_awaited()
    assert "Something went wrong" in message.reply_text.await_args.args[0]
