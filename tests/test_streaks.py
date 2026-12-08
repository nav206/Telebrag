from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from telebrag.db import Database
from telebrag.standings import (
    build_streaks_message,
    build_today_message,
    format_daily,
)
from telebrag.streaks import compute_streaks, streak_marker


def test_compute_empty():
    info = compute_streaks([], date(2026, 12, 8))
    assert info.current == 0 and info.best == 0


def test_compute_gap_resets_current_keeps_best():
    today = date(2026, 12, 8)
    dates = [
        date(2026, 12, 1),
        date(2026, 12, 2),
        date(2026, 12, 3),
        # gap
        date(2026, 12, 7),
        date(2026, 12, 8),
    ]
    info = compute_streaks(dates, today)
    assert info.current == 2
    assert info.best == 3


def test_alive_if_only_yesterday():
    today = date(2026, 12, 8)
    dates = [date(2026, 12, 6), date(2026, 12, 7)]
    info = compute_streaks(dates, today)
    assert info.current == 2
    assert info.best == 2


def test_dead_if_missed_yesterday_and_today():
    today = date(2026, 12, 8)
    dates = [date(2026, 12, 5), date(2026, 12, 6)]
    info = compute_streaks(dates, today)
    assert info.current == 0
    assert info.best == 2


def test_same_day_duplicates_ignored():
    today = date(2026, 12, 8)
    dates = [
        date(2026, 12, 7),
        date(2026, 12, 7),
        date(2026, 12, 8),
        date(2026, 12, 8),
    ]
    info = compute_streaks(dates, today)
    assert info.current == 2
    assert info.best == 2


def test_backfilled_out_of_order_dates():
    today = date(2026, 12, 10)
    # Inserted "out of order" but dates form a consecutive run ending yesterday.
    dates = [date(2026, 12, 9), date(2026, 12, 7), date(2026, 12, 8)]
    info = compute_streaks(dates, today)
    assert info.current == 3
    assert info.best == 3


def test_timezone_day_boundary_uses_caller_today():
    # 2026-12-09 07:00 UTC is still Dec 8 evening in LA.
    now_utc = datetime(2026, 12, 9, 7, 0, tzinfo=timezone.utc)
    from telebrag.standings import today_in_tz

    today_la = today_in_tz("America/Los_Angeles", now=now_utc)
    assert today_la == date(2026, 12, 8)
    info = compute_streaks([date(2026, 12, 7), date(2026, 12, 8)], today_la)
    assert info.current == 2


def test_streak_marker_threshold():
    assert streak_marker(0) == ""
    assert streak_marker(1) == ""
    assert streak_marker(2) == " 🔥2"
    assert streak_marker(5) == " 🔥5"


def test_db_streaks_per_game_and_duplicates(tmp_path, monkeypatch):
    from telebrag import standings as st

    db = Database(tmp_path / "s.db")
    chat_id = -99
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, "alice", "Alice")
    db.upsert_user(2, "bob", "Bob")

    def add(uid, game, day, score, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game=game,
            puzzle_date=day,
            final_score=score,
            details={},
            message_id=msg,
            raw_text="x",
        )

    # Alice maptap: 3-day streak ending today; Wordle: only today
    add(1, "maptap", date(2026, 12, 6), 100, 1)
    add(1, "maptap", date(2026, 12, 7), 110, 2)
    add(1, "maptap", date(2026, 12, 8), 120, 3)
    # Duplicate same day ignored by UNIQUE
    assert not db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="maptap",
        puzzle_date=date(2026, 12, 8),
        final_score=999,
        details={},
        message_id=99,
        raw_text="dup",
    )
    add(1, "wordle", date(2026, 12, 8), 3, 4)

    # Bob maptap: gap, current 0, best 2
    add(2, "maptap", date(2026, 12, 1), 50, 5)
    add(2, "maptap", date(2026, 12, 2), 60, 6)
    add(2, "maptap", date(2026, 12, 5), 70, 7)

    monkeypatch.setattr(st, "today_in_tz", lambda tz, now=None: date(2026, 12, 8))
    text = build_streaks_message(db, chat_id, "America/Los_Angeles")
    assert "maptap" in text
    assert "wordle" in text
    assert "🔥3" in text
    assert "best 3" in text
    assert "best 2" in text
    assert "Alice" in text and "Bob" in text

    today_text = build_today_message(db, chat_id, "America/Los_Angeles")
    assert "🔥3" in today_text  # Alice maptap streak on /today
    assert "Alice (@alice) 🔥3" in today_text or "🔥3" in today_text


def test_format_daily_includes_marker():
    from telebrag.db import StandingRow

    rows = [
        StandingRow(
            user_id=1,
            display_name="Alice",
            username="alice",
            total_score=100,
            days_played=1,
            average=100.0,
        )
    ]
    text = format_daily("maptap", date(2026, 12, 8), rows, streaks={1: 4})
    assert "Alice (@alice) 🔥4" in text
    text2 = format_daily("maptap", date(2026, 12, 8), rows, streaks={1: 1})
    assert "🔥" not in text2
