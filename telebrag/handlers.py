from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import wraps
from typing import Awaitable, Callable

from telegram import Message, Update
from telegram.constants import ChatMemberStatus, ChatType, ReactionEmoji
from telegram.ext import ContextTypes

from telebrag.attribution import (
    AttributedAuthor,
    AuthorResolveStatus,
    AuthorResolution,
    display_name_from_user,
    resolve_score_author,
)
from telebrag.db import Database
from telebrag.games import ParsedScore, try_parse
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

_ADMIN_STATUSES = {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER}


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


async def _is_chat_admin(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int
) -> bool:
    try:
        member = await context.bot.get_chat_member(chat_id, user_id)
    except Exception:
        logger.exception("get_chat_member failed for user %s in chat %s", user_id, chat_id)
        return False
    return member.status in _ADMIN_STATUSES


def _message_datetime(message: Message) -> datetime:
    msg_dt = message.date
    if msg_dt.tzinfo is None:
        msg_dt = msg_dt.replace(tzinfo=timezone.utc)
    return msg_dt


async def _confirm_on_message(
    context: ContextTypes.DEFAULT_TYPE,
    message: Message,
    note: str,
) -> None:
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


def _record_parsed_score(
    db: Database,
    *,
    chat_id: int,
    chat_title: str | None,
    author: AttributedAuthor,
    parsed: ParsedScore,
    message_id: int,
    raw_text: str,
) -> bool:
    """Persist score for *author*. Returns True if newly inserted."""
    db.upsert_chat(chat_id, chat_title)
    db.upsert_user(author.user_id, author.username, author.display_name)
    return db.insert_score(
        chat_id=chat_id,
        user_id=author.user_id,
        game=parsed.game,
        puzzle_date=parsed.puzzle_date,
        final_score=parsed.final_score,
        details=parsed.details,
        message_id=message_id,
        raw_text=raw_text,
    )


def _unresolved_author_reply(resolution: AuthorResolution) -> str:
    name = resolution.hint_name or "the original poster"
    if resolution.status == AuthorResolveStatus.HIDDEN_UNRESOLVED:
        return (
            f"Couldn't identify the original author ({name}). "
            "That person should post the score themselves, or reply with /add "
            "once they're a known user in this chat."
        )
    return (
        "Couldn't identify the original author of that message. "
        "Ask them to post it or reply with /add themselves."
    )


@_with_error_reply
async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not _require_group(update):
        if message:
            await message.reply_text("Use /add in a group chat, as a reply to a score.")
        return

    actor = update.effective_user
    chat = update.effective_chat
    if actor is None or chat is None:
        return

    source = message.reply_to_message
    if source is None or not source.text:
        await message.reply_text("Reply to a score message with /add.")
        return

    db = _db(context)
    resolution = resolve_score_author(db, source)
    if resolution.status != AuthorResolveStatus.OK or resolution.author is None:
        await message.reply_text(_unresolved_author_reply(resolution))
        return

    author = resolution.author
    is_author = actor.id == author.user_id
    is_admin = await _is_chat_admin(context, chat.id, actor.id)
    if not is_author and not is_admin:
        await message.reply_text(
            "Only the original poster or a chat admin can /add that score."
        )
        return

    parsed = try_parse(source.text, _message_datetime(source))
    if parsed is None:
        await message.reply_text("That message doesn't look like a recognized game score.")
        return

    inserted = _record_parsed_score(
        db,
        chat_id=chat.id,
        chat_title=chat.title,
        author=author,
        parsed=parsed,
        message_id=source.message_id,
        raw_text=source.text,
    )
    if inserted:
        logger.info(
            "Recorded via /add %s score %s for user %s on %s in chat %s",
            parsed.game,
            parsed.final_score,
            author.user_id,
            parsed.puzzle_date,
            chat.id,
        )
        await _confirm_on_message(
            context,
            message,
            f"Recorded {parsed.game} {parsed.puzzle_date}: {parsed.final_score} "
            f"for {author.display_name}",
        )
    else:
        await message.reply_text(
            f"Already recorded {author.display_name}'s {parsed.game} "
            f"score for {parsed.puzzle_date}."
        )


async def on_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not message.text or not _require_group(update):
        return
    chat = update.effective_chat
    if chat is None:
        return

    msg_dt = _message_datetime(message)
    parsed = try_parse(message.text, msg_dt)
    if parsed is None:
        return

    db = _db(context)
    is_forward = message.forward_origin is not None

    if is_forward:
        resolution = resolve_score_author(db, message)
        if resolution.status != AuthorResolveStatus.OK or resolution.author is None:
            await message.reply_text(_unresolved_author_reply(resolution))
            return
        author = resolution.author
    else:
        user = update.effective_user
        if user is None:
            return
        author = AttributedAuthor(
            user_id=user.id,
            username=user.username,
            display_name=display_name_from_user(user),
        )

    inserted = _record_parsed_score(
        db,
        chat_id=chat.id,
        chat_title=chat.title,
        author=author,
        parsed=parsed,
        message_id=message.message_id,
        raw_text=message.text,
    )

    if inserted:
        logger.info(
            "Recorded %s score %s for user %s on %s in chat %s (forward=%s)",
            parsed.game,
            parsed.final_score,
            author.user_id,
            parsed.puzzle_date,
            chat.id,
            is_forward,
        )
        await _confirm_on_message(
            context,
            message,
            f"Recorded {parsed.game} {parsed.puzzle_date}: {parsed.final_score}",
        )
    else:
        await message.reply_text(
            f"Already recorded {author.display_name}'s {parsed.game} "
            f"score for {parsed.puzzle_date}."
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
