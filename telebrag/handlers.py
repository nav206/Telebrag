from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import wraps
from typing import Awaitable, Callable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ChatMemberStatus, ChatType, MessageEntityType, ReactionEmoji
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
from telebrag.recap import build_monthly_recap
from telebrag.reportcard import build_report_card, resolve_report_target
from telebrag.scrape import (
    MAX_EXPORT_BYTES,
    SCRAPE_WINDOWS,
    format_scrape_summary,
    make_pending,
    parse_export_json,
    pending_is_valid,
    pending_key,
    process_export,
)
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


def _scrape_pending_store(context: ContextTypes.DEFAULT_TYPE) -> dict:
    return context.application.bot_data.setdefault("scrape_pending", {})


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


def _scrape_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(label, callback_data=f"scrape:{key}")]
        for key, (_hours, label) in SCRAPE_WINDOWS.items()
    ]
    return InlineKeyboardMarkup(rows)


def _extract_report_target(
    message: Message, args: list[str]
) -> tuple[int | None, str | None, str | None]:
    """Return (user_id, username, display_name) hints from entities / args / reply.

    All three None means "use the command sender".
    """
    entities = message.entities or []
    text = message.text or ""
    for ent in entities:
        if ent.type == MessageEntityType.TEXT_MENTION and ent.user is not None:
            return (
                ent.user.id,
                ent.user.username,
                display_name_from_user(ent.user),
            )
        if ent.type == MessageEntityType.MENTION:
            mention = text[ent.offset : ent.offset + ent.length]
            return (None, mention.lstrip("@"), None)

    if args:
        token = args[0].strip()
        if token.startswith("@"):
            return (None, token.lstrip("@"), None)
        return (None, token, token)

    reply = message.reply_to_message
    if reply is not None and reply.from_user is not None:
        u = reply.from_user
        return (u.id, u.username, display_name_from_user(u))

    return (None, None, None)


@_with_error_reply
async def reportcard_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not _require_group(update):
        if message:
            await message.reply_text("Use /reportcard in a group chat.")
        return
    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        return

    db = _db(context)
    uid, username, display_name = _extract_report_target(message, context.args or [])
    self_card = uid is None and username is None and display_name is None
    if self_card:
        player = resolve_report_target(
            db,
            chat.id,
            user_id=user.id,
            username=user.username,
            display_name=display_name_from_user(user),
        )
        if player is None:
            # Upsert sender so we can say "no data" clearly after they're known.
            db.upsert_user(user.id, user.username, display_name_from_user(user))
            await message.reply_text(
                "No scores on file for you in this chat yet. "
                "Post a result (or /add /scrape) first."
            )
            return
    else:
        player = resolve_report_target(
            db,
            chat.id,
            user_id=uid,
            username=username,
            display_name=display_name,
        )
        if player is None:
            label = f"@{username}" if username else (display_name or "that player")
            await message.reply_text(
                f"Couldn't find {label} with scores in this chat. "
                "They need a recorded result first (username is matched case-insensitively)."
            )
            return

    card = build_report_card(db, chat.id, player, _tz_name(context))
    await message.reply_text(card)


