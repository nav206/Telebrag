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

    def add(uid, score, greens, yellows, failed=False, hard=False, msg=1):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={
                "guesses": None if failed else score,
                "failed": failed,
                "hard_mode": hard,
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


def test_daily_hard_mode_tiebreak(tmp_path):
    db = Database(tmp_path / "wh.db")
    chat_id = -43
    db.upsert_chat(chat_id, "g")
    for uid, name in [(1, "Norm"), (2, "Hard"), (3, "Better"), (4, "FailH"), (5, "FailN")]:
        db.upsert_user(uid, None, name)
    day = date(2024, 3, 15)

    def add(uid, score, *, hard=False, failed=False, greens=5, yellows=1, msg=1):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={
                "guesses": None if failed else score,
                "failed": failed,
                "hard_mode": hard,
                "greens": greens,
                "yellows": yellows,
                "grid": [],
            },
            message_id=msg,
            raw_text="x",
        )

    add(1, 4, hard=False, greens=20, yellows=20, msg=1)  # normal 4
    add(2, 4, hard=True, greens=1, yellows=0, msg=2)  # hard 4 — beats normal at equal guesses
    add(3, 3, hard=False, greens=0, yellows=0, msg=3)  # normal 3 — still beats any 4*
    add(4, 7, hard=True, failed=True, greens=9, yellows=0, msg=4)
    add(5, 7, hard=False, failed=True, greens=10, yellows=0, msg=5)  # more greens among fails

    rows = db.standings_daily(chat_id, "wordle", day)
    assert [r.user_id for r in rows] == [3, 2, 1, 5, 4]
    text = format_daily("wordle", day, rows)
    assert "4/6*" in text



def test_week_month_avg_guesses(tmp_path):
    db = Database(tmp_path / "w2.db")
    chat_id = -7
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, "alice", "Alice")
    db.upsert_user(2, "bob", "Bob")

    def add(uid, day, score, greens, yellows, msg, hard=False):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={
                "greens": greens,
                "yellows": yellows,
                "failed": score >= 7,
                "hard_mode": hard,
            },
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

    # Fail counts as 7 in average (no hard bonus)
    db.upsert_user(3, None, "Carol")
    add(3, date(2024, 3, 11), 7, 1, 1, 5, hard=True)
    rows2 = db.standings_range(chat_id, "wordle", start, end)
    carol = next(r for r in rows2 if r.user_id == 3)
    assert carol.average == 7.0
    assert carol.hard_mode_count == 0
    assert rows2[-1].user_id == 3


def test_period_hard_mode_effective_average(tmp_path):
    db = Database(tmp_path / "w3.db")
    chat_id = -8
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Hard4")
    db.upsert_user(2, None, "Norm3")
    db.upsert_user(3, None, "Norm4")

    def add(uid, day, score, *, hard=False, msg=1):
        db.insert_score(
            chat_id=chat_id,
            user_id=uid,
            game="wordle",
            puzzle_date=day,
            final_score=score,
            details={
                "greens": 5,
                "yellows": 1,
                "failed": False,
                "hard_mode": hard,
                "guesses": score,
            },
            message_id=msg,
            raw_text="x",
        )

    day = date(2024, 3, 11)
    add(1, day, 4, hard=True, msg=1)   # effective 3.5
    add(2, day, 3, hard=False, msg=2)  # effective 3.0 — still beats 4*
    add(3, day, 4, hard=False, msg=3)  # effective 4.0

    start, end = week_bounds(day)
    rows = db.standings_range(chat_id, "wordle", start, end)
    assert [r.user_id for r in rows] == [2, 1, 3]
    assert rows[0].average == 3.0
    assert rows[1].average == 3.5
    assert rows[1].total_score == 4  # raw total unchanged
    assert rows[1].hard_mode_count == 1

    text = format_period("this week", "wordle", start, end, rows)
    assert "avg 3.5" in text
    assert "🔒1" in text
    assert "total 4" in text


def test_configurable_hard_mode_bonus(tmp_path):
    from telebrag.games import rules as rules_mod
    from telebrag.games.rules import StandingsRules, SortDirection

    db = Database(tmp_path / "w4.db")
    chat_id = -9
    db.upsert_chat(chat_id, "g")
    db.upsert_user(1, None, "Hard")
    db.insert_score(
        chat_id=chat_id,
        user_id=1,
        game="wordle",
        puzzle_date=date(2024, 3, 11),
        final_score=4,
        details={"hard_mode": True, "failed": False, "greens": 1, "yellows": 0},
        message_id=1,
        raw_text="x",
    )

    custom = StandingsRules(
        daily_direction=SortDirection.ASC,
        period_metric="avg",
        period_direction=SortDirection.ASC,
        tile_tiebreakers=True,
        hard_mode_daily_tiebreak=True,
        period_hard_mode_bonus=0.25,
    )
    original = rules_mod.rules_for("wordle")
    rules_mod.register_rules("wordle", custom)
    try:
        start, end = week_bounds(date(2024, 3, 11))
        rows = db.standings_range(chat_id, "wordle", start, end)
        assert rows[0].average == 3.75
    finally:
        rules_mod.register_rules("wordle", original)
