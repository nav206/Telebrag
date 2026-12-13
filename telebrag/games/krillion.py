from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from telebrag.games.base import ParsedScore

# Dive #1 aired 2026-07-16 (America/New_York calendar day).
# Sources: https://krillion.wiki/guides/krillion-glossary
#          https://krillion.run/archive/  (#148 = 2026-12-10)
KRILLION_EPOCH = date(2026, 7, 16)

# Higher rank = rarer. Used for tie-breaks when totals match.
# Source: https://krillion.wiki/guides/krillion-glossary
# (🦐 is the share-card mark on the header line, not a score tier.)
KRILLION_RARITY_RANK: dict[str, int] = {
    "⬛": 0,  # Miss (0 points)
    "🫧": 1,  # Plankton (10)
    "🤡": 2,  # Too Clever (15)
    "🐟": 3,  # Schooler (30)
    "🦑": 4,  # Rare (60)
    "🏮": 5,  # Deep Cut (85)
    "🌟": 6,  # One in a Krillion (100)
}

_TIER_EMOJIS = frozenset(KRILLION_RARITY_RANK)
_PROMPTS_PER_DIVE = 7

# Number may use commas/spaces on the same line; do not cross newlines (\s would).
_HEADER = re.compile(
    r"Krillion\s+#?\s*(?P<num>\d[\d, ]*)",
    re.IGNORECASE,
)

_SCORE_LINE = re.compile(r"(?P<score>\d{1,4})\s*$", re.MULTILINE)


def puzzle_date_from_number(number: int) -> date:
    """Puzzle #1 → KRILLION_EPOCH; #148 → 2026-12-10."""
    return KRILLION_EPOCH + timedelta(days=number - 1)


def _parse_number(raw: str) -> int | None:
    digits = re.sub(r"[,\s]", "", raw)
    if not digits.isdigit():
        return None
    return int(digits)


def _extract_icons(after_header: str) -> tuple[list[str], int] | None:
    """Return (seven tier emojis, end index in after_header) or None."""
    icons: list[str] = []
    end = 0
    for i, ch in enumerate(after_header):
        if ch in ("\ufe0f", "\ufe0e"):
            continue
        if ch in _TIER_EMOJIS:
            icons.append(ch)
            end = i + 1
            if len(icons) == _PROMPTS_PER_DIVE:
                return icons, end
        elif ch.isspace():
            continue
        elif icons:
            break
    return None


def rarity_score_for(icons: list[str]) -> int:
    """Sum of rarity ranks — higher means more / rarer answers."""
    return sum(KRILLION_RARITY_RANK[e] for e in icons)


class KrillionParser:
    game_name = "krillion"

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        if not text:
            return None

        header = _HEADER.search(text)
        if not header:
            return None

        number = _parse_number(header.group("num"))
        if number is None or number < 1:
            return None

        after = text[header.end() :]
        score_m = _SCORE_LINE.search(after)
        if not score_m:
            return None

        total = int(score_m.group("score"))
        # Max theoretical: 7 × 100 = 700.
        if total < 0 or total > 700:
            return None

        extracted = _extract_icons(after)
        if extracted is None:
            return None
        icons, icons_end = extracted

        end_offset = max(score_m.end(), icons_end)
        matched_text = text[header.start() : header.end() + end_offset].strip()

        return ParsedScore(
            game=self.game_name,
            puzzle_date=puzzle_date_from_number(number),
            final_score=total,
            details={
                "puzzle_number": number,
                "icons": icons,
                "rarity_score": rarity_score_for(icons),
            },
            matched_text=matched_text,
        )


parser = KrillionParser()
