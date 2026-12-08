from __future__ import annotations

from datetime import date

import pytest

from telebrag.db import Database
from telebrag.standings import (
    build_month_message,
    build_today_message,
    build_week_message,
    format_daily,
    format_period,
    month_bounds,
    week_bounds,
)


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "test.db")
    chat_id = -1001
    database.upsert_chat(chat_id, "Test League")
    database.upsert_user(1, "alice", "Alice")
    database.upsert_user(2, "bob", "Bob")
    database.upsert_user(3, None, "Carol")
    return database, chat_id


def _score(db: Database, chat_id: int, user_id: int, day: date, score: int, msg: int):
    ok = db.insert_score(
        chat_id=chat_id,
        user_id=user_id,
        game="maptap",
        puzzle_date=day,
        final_score=score,
        details={"rounds": [1, 2, 3, 4, 5]},
        message_id=msg,
        raw_text=f"score {score}",
    )
    assert ok is True


def test_duplicate_keeps_first(db):
    database, chat_id = db
    day = date(2025, 12, 6)
    assert database.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=day,
        final_score=700,
        details={},
        message_id=10,
        raw_text="first",
    )
    assert not database.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=day,
        final_score=999,
        details={},
        message_id=11,
        raw_text="second",
    )
    rows = database.standings_daily(chat_id, "maptap", day)
    assert len(rows) == 1
    assert rows[0].total_score == 700


def test_daily_standings_ranked(db):
    database, chat_id = db
    day = date(2025, 12, 6)
    _score(database, chat_id, 1, day, 500, 1)
    _score(database, chat_id, 2, day, 703, 2)
    _score(database, chat_id, 3, day, 650, 3)

    rows = database.standings_daily(chat_id, "maptap", day)
    assert [r.user_id for r in rows] == [2, 3, 1]
    assert [r.total_score for r in rows] == [703, 650, 500]

    text = format_daily("maptap", day, rows)
    assert "🥇" in text
    assert "Bob (@bob)" in text
    assert "703" in text


def test_weekly_standings_sum_days_avg(db):
    database, chat_id = db
    # Week of Dec 1–7 2025 (Mon–Sun): Dec 1 is Monday
    _score(database, chat_id, 1, date(2025, 12, 1), 100, 1)
    _score(database, chat_id, 1, date(2025, 12, 2), 200, 2)
    _score(database, chat_id, 2, date(2025, 12, 1), 150, 3)
    # Outside week — ignored
    _score(database, chat_id, 1, date(2025, 12, 8), 999, 4)

    start, end = week_bounds(date(2025, 12, 3))
    assert start == date(2025, 12, 1)
    assert end == date(2025, 12, 7)

    rows = database.standings_range(chat_id, "maptap", start, end)
    assert rows[0].user_id == 1
    assert rows[0].total_score == 300
    assert rows[0].days_played == 2
    assert rows[0].average == 150.0
    assert rows[1].user_id == 2
    assert rows[1].total_score == 150
    assert rows[1].days_played == 1

    text = format_period("this week", "maptap", start, end, rows)
    assert "300 total" in text
    assert "2d" in text
    assert "avg 150.0" in text


def test_monthly_standings(db):
    database, chat_id = db
    _score(database, chat_id, 1, date(2025, 12, 1), 100, 1)
    _score(database, chat_id, 1, date(2025, 12, 15), 200, 2)
    _score(database, chat_id, 2, date(2025, 11, 30), 900, 3)  # prior month
    _score(database, chat_id, 2, date(2025, 12, 10), 50, 4)

    start, end = month_bounds(date(2025, 12, 8))
    assert start == date(2025, 12, 1)
    assert end == date(2025, 12, 31)

    rows = database.standings_range(chat_id, "maptap", start, end)
    assert [r.user_id for r in rows] == [1, 2]
    assert rows[0].total_score == 300
    assert rows[1].total_score == 50


def test_build_messages_with_tz(monkeypatch, db):
    database, chat_id = db
    day = date(2025, 12, 6)
    _score(database, chat_id, 1, day, 700, 1)

    # Freeze "today" via standings.today_in_tz
    from telebrag import standings as st

    monkeypatch.setattr(st, "today_in_tz", lambda tz, now=None: day)

    today_text = build_today_message(database, chat_id, "America/Los_Angeles")
    assert "700" in today_text
    assert "Alice" in today_text

    week_text = build_week_message(database, chat_id, "America/Los_Angeles")
    assert "700 total" in week_text

    month_text = build_month_message(database, chat_id, "America/Los_Angeles")
    assert "700 total" in month_text


def test_user_name_update(db):
    database, chat_id = db
    database.upsert_user(1, "alice2", "Alice Updated")
    day = date(2025, 12, 6)
    _score(database, chat_id, 1, day, 10, 1)
    rows = database.standings_daily(chat_id, "maptap", day)
    assert rows[0].display_name == "Alice Updated"
    assert rows[0].username == "alice2"
