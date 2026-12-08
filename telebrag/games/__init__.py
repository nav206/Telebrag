"""Game parsers. Add a new game by creating a module and registering it."""

from telebrag.games.base import ParsedScore, ScoreParser
from telebrag.games.registry import get_parser, iter_parsers, try_parse

__all__ = [
    "ParsedScore",
    "ScoreParser",
    "get_parser",
    "iter_parsers",
    "try_parse",
]
