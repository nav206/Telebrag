from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

# Hard-mode Wordle solves count as guesses minus this for week/month averages.
# Kept below 1.0 so a normal N always beats an (N+1)* hard solve.
WORDLE_HARD_MODE_BONUS = 0.5


class SortDirection(str, Enum):
    ASC = "ASC"
    DESC = "DESC"


@dataclass(frozen=True)
class StandingsRules:
    """How a game ranks on daily and period boards."""

    # Primary daily key is scores.final_score.
    daily_direction: SortDirection
    # Period primary metric: sum or average of final_score (or effective score).
    period_metric: Literal["sum", "avg"]
    period_direction: SortDirection
    # When True, break ties by greens DESC then yellows DESC (from details_json).
    tile_tiebreakers: bool = False
    # When True, break ties by rarity_score DESC (Krillion icon rarity sum).
    rarity_tiebreakers: bool = False
    # When True, break ties by hints ASC (FactMap: fewer 💡 wins).
    hint_tiebreakers: bool = False
    # When True, at equal final_score prefer hard_mode solves (not failures).
    hard_mode_daily_tiebreak: bool = False
    # If set, period averages use effective guesses (hard solve = score - bonus).
    period_hard_mode_bonus: float | None = None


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
    hard_mode_daily_tiebreak=True,
    period_hard_mode_bonus=WORDLE_HARD_MODE_BONUS,
)

KRILLION_RULES = StandingsRules(
    daily_direction=SortDirection.DESC,
    period_metric="sum",
    period_direction=SortDirection.DESC,
    rarity_tiebreakers=True,
)

FACTMAP_RULES = StandingsRules(
    daily_direction=SortDirection.DESC,
    period_metric="sum",
    period_direction=SortDirection.DESC,
    hint_tiebreakers=True,
)

# Higher score better; ties → more greens, more yellows, fewer reds.
ANTHROPEUM_RULES = StandingsRules(
    daily_direction=SortDirection.DESC,
    period_metric="sum",
    period_direction=SortDirection.DESC,
    tile_tiebreakers=True,
)

_RULES: dict[str, StandingsRules] = {
    "maptap": MAPTAP_RULES,
    "wordle": WORDLE_RULES,
    "krillion": KRILLION_RULES,
    "factmap": FACTMAP_RULES,
    "anthropeum": ANTHROPEUM_RULES,
}


def rules_for(game: str) -> StandingsRules:
    return _RULES.get(game, MAPTAP_RULES)


def register_rules(game: str, rules: StandingsRules) -> None:
    _RULES[game] = rules
