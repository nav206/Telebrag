from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import wraps
from typing import Awaitable, Callable

from telegram import Update
from telegram.constants import ChatType, ReactionEmoji
from telegram.ext import ContextTypes

from telebrag.db import Database
from telebrag.games import try_parse
from telebrag.standings import (
    HELP_TEXT,
    build_month_message,
    build_streaks_message,
    build_today_message,
    build_week_message,
    build_yesterday_message,
)

logger = logging.getLogger(__name__)

Handler = Callable[[Update, ContextTypes.DEFAULT_TYPE], Awaitable[None]]


def _db(context: ContextTypes.DEFAULT_TYPE) -> Database:
    return context.application.bot_data["db"]


def _tz_name(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.application.bot_data["tz_name"]


def _confirm_mode(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.application.bot_data.get("confirm_mode", "reaction")


def _require_group(update: Update) -> bool:
    chat = update.effective_chat
    return chat is not None and chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}


def _with_error_reply(handler: Handler) -> Handler:
    """Log handler failures and send a short reply instead of staying silent."""

    @wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        try:
            await handler(update, context)
        except Exception:
            logger.exception("Handler %s failed", handler.__name__)
            if update.effective_message:
                try:
                    await update.effective_message.reply_text(
                        "Something went wrong handling that command. Check the bot logs."
                    )
                except Exception:
                    logger.exception("Failed to send error reply")

    return wrapper


@_with_error_reply
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text(HELP_TEXT)


@_with_error_reply
async def today_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _require_group(update):
        if update.message:
            await update.message.reply_text("Use /today in a group chat.")
        return
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    text = build_today_message(_db(context), chat_id, _tz_name(context))
    await update.message.reply_text(text)


@_with_error_reply
async def yesterday_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _require_group(update):
        if update.message:
            await update.message.reply_text("Use /yesterday in a group chat.")
        return
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    text = build_yesterday_message(_db(context), chat_id, _tz_name(context))
    await update.message.reply_text(text)


@_with_error_reply
async def week_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _require_group(update):
        if update.message:
            await update.message.reply_text("Use /week in a group chat.")
        return
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    text = build_week_message(_db(context), chat_id, _tz_name(context))
    await update.message.reply_text(text)


@_with_error_reply
async def month_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _require_group(update):
        if update.message:
            await update.message.reply_text("Use /month in a group chat.")
        return
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    text = build_month_message(_db(context), chat_id, _tz_name(context))
    await update.message.reply_text(text)


@_with_error_reply
async def streaks_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not _require_group(update):
        if update.message:
            await update.message.reply_text("Use /streaks in a group chat.")
        return
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    text = build_streaks_message(_db(context), chat_id, _tz_name(context))
    await update.message.reply_text(text)


def _user_display_name(user) -> str:
    parts = [user.first_name or "", user.last_name or ""]
    name = " ".join(p for p in parts if p).strip()
    return name or (user.username or str(user.id))


async def _confirm(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str) -> None:
    message = update.message
    if not message:
        return
    mode = _confirm_mode(context)
    if mode == "reaction":
        try:
            await context.bot.set_message_reaction(
                chat_id=message.chat_id,
                message_id=message.message_id,
                reaction=[ReactionEmoji.THUMBS_UP],
            )
            return
        except Exception:
            logger.exception("Reaction failed; falling back to reply")
    await message.reply_text(note)


async def on_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not message.text or not _require_group(update):
        return
    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        return

    msg_dt = message.date
    if msg_dt.tzinfo is None:
        msg_dt = msg_dt.replace(tzinfo=timezone.utc)

    parsed = try_parse(message.text, msg_dt)
    if parsed is None:
        return

    db = _db(context)
    db.upsert_chat(chat.id, chat.title)
    db.upsert_user(user.id, user.username, _user_display_name(user))

    inserted = db.insert_score(
        chat_id=chat.id,
        user_id=user.id,
        game=parsed.game,
        puzzle_date=parsed.puzzle_date,
        final_score=parsed.final_score,
        details=parsed.details,
        message_id=message.message_id,
        raw_text=message.text,
    )

    if inserted:
        logger.info(
            "Recorded %s score %s for user %s on %s in chat %s",
            parsed.game,
            parsed.final_score,
            user.id,
            parsed.puzzle_date,
            chat.id,
        )
        await _confirm(
            update,
            context,
            f"Recorded {parsed.game} {parsed.puzzle_date}: {parsed.final_score}",
        )
    else:
        await message.reply_text(
            f"Already recorded your {parsed.game} score for {parsed.puzzle_date}."
        )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Unhandled exception while processing update", exc_info=context.error)
    message = getattr(update, "effective_message", None) if update else None
    if message is not None:
        try:
            await message.reply_text(
                "Something went wrong. Check the bot logs."
            )
        except Exception:
            logger.exception("Failed to send global error reply")
