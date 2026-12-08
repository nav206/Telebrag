from __future__ import annotations

import logging

from telegram.ext import Application, CommandHandler, MessageHandler, filters

from telebrag.config import load_config
from telebrag.db import Database
from telebrag.handlers import (
    help_command,
    month_command,
    on_text_message,
    today_command,
    week_command,
)


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO,
    )
    # httpx logs full request URLs at INFO, which would include BOT_TOKEN.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    config = load_config()
    db = Database(config.db_path)

    app = Application.builder().token(config.bot_token).build()
    app.bot_data["db"] = db
    app.bot_data["tz_name"] = config.tz_name
    app.bot_data["confirm_mode"] = config.confirm_mode

    app.add_handler(CommandHandler(["help", "start"], help_command))
    app.add_handler(CommandHandler(["today", "daily"], today_command))
    app.add_handler(CommandHandler("week", week_command))
    app.add_handler(CommandHandler("month", month_command))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, on_text_message)
    )

    logging.getLogger(__name__).info(
        "Starting Telebrag (tz=%s, db=%s, confirm=%s)",
        config.tz_name,
        config.db_path,
        config.confirm_mode,
    )
    app.run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
