"""Game parsers. Add a new game by creating a module and registering it."""

from telebrag.games.base import ParsedScore, ScoreParser
from telebrag.games.registry import get_parser, get_rules, iter_parsers, try_parse
from telebrag.games.rules import StandingsRules

__all__ = [
    "ParsedScore",
    "ScoreParser",
    "StandingsRules",
    "get_parser",
    "get_rules",
    "iter_parsers",
    "try_parse",
]
