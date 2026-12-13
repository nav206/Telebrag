from __future__ import annotations

from datetime import date, datetime, timezone

from telebrag.db import Database
from telebrag.games.factmap import FactmapParser
from telebrag.standings import format_daily, format_period, week_bounds

SAMPLE = """FactMap · Nov 17, 2026 🌍

🟡 635 💡
🟠 545 💡
🟢 955
🟡 809
🔴 0 💡

2,944 / 5,000 · Explorer
www.factmap.world/"""

parser = FactmapParser()


def _dt() -> datetime:
    return datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


def test_parse_sample():
    result = parser.parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "factmap"
    assert result.puzzle_date == date(2026, 11, 17)
    assert result.final_score == 2944
    assert result.details["hints"] == 3
    assert result.details["cap"] == 5000
    assert result.details["title"] == "Explorer"
    assert result.details["round_sum"] == 635 + 545 + 955 + 809 + 0
    assert len(result.details["rounds"]) == 5
    assert result.details["rounds"][0]["hint"] is True
    assert result.details["rounds"][2]["hint"] is False


def test_no_hints_compact_no_url():
    text = """FactMap Nov 17 2026
🟡 100
🟠 200
🟢 300
🟡 400
🔴 500
1,500 / 5,000 · Scout"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 1500
    assert result.details["hints"] == 0
    assert result.details["title"] == "Scout"


def test_surrounding_and_forward_text():
    text = "check this out\n\n" + SAMPLE + "\n\nnice"
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 2944


def test_trust_total_over_round_sum():
    # Rounds sum to 100 but total line says 90 — trust total.
    text = """FactMap · Jan 2, 2026
🟡 20
🟠 20
🟢 20
🟡 20
🔴 20
90 / 5,000"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 90
    assert result.details["round_sum"] == 100


def test_non_matching():
    junk = [
        "",
        "hello",
        "FactMap is fun",
        "FactMap · Nov 17, 2026\n🟡 1\n2 / 5,000",  # too few rounds
        "FactMap · Nov 17, 2026\n🟡 1\n🟠 1\n🟢 1\n🟡 1\n🔴 1",  # no total
    ]
    for text in junk:
        assert parser.parse(text, _dt()) is None, repr(text)


def test_registry_finds_factmap():
    from telebrag.games import try_parse

    result = try_parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "factmap"


def test_daily_total_then_fewer_hints(tmp_path):
    db = Database(tmp_path / "fm.db")
    chat_id = -42
    db.upsert_chat(chat_id, "g")
    for uid, name in [(1, "A"), (2, "B"), (3, "C")]:
        db.upsert_user(uid, None, name)
    day = date(2026, 11, 17)

    def add(uid, score, hints, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="factmap",
            puzzle_date=day,
            final_score=score,
            details={"hints": hints, "title": "Explorer"},
            message_id=msg,
            raw_text="x",
        )

    add(1, 2000, hints=4, msg=1)
    add(2, 2000, hints=1, msg=2)  # same total, fewer hints wins
    add(3, 2500, hints=5, msg=3)  # higher total wins overall

    rows = db.standings_daily(chat_id, "factmap", day)
    assert [r.user_id for r in rows] == [3, 2, 1]
    text = format_daily("factmap", day, rows)
    assert "2500" in text
    assert "💡" in text


def test_week_sum_hint_tiebreak(tmp_path):
    db = Database(tmp_path / "fm2.db")
    chat_id = -43
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    db.upsert_user(2, None, "Bob")

    def add(uid, day, score, hints, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="factmap",
            puzzle_date=day,
            final_score=score,
            details={"hints": hints},
            message_id=msg,
            raw_text="x",
        )

    add(1, date(2026, 11, 16), 1000, 3, 1)
    add(1, date(2026, 11, 17), 1000, 3, 2)
    add(2, date(2026, 11, 16), 1000, 1, 3)
    add(2, date(2026, 11, 17), 1000, 0, 4)

    start, end = week_bounds(date(2026, 11, 17))
    rows = db.standings_range(chat_id, "factmap", start, end)
    assert [r.user_id for r in rows] == [2, 1]
    assert rows[0].hints < rows[1].hints
    text = format_period("this week", "factmap", start, end, rows)
    assert "💡" in text


def test_duplicates(tmp_path):
    db = Database(tmp_path / "fm3.db")
    chat_id = -44
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    day = date(2026, 11, 17)
    assert db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="factmap",
        puzzle_date=day,
        final_score=1000,
        details={"hints": 0},
        message_id=1,
        raw_text="a",
    )
    assert not db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="factmap",
        puzzle_date=day,
        final_score=4000,
        details={"hints": 0},
        message_id=2,
        raw_text="b",
    )
    rows = db.standings_daily(chat_id, "factmap", day)
    assert len(rows) == 1 and rows[0].total_score == 1000
