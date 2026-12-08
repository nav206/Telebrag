from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal


class SortDirection(str, Enum):
    ASC = "ASC"
    DESC = "DESC"


@dataclass(frozen=True)
class StandingsRules:
    """How a game ranks on daily and period boards."""

    # Primary daily key is scores.final_score.
    daily_direction: SortDirection
    # Period primary metric: sum or average of final_score.
    period_metric: Literal["sum", "avg"]
    period_direction: SortDirection
    # When True, break ties by greens DESC then yellows DESC (from details_json).
    tile_tiebreakers: bool = False


MAPTAP_RULES = StandingsRules(
    daily_direction=SortDirection.DESC,
    period_metric="sum",
    period_direction=SortDirection.DESC,
    tile_tiebreakers=False,
)

WORDLE_RULES = StandingsRules(
    daily_direction=SortDirection.ASC,
    period_metric="avg",
    period_direction=SortDirection.ASC,
    tile_tiebreakers=True,
)

_RULES: dict[str, StandingsRules] = {
    "maptap": MAPTAP_RULES,
    "wordle": WORDLE_RULES,
}


def rules_for(game: str) -> StandingsRules:
    return _RULES.get(game, MAPTAP_RULES)


def register_rules(game: str, rules: StandingsRules) -> None:
    _RULES[game] = rules
