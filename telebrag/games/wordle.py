from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from telebrag.games.base import ParsedScore

# Wordle #0 shipped on 2021-06-19.
WORDLE_EPOCH = date(2021, 6, 19)

_HEADER = re.compile(
    r"Wordle\s+(?P<num>\d[\d,\s]*?)\s+(?P<guesses>X|\d)\s*/\s*6(?P<hard>\*)?",
    re.IGNORECASE,
)

# Dark/light absent, yellow/blue present, green/orange correct.
_SQUARE = r"(?:(?:⬛|⬜|🟨|🟦|🟩|🟧)\ufe0f?)"
_ROW = re.compile(rf"(?P<row>{_SQUARE}{{5}})")

_GREEN = frozenset("🟩🟧")
_YELLOW = frozenset("🟨🟦")
_ABSENT = frozenset("⬛⬜")


def puzzle_date_from_number(number: int) -> date:
    return WORDLE_EPOCH + timedelta(days=number)


def _parse_number(raw: str) -> int | None:
    digits = re.sub(r"[,\s]", "", raw)
    if not digits.isdigit():
        return None
    return int(digits)


def _square_kind(ch: str) -> str | None:
    if ch in _GREEN:
        return "green"
    if ch in _YELLOW:
        return "yellow"
    if ch in _ABSENT:
        return "absent"
    return None


def _count_tiles(rows: list[str]) -> tuple[int, int]:
    greens = yellows = 0
    for row in rows:
        # Iterate grapheme-ish: each square is one emoji char (no ZWJ sequences here).
        for ch in row:
            if ch == "\ufe0f":
                continue
            kind = _square_kind(ch)
            if kind == "green":
                greens += 1
            elif kind == "yellow":
                yellows += 1
    return greens, yellows


class WordleParser:
    game_name = "wordle"

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        if not text:
            return None

        header = _HEADER.search(text)
        if not header:
            return None

        number = _parse_number(header.group("num"))
        if number is None:
            return None

        guess_token = header.group("guesses").upper()
        failed = guess_token == "X"
        if failed:
            guess_count = 6
            ranking_score = 7  # fails rank below solves; avg treats fail as 7
        else:
            guess_count = int(guess_token)
            if guess_count < 1 or guess_count > 6:
                return None
            ranking_score = guess_count

        hard_mode = bool(header.group("hard"))

        # Collect consecutive 5-square rows after the header line.
        after = text[header.end() :]
        rows: list[str] = []
        pos = 0
        while True:
            m = _ROW.search(after, pos)
            if not m:
                break
            # Allow only whitespace between header/rows; stop at non-grid content.
            gap = after[pos : m.start()]
            if gap.strip():
                break
            # Also stop if we've already got enough rows and next content isn't a row.
            row = m.group("row").replace("\ufe0f", "")
            rows.append(row)
            pos = m.end()
            if len(rows) >= guess_count:
                # Peek: if more grid rows follow immediately, invalid.
                nxt = _ROW.search(after, pos)
                if nxt and not after[pos : nxt.start()].strip():
                    return None
                break

        if len(rows) != guess_count:
            return None

        # Solved boards must end in a full green row; failures must not.
        last = rows[-1]
        last_greens = sum(1 for ch in last if ch in _GREEN)
        if failed:
            if last_greens == 5:
                return None
        else:
            if last_greens != 5:
                return None

        greens, yellows = _count_tiles(rows)
        puzzle_date = puzzle_date_from_number(number)

        matched_end = header.end() + pos
        matched_text = text[header.start() : matched_end].strip()

        return ParsedScore(
            game=self.game_name,
            puzzle_date=puzzle_date,
            final_score=ranking_score,
            details={
                "puzzle_number": number,
                "guesses": None if failed else guess_count,
                "failed": failed,
                "hard_mode": hard_mode,
                "greens": greens,
                "yellows": yellows,
                "grid": rows,
            },
            matched_text=matched_text,
        )


parser = WordleParser()
