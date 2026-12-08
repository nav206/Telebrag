from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from telebrag.db import Database, StandingRow
from telebrag.standings import format_daily, resolve_zone, today_in_tz


def test_america_los_angeles_zone_loads():
    tz = resolve_zone("America/Los_Angeles")
    assert isinstance(tz, ZoneInfo)
    assert str(tz) == "America/Los_Angeles"


def test_today_in_tz_uses_pacific_date():
    # 2026-12-09 06:00 UTC is still Dec 8 evening in LA.
    now = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    assert today_in_tz("America/Los_Angeles", now=now) == date(2026, 12, 8)


def test_format_daily_with_special_characters():
    rows = [
        StandingRow(
            user_id=1,
            display_name="tea? ☕️",
            username="nav_test",
            total_score=661,
            days_played=1,
            average=661.0,
        ),
        StandingRow(
            user_id=2,
            display_name="Bob_under_score & co.",
            username=None,
            total_score=500,
            days_played=1,
            average=500.0,
        ),
    ]
    text = format_daily("maptap", date(2026, 12, 8), rows)
    assert "tea? ☕️ (@nav_test)" in text
    assert "661" in text
    assert "Bob_under_score & co." in text
    # Plain-text reply path: no Markdown parse_mode required for these characters.
    assert "_" in text and "&" in text


def test_build_today_message_with_la_tz(tmp_path, monkeypatch):
    from telebrag import standings as st

    db = Database(tmp_path / "t.db")
    chat_id = -1005816139736
    db.upsert_chat(chat_id, "tea? ☕️")
    db.upsert_user(1, "alice", "Alice")
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=date(2026, 12, 8),
        final_score=661,
        details={"rounds": [93, 95, 67, 84, 29]},
        message_id=23,
        raw_text="x",
    )
    # Ensure resolve_zone works, then freeze calendar day for the standings query.
    assert str(st.resolve_zone("America/Los_Angeles")) == "America/Los_Angeles"
    monkeypatch.setattr(st, "today_in_tz", lambda tz, now=None: date(2026, 12, 8))
    text = st.build_today_message(db, chat_id, "America/Los_Angeles")
    assert "661" in text
    assert "Alice" in text

