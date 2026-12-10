from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from telebrag.db import Database
from telebrag.standings import (
    build_today_message,
    build_yesterday_message,
    today_in_tz,
)


def test_yesterday_is_today_minus_one_in_tz():
    # 2026-12-10 07:00 UTC → still Dec 9 evening in LA → yesterday = Dec 8
    now = datetime(2026, 12, 10, 7, 0, tzinfo=timezone.utc)
    today = today_in_tz("America/Los_Angeles", now=now)
    assert today == date(2026, 12, 9)
    assert today - timedelta(days=1) == date(2026, 12, 8)


def test_yesterday_empty_and_populated(tmp_path, monkeypatch):
    from telebrag import standings as st

    db = Database(tmp_path / "y.db")
    chat_id = -55
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, "alice", "Alice")
    db.upsert_user(2, "bob", "Bob")

    monkeypatch.setattr(st, "today_in_tz", lambda tz, now=None: date(2026, 12, 10))

    empty = build_yesterday_message(db, chat_id, "America/Los_Angeles")
    assert "No scores for yesterday (2026-12-09)" in empty

    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=date(2026, 12, 9),
        final_score=700,
        details={"rounds": [1, 2, 3, 4, 5]},
        message_id=1,
        raw_text="m",
    )
    db.insert_score(
        chat_id=chat_id,
        user_id=2,
        game="wordle",
        puzzle_date=date(2026, 12, 9),
        final_score=3,
        details={
            "guesses": 3,
            "failed": False,
            "hard_mode": True,
            "greens": 10,
            "yellows": 2,
            "grid": [],
        },
        message_id=2,
        raw_text="w",
    )
    # Today-only score should not appear in yesterday
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=date(2026, 12, 10),
        final_score=999,
        details={"rounds": [9, 9, 9, 9, 9]},
        message_id=3,
        raw_text="today",
    )

    ytext = build_yesterday_message(db, chat_id, "America/Los_Angeles")
    assert "2026-12-09" in ytext
    assert "maptap" in ytext
    assert "wordle" in ytext
    assert "700" in ytext
    assert "3/6*" in ytext
    assert "999" not in ytext

    ttext = build_today_message(db, chat_id, "America/Los_Angeles")
    assert "2026-12-10" in ttext
    assert "999" in ttext
    assert "700" not in ttext
