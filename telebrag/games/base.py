from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol


@dataclass(frozen=True)
class ParsedScore:
    """A score extracted from a chat message."""

    game: str
    puzzle_date: date
    final_score: int
    # Round / sub-scores for future consistency stats (Maptap: five ints).
    details: dict
    # Slice of the message that matched, for debugging / display.
    matched_text: str


class ScoreParser(Protocol):
    """One parser module per game implements this interface."""

    @property
    def game_name(self) -> str:
        """Stable game key, e.g. 'maptap'."""
        ...

    def parse(self, text: str, message_dt: datetime) -> ParsedScore | None:
        """Search *inside* text for a score snippet. Return None if no match."""
        ...
