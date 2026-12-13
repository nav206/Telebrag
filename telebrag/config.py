from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    tz_name: str = "America/Los_Angeles"
    db_path: str = "telebrag.db"
    confirm_mode: str = "reaction"  # reaction | reply
    # Local time on the final day of each month to post "Telebrag rights".
    recap_hour: int = 20
    recap_minute: int = 0


def _env_int(name: str, default: int, *, lo: int, hi: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if value < lo or value > hi:
        return default
    return value


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "BOT_TOKEN is not set. Copy .env.example to .env and add your token from @BotFather."
        )
    confirm = os.getenv("CONFIRM_MODE", "reaction").strip().lower()
    if confirm not in {"reaction", "reply"}:
        confirm = "reaction"
    return Config(
        bot_token=token,
        tz_name=os.getenv("TZ_NAME", "America/Los_Angeles").strip() or "America/Los_Angeles",
        db_path=os.getenv("DB_PATH", "telebrag.db").strip() or "telebrag.db",
        confirm_mode=confirm,
        recap_hour=_env_int("RECAP_HOUR", 20, lo=0, hi=23),
        recap_minute=_env_int("RECAP_MINUTE", 0, lo=0, hi=59),
    )
