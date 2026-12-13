from __future__ import annotations

import re
from datetime import date, datetime

from telebrag.games.base import ParsedScore

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

# Anthropeum.com · Nov 29 2026   (optional .com / comma after day)
_HEADER = re.compile(
    r"Anthropeum(?:\.com)?\s*[·•.\-–—:]?\s*"
    r"(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+"
    r"(?P<day>\d{1,2})\s*,?\s*(?P<year>\d{4})",
    re.IGNORECASE,
)

_GREEN = frozenset("🟩")
_YELLOW = frozenset("🟨")
_RED = frozenset("🟥")
_SQUARE = r"(?:(?:🟩|🟨|🟥)\ufe0f?)"
_GRID = re.compile(rf"(?P<grid>{_SQUARE}{{5,20}})")

# 45,538 · top 96% of players today!
_SCORE = re.compile(
    r"(?P<score>[\d,]+)"
    r"(?:\s*[·•.\-–—,]?\s*top\s+(?P<pct>\d+(?:\.\d+)?)\s*%)?",
    re.IGNORECASE,
)


def _parse_int(raw: str) -> int | None:
    digits = re.sub(r"[,\s]", "", raw)
    if not digits.isdigit():
        return None
    return int(digits)


def _count_tiles(grid: str) -> tuple[int, int, int]:
    greens = yellows = reds = 0
    for ch in grid:
        if ch == "\ufe0f":
            continue
        if ch in _GREEN:
            greens += 1
        elif ch in _YELLOW:
            yellows += 1
        elif ch in _RED:
            reds += 1
    return greens, yellows, reds


class AnthropeumParser:
    game_name = "anthropeum"

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        if not text:
            return None

        header = _HEADER.search(text)
        if not header:
            return None

        month = _MONTHS.get(header.group("month").lower())
        if month is None:
            return None
        try:
            puzzle_date = date(year=int(header.group("year")), month=month, day=int(header.group("day")))
        except ValueError:
            return None

        after = text[header.end() :]
        grid_m = _GRID.search(after)
        if not grid_m:
            return None

        grid = grid_m.group("grid").replace("\ufe0f", "")
        greens, yellows, reds = _count_tiles(grid)
        if greens + yellows + reds < 5:
            return None

        # Score line after the grid (tolerate missing percentile).
        rest = after[grid_m.end() :]
        score_m = _SCORE.search(rest)
        if not score_m:
            return None
        score = _parse_int(score_m.group("score"))
        if score is None or score < 0:
            return None

        pct_raw = score_m.group("pct")
        percentile = float(pct_raw) if pct_raw is not None else None

        end_offset = header.end() + grid_m.end() + score_m.end()
        matched_text = text[header.start() : end_offset].strip()

        return ParsedScore(
            game=self.game_name,
            puzzle_date=puzzle_date,
            final_score=score,
            details={
                "grid": grid,
                "greens": greens,
                "yellows": yellows,
                "reds": reds,
                "percentile": percentile,
            },
            matched_text=matched_text,
        )


parser = AnthropeumParser()
