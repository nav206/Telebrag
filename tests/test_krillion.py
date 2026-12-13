from __future__ import annotations

from datetime import date, datetime, timezone

from telebrag.db import Database
from telebrag.games.krillion import (
    KRILLION_EPOCH,
    KRILLION_RARITY_RANK,
    KrillionParser,
    puzzle_date_from_number,
    rarity_score_for,
)
from telebrag.standings import format_daily, format_period, week_bounds

SAMPLE = """Krillion #148 🦐
465

🦑🏮🦑🦑🏮🏮🐟"""

parser = KrillionParser()


def _dt(year: int = 2026, month: int = 12, day: int = 10) -> datetime:
    return datetime(year, month, day, 12, 0, 0, tzinfo=timezone.utc)


def test_epoch_and_known_numbers():
    assert KRILLION_EPOCH == date(2026, 7, 16)
    assert puzzle_date_from_number(1) == date(2026, 7, 16)
    assert puzzle_date_from_number(148) == date(2026, 12, 10)
    assert puzzle_date_from_number(151) == date(2026, 12, 13)


def test_rarity_rank_table():
    # Source: https://krillion.wiki/guides/krillion-glossary
    assert KRILLION_RARITY_RANK["⬛"] < KRILLION_RARITY_RANK["🫧"]
    assert KRILLION_RARITY_RANK["🫧"] < KRILLION_RARITY_RANK["🤡"]
    assert KRILLION_RARITY_RANK["🤡"] < KRILLION_RARITY_RANK["🐟"]
    assert KRILLION_RARITY_RANK["🐟"] < KRILLION_RARITY_RANK["🦑"]
    assert KRILLION_RARITY_RANK["🦑"] < KRILLION_RARITY_RANK["🏮"]
    assert KRILLION_RARITY_RANK["🏮"] < KRILLION_RARITY_RANK["🌟"]
    assert "🦐" not in KRILLION_RARITY_RANK


def test_parse_sample():
    result = parser.parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "krillion"
    assert result.puzzle_date == date(2026, 12, 10)
    assert result.final_score == 465
    assert result.details["puzzle_number"] == 148
    assert result.details["icons"] == list("🦑🏮🦑🦑🏮🏮🐟")
    assert result.details["rarity_score"] == rarity_score_for(list("🦑🏮🦑🦑🏮🏮🐟"))
    assert "Krillion" in result.matched_text
    assert "465" in result.matched_text


def test_optional_hash_and_surrounding_text():
    text = "gg\n\nKrillion 148 🦐 extra\n300\n\n🐟🐟🐟🐟🐟🐟🐟\n\nnice"
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.details["puzzle_number"] == 148
    assert result.final_score == 300


def test_comma_spaced_number():
    text = "Krillion #1,48\n100\n⬛⬛⬛⬛⬛⬛⬛"
    # Comma stripped → 148
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.details["puzzle_number"] == 148


