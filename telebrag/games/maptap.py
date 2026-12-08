from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from telebrag.games.base import ParsedScore

# Optional https?:// and www.; month name + day; five round scores; Final score.
_HEADER = re.compile(
    r"(?:https?://)?(?:www\.)?maptap\.gg\s+"
    r"(?P<month>January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+(?P<day>\d{1,2})",
    re.IGNORECASE,
)

_ROUNDS = re.compile(
    r"(?P<r1>\d+)\s*\S+\s+"
    r"(?P<r2>\d+)\s*\S+\s+"
    r"(?P<r3>\d+)\s*\S+\s+"
    r"(?P<r4>\d+)\s*\S+\s+"
    r"(?P<r5>\d+)\s*\S+",
)

_FINAL = re.compile(
    r"Final\s+score\s*:\s*(?P<score>\d+)",
    re.IGNORECASE,
)

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

# If inferred date is more than this many days ahead of the message date, roll back a year.
_FUTURE_TOLERANCE_DAYS = 3


def _infer_puzzle_date(month: int, day: int, message_dt: datetime) -> date:
    year = message_dt.year
    try:
        candidate = date(year, month, day)
    except ValueError:
        # Invalid calendar day for that year (e.g. Feb 29) — try previous year once.
        candidate = date(year - 1, month, day)

    msg_day = message_dt.date()
    if candidate > msg_day + timedelta(days=_FUTURE_TOLERANCE_DAYS):
        candidate = date(year - 1, month, day)
    return candidate


class MaptapParser:
    game_name = "maptap"

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        if not text:
            return None

        header = _HEADER.search(text)
        if not header:
            return None

        # Search for rounds and final after the header so stray numbers elsewhere don't match.
        rest = text[header.end() :]
        rounds = _ROUNDS.search(rest)
        final = _FINAL.search(rest)
        if not rounds or not final:
            return None

        # Require a sensible order: rounds before final score in the matched region.
        if rounds.start() > final.start():
            return None

        month = _MONTHS[header.group("month").lower()]
        day = int(header.group("day"))
        try:
            puzzle_date = _infer_puzzle_date(month, day, message_dt)
        except ValueError:
            return None

        round_scores = [
            int(rounds.group("r1")),
            int(rounds.group("r2")),
            int(rounds.group("r3")),
            int(rounds.group("r4")),
            int(rounds.group("r5")),
        ]
        final_score = int(final.group("score"))

        matched_start = header.start()
        matched_end = header.end() + final.end()
        matched_text = text[matched_start:matched_end].strip()

        return ParsedScore(
            game=self.game_name,
            puzzle_date=puzzle_date,
            final_score=final_score,
            details={"rounds": round_scores},
            matched_text=matched_text,
        )


parser = MaptapParser()
