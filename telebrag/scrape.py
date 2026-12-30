from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from telebrag.attribution import (
    AttributedAuthor,
    AuthorResolveStatus,
    AuthorResolution,
    resolve_hidden_name,
)
from telebrag.db import Database
from telebrag.games import try_parse
from telebrag.standings import resolve_zone

# Bot API getFile download limit.
MAX_EXPORT_BYTES = 20 * 1024 * 1024
SCRAPE_TIMEOUT = timedelta(minutes=10)

# callback_data suffix → (hours, button label)
SCRAPE_WINDOWS: dict[str, tuple[int, str]] = {
    "24h": (24, "Last 24 hours"),
    "3d": (72, "Last 3 days"),
    "7d": (168, "Last 7 days"),
    "14d": (336, "Last 14 days"),
    "30d": (720, "Last 30 days"),
    "60d": (1440, "Last 60 days"),
}

_USER_ID = re.compile(r"^user(\d+)$", re.IGNORECASE)


@dataclass
class ScrapePending:
    chat_id: int
    user_id: int
    window_key: str
    window_hours: int
    window_label: str
    expires_at: datetime  # aware UTC


@dataclass
class ScrapeBucket:
    added: int = 0
    duplicates: int = 0


@dataclass
class ScrapeResult:
    window_label: str
    messages_in_window: int = 0
    added: int = 0
    duplicates: int = 0
    unmatched: int = 0
    no_score: int = 0
    # game -> player_label -> counts
    by_game_player: dict[str, dict[str, ScrapeBucket]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(ScrapeBucket))
    )
    unmatched_names: list[str] = field(default_factory=list)

    def record_added(self, game: str, player: str) -> None:
        self.added += 1
        self.by_game_player[game][player].added += 1

    def record_duplicate(self, game: str, player: str) -> None:
        self.duplicates += 1
        self.by_game_player[game][player].duplicates += 1


def pending_key(user_id: int) -> str:
    return f"scrape:{user_id}"


def make_pending(
    *,
    chat_id: int,
    user_id: int,
    window_key: str,
    now: datetime | None = None,
) -> ScrapePending:
    hours, label = SCRAPE_WINDOWS[window_key]
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return ScrapePending(
        chat_id=chat_id,
        user_id=user_id,
        window_key=window_key,
        window_hours=hours,
        window_label=label,
        expires_at=current + SCRAPE_TIMEOUT,
    )


def pending_is_valid(pending: ScrapePending, now: datetime | None = None) -> bool:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current <= pending.expires_at


