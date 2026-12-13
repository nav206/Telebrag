from __future__ import annotations

import logging

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from telebrag.config import load_config
from telebrag.db import Database
from telebrag.handlers import (
    add_command,
    help_command,
    month_command,
    on_document_message,
    on_error,
    on_text_message,
    recap_command,
    reportcard_command,
    scrape_callback,
    scrape_command,
    streaks_command,
    today_command,
    week_command,
    yesterday_command,
)
from telebrag.recap import start_recap_scheduler
from telebrag.standings import resolve_zone


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO,
    )
    # httpx logs full request URLs at INFO, which would include BOT_TOKEN.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    config = load_config()
    # Fail fast on Windows if tzdata is missing (ZoneInfo needs it for IANA names).
    resolve_zone(config.tz_name)
    db = Database(config.db_path)

    app = (
        Application.builder()
        .token(config.bot_token)
        .post_init(start_recap_scheduler)
        .build()
    )
    app.bot_data["db"] = db
    app.bot_data["tz_name"] = config.tz_name
    app.bot_data["confirm_mode"] = config.confirm_mode
    app.bot_data["scrape_pending"] = {}
    app.bot_data["recap_hour"] = config.recap_hour
    app.bot_data["recap_minute"] = config.recap_minute

    app.add_handler(CommandHandler(["help", "start"], help_command))
    app.add_handler(CommandHandler(["today", "daily"], today_command))
    app.add_handler(CommandHandler("yesterday", yesterday_command))
    app.add_handler(CommandHandler("week", week_command))
    app.add_handler(CommandHandler("month", month_command))
    app.add_handler(CommandHandler("streaks", streaks_command))
    app.add_handler(CommandHandler("reportcard", reportcard_command))
    app.add_handler(CommandHandler("add", add_command))
    app.add_handler(CommandHandler("scrape", scrape_command))
    app.add_handler(CommandHandler("recap", recap_command))
    app.add_handler(CallbackQueryHandler(scrape_callback, pattern=r"^scrape:"))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document_message))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, on_text_message)
    )
    app.add_error_handler(on_error)

    logging.getLogger(__name__).info(
        "Starting Telebrag (tz=%s, db=%s, confirm=%s, recap=%02d:%02d)",
        config.tz_name,
        config.db_path,
        config.confirm_mode,
        config.recap_hour,
        config.recap_minute,
    )
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
