from __future__ import annotations

from datetime import datetime, timezone

import pytest

from telebrag.games.maptap import MaptapParser

SAMPLE = """www.maptap.gg December 6
81✨ 92🏆 61😟 57😕 79👏
Final score: 703"""

parser = MaptapParser()


def _dt(year: int, month: int, day: int, hour: int = 12) -> datetime:
    return datetime(year, month, day, hour, 0, 0, tzinfo=timezone.utc)


def test_sample_message():
    result = parser.parse(SAMPLE, _dt(2025, 12, 6))
    assert result is not None
    assert result.game == "maptap"
    assert result.puzzle_date.isoformat() == "2025-12-06"
    assert result.final_score == 703
    assert result.details["rounds"] == [81, 92, 61, 57, 79]


def test_live_group_message_variant_emojis():
    text = """www.maptap.gg December 8
93🏆 95🏅 67🫢 84💫 29❄️
Final score: 661"""
    result = parser.parse(text, _dt(2026, 12, 8, 18))
    assert result is not None
    assert result.puzzle_date.isoformat() == "2026-12-08"
    assert result.final_score == 661
    assert result.details["rounds"] == [93, 95, 67, 84, 29]


def test_text_before_and_after():
    text = (
        "nailed it today!!\n\n"
        + SAMPLE
        + "\n\nbeat that @alice"
    )
    result = parser.parse(text, _dt(2025, 12, 6))
    assert result is not None
    assert result.final_score == 703
    assert result.puzzle_date.isoformat() == "2025-12-06"


def test_https_and_www_variants():
    variants = [
        "https://www.maptap.gg December 6\n10✨ 20🏆 30😟 40😕 50👏\nFinal score: 150",
        "http://maptap.gg December 6\n10✨ 20🏆 30😟 40😕 50👏\nFinal score: 150",
        "maptap.gg December 6\n10✨ 20🏆 30😟 40😕 50👏\nFinal score: 150",
        "HTTPS://WWW.MAPTAP.GG December 6\n10a 20b 30c 40d 50e\nFinal score: 150",
    ]
    for text in variants:
        result = parser.parse(text, _dt(2025, 12, 6))
        assert result is not None, text
        assert result.final_score == 150


def test_extra_whitespace():
    text = "www.maptap.gg   December   6\n\n81✨   92🏆  61😟  57😕  79👏\n\nFinal   score:   703"
    result = parser.parse(text, _dt(2025, 12, 7))
    assert result is not None
    assert result.final_score == 703
    assert result.details["rounds"] == [81, 92, 61, 57, 79]


def test_year_rollover_december_posted_in_january():
    # December 30 puzzle shared on Jan 2 → previous year
    text = """www.maptap.gg December 30
10✨ 20🏆 30😟 40😕 50👏
Final score: 150"""
    result = parser.parse(text, _dt(2026, 1, 2))
    assert result is not None
    assert result.puzzle_date.isoformat() == "2025-12-30"


def test_year_same_when_not_far_future():
    # Dec 8 puzzle on Dec 6 message date → same year (only 2 days ahead, within tolerance)
    text = """www.maptap.gg December 8
10✨ 20🏆 30😟 40😕 50👏
Final score: 150"""
    result = parser.parse(text, _dt(2025, 12, 6))
    assert result is not None
    assert result.puzzle_date.isoformat() == "2025-12-08"


def test_year_rolls_when_more_than_tolerance():
    # Dec 20 on Jan 2 is far in the "future" for year=2026 → roll to 2025
    text = """www.maptap.gg December 20
10✨ 20🏆 30😟 40😕 50👏
Final score: 150"""
    result = parser.parse(text, _dt(2026, 1, 2))
    assert result is not None
    assert result.puzzle_date.isoformat() == "2025-12-20"


def test_non_matching_messages():
    junk = [
        "",
        "hello world",
        "Final score: 703",
        "www.maptap.gg December 6\njust chatting",
        "www.example.com December 6\n10✨ 20🏆 30😟 40😕 50👏\nFinal score: 150",
        "I scored 703 on maptap today",
        "www.maptap.gg\nFinal score: 100",
    ]
    for text in junk:
        assert parser.parse(text, _dt(2025, 12, 6)) is None, repr(text)


def test_single_digit_day():
    text = """www.maptap.gg March 3
1✨ 2🏆 3😟 4😕 5👏
Final score: 15"""
    result = parser.parse(text, _dt(2025, 3, 3))
    assert result is not None
    assert result.puzzle_date.isoformat() == "2025-03-03"
    assert result.final_score == 15


def test_registry_try_parse():
    from telebrag.games import try_parse

    result = try_parse(SAMPLE, _dt(2025, 12, 6))
    assert result is not None
    assert result.game == "maptap"
