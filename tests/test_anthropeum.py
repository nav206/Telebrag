from __future__ import annotations

from datetime import date, datetime, timezone

from telebrag.db import Database
from telebrag.games.anthropeum import AnthropeumParser
from telebrag.standings import format_daily, week_bounds

SAMPLE = """Anthropeum.com · Nov 29 2026
🟨🟨🟩🟩🟥🟨🟩🟩🟥🟥
45,538 · top 96% of players today!"""

parser = AnthropeumParser()


def _dt() -> datetime:
    return datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def test_parse_sample():
    result = parser.parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "anthropeum"
    assert result.puzzle_date == date(2026, 11, 29)
    assert result.final_score == 45538
    # 🟨🟨🟩🟩🟥🟨🟩🟩🟥🟥 → 4 green, 3 yellow, 3 red
    assert result.details["greens"] == 4
    assert result.details["yellows"] == 3
    assert result.details["reds"] == 3
    assert result.details["percentile"] == 96.0
    assert len(result.details["grid"]) == 10


def test_optional_comma_no_percentile():
    text = """Anthropeum · Nov 29, 2026
🟩🟩🟩🟩🟩🟩🟩🟩🟩🟩
12,000"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.puzzle_date == date(2026, 11, 29)
    assert result.final_score == 12000
    assert result.details["greens"] == 10
    assert result.details["percentile"] is None


def test_surrounding_text():
    text = "fwd:\n" + SAMPLE + "\n\nwow"
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 45538


def test_non_matching():
    junk = [
        "",
        "Anthropeum is neat",
        "Anthropeum.com · Nov 29 2026\n45,538",  # no grid
        "Anthropeum.com · Nov 29 2026\n🟨🟨🟩🟩🟥🟨🟩🟩🟥🟥",  # no score
    ]
    for text in junk:
        assert parser.parse(text, _dt()) is None, repr(text)


def test_registry():
    from telebrag.games import try_parse

    assert try_parse(SAMPLE, _dt()).game == "anthropeum"


def test_tiebreak_greens_yellows_reds(tmp_path):
    db = Database(tmp_path / "a.db")
    chat_id = -55
    db.upsert_chat(chat_id, "g")
    for uid, name in [(1, "A"), (2, "B"), (3, "C"), (4, "D")]:
        db.upsert_user(uid, None, name)
    day = date(2026, 11, 29)

    def add(uid, score, g, y, r, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="anthropeum",
            puzzle_date=day,
            final_score=score,
            details={"greens": g, "yellows": y, "reds": r},
            message_id=msg,
            raw_text="x",
        )

    add(1, 1000, 3, 5, 2, 1)  # same score, fewer greens
    add(2, 1000, 4, 3, 3, 2)  # more greens → ahead of 1
    add(3, 1000, 4, 4, 2, 3)  # same greens, more yellows → ahead of 2
    add(4, 1000, 4, 4, 1, 4)  # same g/y, fewer reds → best among 1000s
    db.upsert_user(5, None, "E")
    add(5, 2000, 0, 0, 10, 5)  # higher total wins overall

    rows = db.standings_daily(chat_id, "anthropeum", day)
    assert [r.user_id for r in rows] == [5, 4, 3, 2, 1]
    text = format_daily("anthropeum", day, rows)
    assert "2000" in text
    assert "🟩" in text


def test_duplicates(tmp_path):
    db = Database(tmp_path / "a2.db")
    chat_id = -56
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    day = date(2026, 11, 29)
    assert db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="anthropeum",
        puzzle_date=day,
        final_score=100,
        details={"greens": 1, "yellows": 0, "reds": 9},
        message_id=1,
        raw_text="a",
    )
    assert not db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="anthropeum",
        puzzle_date=day,
        final_score=99999,
        details={"greens": 10, "yellows": 0, "reds": 0},
        message_id=2,
        raw_text="b",
    )


def test_week_sum(tmp_path):
    db = Database(tmp_path / "a3.db")
    chat_id = -57
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Alice")
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="anthropeum",
        puzzle_date=date(2026, 11, 24),
        final_score=1000,
        details={"greens": 5, "yellows": 5, "reds": 0},
        message_id=1,
        raw_text="x",
    )
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="anthropeum",
        puzzle_date=date(2026, 11, 25),
        final_score=2000,
        details={"greens": 5, "yellows": 5, "reds": 0},
        message_id=2,
        raw_text="x",
    )
    start, end = week_bounds(date(2026, 11, 25))
    rows = db.standings_range(chat_id, "anthropeum", start, end)
    assert rows[0].total_score == 3000
    assert rows[0].greens == 10