def test_icons_before_score():
    text = """Krillion #10 🦐
🦑🦑🦑🦑🦑🦑🦑
420"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 420
    assert len(result.details["icons"]) == 7


def test_non_matching_messages():
    junk = [
        "",
        "hello",
        "Krillion is fun",
        "Krillion #148 🦐\n465",  # no icons
        "Krillion #148 🦐\n465\n🦑🦑🦑",  # too few icons
        "Krillion ∞ 🦐\n100\n🐟🐟🐟🐟🐟🐟🐟",  # unlimited
        "Krillion #0 🦐\n10\n🫧🫧🫧🫧🫧🫧🫧",  # invalid number
        "Krillion #1 🦐\n999\n🌟🌟🌟🌟🌟🌟🌟",  # over max
    ]
    for text in junk:
        assert parser.parse(text, _dt()) is None, repr(text)


def test_registry_finds_krillion():
    from telebrag.games import try_parse

    result = try_parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "krillion"


def test_daily_ranking_by_total_then_rarity(tmp_path):
    db = Database(tmp_path / "k.db")
    chat_id = -42
    db.upsert_chat(chat_id, "g")
    for uid, name in [(1, "A"), (2, "B"), (3, "C")]:
        db.upsert_user(uid, None, name)

    day = date(2026, 12, 10)

    def add(uid, score, icons, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="krillion",
            puzzle_date=day,
            final_score=score,
            details={
                "puzzle_number": 148,
                "icons": icons,
                "rarity_score": rarity_score_for(icons),
            },
            message_id=msg,
            raw_text="x",
        )

    # Same total: more rare icons (higher rarity_score) wins.
    # A: 3×Rare + 4×Schooler → ranks 4*3+3*4 = 24, points 60*3+30*4 = 300
    add(1, 300, list("🦑🦑🦑🐟🐟🐟🐟"), msg=1)
    # B: 1×Gem + 2×Deep + 4×Schooler → 6+5+5+3*4 = 28, same points? 
    # Use equal totals with different rarity.
    # 🌟(100)+🐟(30)*5 + ⬛(0) = 250, rarity 6+3*5+0 = 21
    # 🏮(85)*2 + 🐟(30)*2 + 🫧(10)*3 = 170+60+30 = 260 — different
    # Equal 300: 🌟×3 = 300, rarity 18
    add(2, 300, list("🌟🌟🌟⬛⬛⬛⬛"), msg=2)  # rarity 18
    # 🦑×5 = 300, rarity 20 — beats gems-only on rarity? 4*5=20 > 18
    add(3, 400, list("🌟🌟🌟🌟⬛⬛⬛"), msg=3)  # higher total wins overall

    rows = db.standings_daily(chat_id, "krillion", day)
    assert [r.user_id for r in rows] == [3, 1, 2]
    assert rows[1].rarity_score > rows[2].rarity_score

    text = format_daily("krillion", day, rows)
    assert "400" in text
    assert "🦑" in text or "🌟" in text


def test_equal_total_rarity_tiebreak(tmp_path):
    db = Database(tmp_path / "k2.db")
    chat_id = -43
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "LowRare")
    db.upsert_user(2, None, "HighRare")
    day = date(2026, 12, 10)

    # Both total 300. HighRare: five Rare + two miss = rarity 20
    # LowRare: three Gem + four miss = rarity 18
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="krillion",
        puzzle_date=day,
        final_score=300,
        details={
            "icons": list("🌟🌟🌟⬛⬛⬛⬛"),
            "rarity_score": rarity_score_for(list("🌟🌟🌟⬛⬛⬛⬛")),
        },
        message_id=1,
        raw_text="a",
    )
    db.insert_score(
        chat_id=chat_id,
        user_id=2,
        game="krillion",
        puzzle_date=day,
        final_score=300,
        details={
            "icons": list("🦑🦑🦑🦑🦑⬛⬛"),
            "rarity_score": rarity_score_for(list("🦑🦑🦑🦑🦑⬛⬛")),
        },
        message_id=2,
        raw_text="b",
    )

    rows = db.standings_daily(chat_id, "krillion", day)
    assert [r.user_id for r in rows] == [2, 1]
    assert rows[0].rarity_score == 20
    assert rows[1].rarity_score == 18


def test_duplicates_keep_first(tmp_path):
    db = Database(tmp_path / "k3.db")
    chat_id = -44
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    day = date(2026, 12, 10)
    icons = list("🐟🐟🐟🐟🐟🐟🐟")
    details = {"icons": icons, "rarity_score": rarity_score_for(icons)}

    assert db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="krillion",
        puzzle_date=day,
        final_score=210,
        details=details,
        message_id=1,
        raw_text="first",
    )
    assert not db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="krillion",
        puzzle_date=day,
        final_score=500,
        details=details,
        message_id=2,
        raw_text="second",
    )
    rows = db.standings_daily(chat_id, "krillion", day)
    assert len(rows) == 1
    assert rows[0].total_score == 210


def test_week_sum_with_rarity_tiebreak(tmp_path):
    db = Database(tmp_path / "k4.db")
    chat_id = -45
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    db.upsert_user(2, None, "Bob")

    def add(uid, day, score, icons, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="krillion",
            puzzle_date=day,
            final_score=score,
            details={
                "icons": icons,
                "rarity_score": rarity_score_for(icons),
            },
            message_id=msg,
            raw_text="x",
        )

    # Equal week totals (400); Bob has higher rarity sum (gems vs schoolers).
    # Alice: 7×Schooler/day → rarity 21/day; points 210 — use fixed 200 totals.
    add(1, date(2026, 12, 7), 200, list("🫧🫧🫧🫧🫧🫧🫧"), 1)  # rarity 7
    add(1, date(2026, 12, 8), 200, list("🫧🫧🫧🫧🫧🫧🫧"), 2)  # rarity 7
    add(2, date(2026, 12, 7), 200, list("🌟🌟⬛⬛⬛⬛⬛"), 3)  # rarity 12
    add(2, date(2026, 12, 8), 200, list("🌟🌟⬛⬛⬛⬛⬛"), 4)  # rarity 12

    start, end = week_bounds(date(2026, 12, 10))
    rows = db.standings_range(chat_id, "krillion", start, end)
    assert [r.user_id for r in rows] == [2, 1]
    assert rows[0].total_score == rows[1].total_score == 400
    assert rows[0].rarity_score > rows[1].rarity_score

    text = format_period("this week", "krillion", start, end, rows)
    assert "400 total" in text
    assert "rarity" in text
