from __future__ import annotations

from datetime import date, datetime, timezone

from telebrag.db import Database
from telebrag.games.wordle import WordleParser, puzzle_date_from_number
from telebrag.standings import format_daily, format_period, week_bounds

SAMPLE = """Wordle 1,234 3/6*

⬛🟨⬛⬛⬛
🟨⬛🟩⬛⬛
🟩🟩🟩🟩🟩"""

parser = WordleParser()


def _dt(year: int = 2024, month: int = 3, day: int = 15) -> datetime:
    return datetime(year, month, day, 12, 0, 0, tzinfo=timezone.utc)


def test_epoch_and_known_numbers():
    assert puzzle_date_from_number(0) == date(2021, 6, 19)
    assert puzzle_date_from_number(1) == date(2021, 6, 20)
    assert puzzle_date_from_number(1000) == date(2024, 3, 15)
    assert puzzle_date_from_number(1234) == date(2024, 11, 4)


def test_normal_solve_hard_mode_comma_number():
    result = parser.parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "wordle"
    assert result.puzzle_date == date(2024, 11, 4)
    assert result.final_score == 3
    assert result.details["puzzle_number"] == 1234
    assert result.details["hard_mode"] is True
    assert result.details["failed"] is False
    assert result.details["guesses"] == 3
    assert result.details["greens"] == 6  # 1 mid + 5 final
    assert result.details["yellows"] == 2
    assert len(result.details["grid"]) == 3


def test_no_comma_number():
    text = """Wordle 1234 2/6
⬛⬛⬛⬛🟩
🟩🟩🟩🟩🟩"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.details["puzzle_number"] == 1234
    assert result.final_score == 2


def test_spaced_number():
    text = """Wordle 1 234 4/6
⬛⬛⬛⬛⬛
⬛⬛⬛⬛⬛
⬛⬛⬛⬛⬛
🟩🟩🟩🟩🟩"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.details["puzzle_number"] == 1234


def test_failed_x_of_6():
    text = """Wordle 1000 X/6
⬛🟨⬛⬛⬛
🟨⬛⬛⬛⬛
⬛⬛🟨⬛⬛
⬛🟩⬛⬛⬛
⬛⬛⬛🟨⬛
🟨⬛⬛⬛🟩"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.puzzle_date == date(2024, 3, 15)
    assert result.final_score == 7
    assert result.details["failed"] is True
    assert result.details["guesses"] is None
    assert len(result.details["grid"]) == 6


def test_colorblind_and_light_mode_squares():
    text = """Wordle 10 3/6
⬜🟦⬜⬜⬜
🟦⬜🟧⬜⬜
🟧🟧🟧🟧🟧"""
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 3
    assert result.details["greens"] == 6  # 1 mid + 5 final
    assert result.details["yellows"] == 2


def test_text_before_and_after():
    text = "gg everyone\n\n" + SAMPLE + "\n\nclose one"
    result = parser.parse(text, _dt())
    assert result is not None
    assert result.final_score == 3
    assert result.details["puzzle_number"] == 1234


def test_non_matching_messages():
    junk = [
        "",
        "hello",
        "Wordle is fun",
        "Wordle 100 3/6",  # no grid
        "Wordle 100 3/6\n⬛⬛⬛⬛⬛",  # too few rows
        "Wordle 100 2/6\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n🟩🟩🟩🟩🟩",  # too many rows
        "Wordle 100 3/6\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛",  # not solved
        "Wordle 100 X/6\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n⬛⬛⬛⬛⬛\n🟩🟩🟩🟩🟩",  # fail with green end
    ]
    for text in junk:
        assert parser.parse(text, _dt()) is None, repr(text)


def test_registry_finds_wordle():
    from telebrag.games import try_parse

    result = try_parse(SAMPLE, _dt())
    assert result is not None
    assert result.game == "wordle"


def test_daily_tiebreakers_and_failures(tmp_path):
    db = Database(tmp_path / "w.db")
    chat_id = -42
    db.upsert_chat(chat_id, "g")
    for uid, name in [(1, "A"), (2, "B"), (3, "C"), (4, "D")]:
        db.upsert_user(uid, None, name)

    day = date(2024, 3, 15)

    def add(uid, score, greens, yellows, failed=False, msg=1):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={
                "guesses": None if failed else score,
                "failed": failed,
                "hard_mode": False,
                "greens": greens,
                "yellows": yellows,
                "grid": [],
            },
            message_id=msg,
            raw_text="x",
        )

    # Same guesses: more greens wins; then yellows. Failures last.
    add(1, 4, greens=8, yellows=2, msg=1)  # 4/6
    add(2, 3, greens=5, yellows=1, msg=2)  # best guesses
    add(3, 4, greens=8, yellows=5, msg=3)  # same greens, more yellows than 1
    add(4, 7, greens=10, yellows=10, failed=True, msg=4)

    rows = db.standings_daily(chat_id, "wordle", day)
    assert [r.user_id for r in rows] == [2, 3, 1, 4]

    text = format_daily("wordle", day, rows)
    assert "3/6" in text
    assert "X/6" in text
    assert "🟩" in text


def test_week_month_avg_guesses(tmp_path):
    db = Database(tmp_path / "w2.db")
    chat_id = -7
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, "alice", "Alice")
    db.upsert_user(2, "bob", "Bob")

    def add(uid, day, score, greens, yellows, msg):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={"greens": greens, "yellows": yellows, "failed": score >= 7},
            message_id=msg,
            raw_text="x",
        )

    # Alice: 3 and 5 → avg 4, total 8, greens 10
    add(1, date(2024, 3, 11), 3, 4, 1, 1)  # Mon
    add(1, date(2024, 3, 12), 5, 6, 2, 2)
    # Bob: 4 and 4 → avg 4, total 8, greens 20 → wins tie on greens
    add(2, date(2024, 3, 11), 4, 10, 0, 3)
    add(2, date(2024, 3, 12), 4, 10, 0, 4)

    start, end = week_bounds(date(2024, 3, 13))
    rows = db.standings_range(chat_id, "wordle", start, end)
    assert [r.user_id for r in rows] == [2, 1]
    assert rows[0].average == 4.0
    assert rows[0].total_score == 8
    assert rows[0].greens == 20

    text = format_period("this week", "wordle", start, end, rows)
    assert "avg 4.0" in text
    assert "total 8" in text

    # Fail counts as 7 in average
    db.upsert_user(3, None, "Carol")
    add(3, date(2024, 3, 11), 7, 1, 1, 5)
    rows2 = db.standings_range(chat_id, "wordle", start, end)
    carol = next(r for r in rows2 if r.user_id == 3)
    assert carol.average == 7.0
    assert rows2[-1].user_id == 3