def flatten_export_text(value: Any) -> str:
    """Flatten Telegram Desktop export `text` / `text_entities` to plain text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(value)


def message_plain_text(msg: dict) -> str:
    flat = flatten_export_text(msg.get("text"))
    if flat:
        return flat
    return flatten_export_text(msg.get("text_entities"))


def parse_export_user_id(raw: Any) -> int | None:
    if not isinstance(raw, str):
        return None
    m = _USER_ID.match(raw.strip())
    if not m:
        return None
    return int(m.group(1))


def message_datetime(msg: dict) -> datetime | None:
    unixtime = msg.get("date_unixtime")
    if unixtime is not None and str(unixtime).strip().isdigit():
        return datetime.fromtimestamp(int(unixtime), tz=timezone.utc)
    date_str = msg.get("date")
    if isinstance(date_str, str) and date_str:
        try:
            # Export dates are usually naive local; treat as UTC if no offset.
            dt = datetime.fromisoformat(date_str)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    return None


def window_cutoff(tz_name: str, window_hours: int, now: datetime | None = None) -> datetime:
    tz = resolve_zone(tz_name)
    current = now.astimezone(tz) if now else datetime.now(tz)
    return (current - timedelta(hours=window_hours)).astimezone(timezone.utc)


def resolve_export_author(db: Database, msg: dict) -> AuthorResolution:
    """Credit original author from export fields; never uses the importer."""
    fwd_id = parse_export_user_id(msg.get("forwarded_from_id"))
    fwd_name = (msg.get("forwarded_from") or "").strip() or None
    from_id = parse_export_user_id(msg.get("from_id"))
    from_name = (msg.get("from") or "").strip() or None

    if fwd_id is not None:
        name = fwd_name or from_name or str(fwd_id)
        return AuthorResolution(
            status=AuthorResolveStatus.OK,
            author=AttributedAuthor(user_id=fwd_id, username=None, display_name=name),
            hint_name=fwd_name,
        )

    if fwd_name:
        return resolve_hidden_name(db, fwd_name)

    if from_id is not None:
        name = from_name or str(from_id)
        return AuthorResolution(
            status=AuthorResolveStatus.OK,
            author=AttributedAuthor(user_id=from_id, username=None, display_name=name),
            hint_name=from_name,
        )

    if from_name:
        return resolve_hidden_name(db, from_name)

    return AuthorResolution(status=AuthorResolveStatus.MISSING)


def parse_export_json(raw: bytes | str) -> dict:
    """Parse export JSON. Raises ValueError on invalid / unexpected shape."""
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Export file is not valid UTF-8 text.") from exc
    else:
        text = raw
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("That file is not valid JSON.") from exc
    if not isinstance(data, dict) or "messages" not in data:
        raise ValueError(
            "That JSON doesn't look like a Telegram Desktop chat export "
            "(expected a top-level \"messages\" array)."
        )
    if not isinstance(data["messages"], list):
        raise ValueError("Export \"messages\" must be an array.")
    return data


def process_export(
    db: Database,
    *,
    chat_id: int,
    chat_title: str | None,
    export: dict,
    window_hours: int,
    window_label: str,
    tz_name: str,
    now: datetime | None = None,
) -> ScrapeResult:
    """Import scores from a Telegram Desktop export into *chat_id*."""
    result = ScrapeResult(window_label=window_label)
    cutoff = window_cutoff(tz_name, window_hours, now=now)

    for msg in export.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        if msg.get("type") not in (None, "message"):
            # Skip service messages when type is present and not "message".
            if msg.get("type") == "service":
                continue

        msg_dt = message_datetime(msg)
        if msg_dt is None or msg_dt < cutoff:
            continue

        result.messages_in_window += 1
        text = message_plain_text(msg)
        if not text.strip():
            result.no_score += 1
            continue

        parsed = try_parse(text, msg_dt)
        if parsed is None:
            result.no_score += 1
            continue

        resolution = resolve_export_author(db, msg)
        if resolution.status != AuthorResolveStatus.OK or resolution.author is None:
            result.unmatched += 1
            hint = resolution.hint_name or msg.get("forwarded_from") or msg.get("from")
            if hint and hint not in result.unmatched_names:
                result.unmatched_names.append(str(hint))
            continue

        author = resolution.author
        db.upsert_chat(chat_id, chat_title)
        db.upsert_user(author.user_id, author.username, author.display_name)
        message_id = int(msg["id"]) if str(msg.get("id", "")).isdigit() else 0
        inserted = db.insert_score(
            chat_id=chat_id,
            user_id=author.user_id,
            game=parsed.game,
            puzzle_date=parsed.puzzle_date,
            final_score=parsed.final_score,
            details=parsed.details,
            message_id=message_id,
            raw_text=text,
        )
        label = author.display_name
        if inserted:
            result.record_added(parsed.game, label)
        else:
            result.record_duplicate(parsed.game, label)

    return result


def format_scrape_summary(result: ScrapeResult) -> str:
    lines = [
        f"Scrape complete — {result.window_label}",
        f"Messages in window: {result.messages_in_window}",
        "",
        f"Added: {result.added}",
    ]
    if result.added:
        lines.extend(_format_game_player_section(result, "added"))
    lines.append("")
    lines.append(f"Duplicates skipped: {result.duplicates}")
    if result.duplicates:
        lines.extend(_format_game_player_section(result, "duplicates"))
    lines.append("")
    lines.append(f"Unmatched / unresolved authors: {result.unmatched}")
    if result.unmatched_names:
        shown = ", ".join(result.unmatched_names[:8])
        if len(result.unmatched_names) > 8:
            shown += ", …"
        lines.append(f"  ({shown})")
    lines.append("")
    lines.append(f"No recognizable score: {result.no_score}")
    return "\n".join(lines)


def _format_game_player_section(result: ScrapeResult, field_name: str) -> list[str]:
    out: list[str] = []
    for game in sorted(result.by_game_player):
        bits: list[str] = []
        players = result.by_game_player[game]
        for player in sorted(players, key=str.lower):
            bucket = players[player]
            n = getattr(bucket, field_name)
            if n:
                bits.append(f"{player} {n}")
        if bits:
            out.append(f"• {game}: " + ", ".join(bits))
    return out
