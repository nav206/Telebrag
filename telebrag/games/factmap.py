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

# FactMap · Nov 17, 2026 🌍  (separator / trailing emoji optional)
_HEADER = re.compile(
    r"FactMap\s*[·•.\-–—:]?\s*"
    r"(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+"
    r"(?P<day>\d{1,2})\s*,?\s*(?P<year>\d{4})",
    re.IGNORECASE,
)

# 🟡 635 💡   — color token, score, optional hint bulb
_ROUND = re.compile(
    r"(?P<color>\S+)\s+(?P<score>\d{1,5})\s*(?P<hint>💡)?",
)

# 2,944 / 5,000 · Explorer
_TOTAL = re.compile(
    r"(?P<total>[\d,]+)\s*/\s*(?P<cap>[\d,]+)"
    r"(?:\s*[·•.\-–—]\s*(?P<title>[^\n]+))?",
)

_ROUNDS_N = 5


def _parse_int(raw: str) -> int | None:
    digits = re.sub(r"[,\s]", "", raw)
    if not digits.isdigit():
        return None
    return int(digits)


class FactmapParser:
    game_name = "factmap"

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        if not text:
            return None

        header = _HEADER.search(text)
        if not header:
            return None

        month = _MONTHS.get(header.group("month").lower())
        if month is None:
            return None
        day = int(header.group("day"))
        year = int(header.group("year"))
        try:
            puzzle_date = date(year, month, day)
        except ValueError:
            return None

        after = text[header.end() :]
        total_m = _TOTAL.search(after)
        if not total_m:
            return None

        total = _parse_int(total_m.group("total"))
        cap = _parse_int(total_m.group("cap"))
        if total is None or cap is None:
            return None
        if total < 0 or total > 5000 or cap <= 0:
            return None

        title = (total_m.group("title") or "").strip() or None
        if title:
            # Drop trailing URL if glued onto the title somehow.
            title = re.split(r"https?://|www\.", title, maxsplit=1)[0].strip(" ·•.-–—")
            title = title or None

        # Collect five round lines between header and total (tolerant of blanks).
        region = after[: total_m.start()]
        rounds: list[dict] = []
        hints = 0
        for m in _ROUND.finditer(region):
            color = m.group("color")
            # Skip accidental matches on URLs / bare numbers without a color token.
            if color.isdigit() or "factmap" in color.lower() or "." in color:
                continue
            score = int(m.group("score"))
            hinted = bool(m.group("hint"))
            if hinted:
                hints += 1
            rounds.append({"color": color, "score": score, "hint": hinted})
            if len(rounds) >= _ROUNDS_N:
                break

        if len(rounds) != _ROUNDS_N:
            return None

        round_sum = sum(r["score"] for r in rounds)
        # Trust the total line; keep round_sum for diagnostics.
        end_offset = header.end() + total_m.end()
        matched_text = text[header.start() : end_offset].strip()

        return ParsedScore(
            game=self.game_name,
            puzzle_date=puzzle_date,
            final_score=total,
            details={
                "rounds": rounds,
                "hints": hints,
                "cap": cap,
                "title": title,
                "round_sum": round_sum,
            },
            matched_text=matched_text,
        )


parser = FactmapParser()