@_with_error_reply
async def recap_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin-only preview of the monthly 'Telebrag rights' recap (does not mark posted)."""
    message = update.message
    if not message or not _require_group(update):
        if message:
            await message.reply_text("Use /recap in a group chat (admins only).")
        return
    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        return
    if not await _is_chat_admin(context, chat.id, user.id):
        await message.reply_text("Only chat admins can preview /recap.")
        return
    text = build_monthly_recap(
        _db(context), chat.id, tz_name=_tz_name(context)
    )
    await message.reply_text(text)


@_with_error_reply
async def scrape_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    if not message or not _require_group(update):
        if message:
            await message.reply_text("Use /scrape in a group chat (admins only).")
        return
    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        return
    if not await _is_chat_admin(context, chat.id, user.id):
        await message.reply_text(
            "Only chat admins can run /scrape. Ask an admin if you need a backfill."
        )
        return
    await message.reply_text(
        "Import missed scores from a Telegram Desktop chat export.\n"
        "Pick how far back to look:",
        reply_markup=_scrape_keyboard(),
    )


@_with_error_reply
async def scrape_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if query is None or query.data is None:
        return
    await query.answer()
    if not query.data.startswith("scrape:"):
        return
    window_key = query.data.split(":", 1)[1]
    if window_key not in SCRAPE_WINDOWS:
        await query.edit_message_text("Unknown scrape window. Run /scrape again.")
        return

    user = update.effective_user
    chat = update.effective_chat
    if user is None or chat is None:
        return
    if chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await query.edit_message_text("Start /scrape from the group chat.")
        return
    if not await _is_chat_admin(context, chat.id, user.id):
        await query.edit_message_text(
            "Only chat admins can run /scrape. Ask an admin if you need a backfill."
        )
        return

    pending = make_pending(chat_id=chat.id, user_id=user.id, window_key=window_key)
    store = _scrape_pending_store(context)
    store[pending_key(user.id)] = pending

    hours, label = SCRAPE_WINDOWS[window_key]
    await query.edit_message_text(
        f"Window: {label} ({hours}h), tied to this group.\n\n"
        "Next steps (Telegram Desktop):\n"
        "1. Open this chat → ⋮ → Export chat history\n"
        "2. Format: JSON · Machine-readable\n"
        "3. Uncheck photos/videos/files (no media)\n"
        "4. Export, then upload result.json here "
        "(or DM it to me privately)\n\n"
        "Only you can complete this upload. Expires in 10 minutes."
    )


@_with_error_reply
async def on_document_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    user = update.effective_user
    chat = update.effective_chat
    if not message or not message.document or user is None or chat is None:
        return

    store = _scrape_pending_store(context)
    key = pending_key(user.id)
    pending = store.get(key)
    if pending is None:
        return
    if not pending_is_valid(pending):
        store.pop(key, None)
        await message.reply_text("Your /scrape session expired. Run /scrape again.")
        return
    if pending.user_id != user.id:
        return

    # Upload may be in the group or in a private DM; scores always land in pending.chat_id.
    if chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
        if chat.id != pending.chat_id:
            await message.reply_text(
                "This /scrape session is for a different group. "
                "Upload there, or DM the file to me."
            )
            return
        if not await _is_chat_admin(context, chat.id, user.id):
            await message.reply_text("Only the admin who started /scrape can upload the export.")
            return
    elif chat.type != ChatType.PRIVATE:
        return
    else:
        # Private DM: confirm they still admin the target group.
        if not await _is_chat_admin(context, pending.chat_id, user.id):
            store.pop(key, None)
            await message.reply_text(
                "You're no longer an admin of that group. /scrape cancelled."
            )
            return

    doc = message.document
    if doc.file_size is not None and doc.file_size > MAX_EXPORT_BYTES:
        await message.reply_text(
            "That file is over Telegram's 20 MB bot download limit. "
            "Export a shorter date range (no media) and try again."
        )
        return

    await message.reply_text("Got it — downloading and scanning the export…")

    try:
        tg_file = await context.bot.get_file(doc.file_id)
        raw = bytes(await tg_file.download_as_bytearray())
    except Exception:
        logger.exception("Failed to download scrape export")
        await message.reply_text("Couldn't download that file. Try uploading again.")
        return

    if len(raw) > MAX_EXPORT_BYTES:
        await message.reply_text(
            "That file is over Telegram's 20 MB bot download limit. "
            "Export a shorter date range (no media) and try again."
        )
        return

    try:
        export = parse_export_json(raw)
    except ValueError as exc:
        await message.reply_text(str(exc))
        return

    db = _db(context)
    # Prefer live group title when uploading in-group; else leave None.
    chat_title = chat.title if chat.type != ChatType.PRIVATE else None
    result = process_export(
        db,
        chat_id=pending.chat_id,
        chat_title=chat_title,
        export=export,
        window_hours=pending.window_hours,
        window_label=pending.window_label,
        tz_name=_tz_name(context),
    )
    store.pop(key, None)
    logger.info(
        "Scrape by user %s for chat %s: added=%s dupes=%s unmatched=%s",
        user.id,
        pending.chat_id,
        result.added,
        result.duplicates,
        result.unmatched,
    )
    await message.reply_text(format_scrape_summary(result))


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
