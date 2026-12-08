from __future__ import annotations

from datetime import datetime

from telebrag.games.base import ParsedScore, ScoreParser
from telebrag.games.maptap import parser as maptap_parser

_PARSERS: dict[str, ScoreParser] = {
    maptap_parser.game_name: maptap_parser,
}


def register(parser: ScoreParser) -> None:
    """Register a game parser (used by tests / future plugins)."""
    _PARSERS[parser.game_name] = parser


def get_parser(game_name: str) -> ScoreParser | None:
    return _PARSERS.get(game_name)


def iter_parsers() -> list[ScoreParser]:
    return list(_PARSERS.values())


def try_parse(text: str, message_dt: datetime) -> ParsedScore | None:
    """Try each registered parser; first match wins."""
    for parser in _PARSERS.values():
        result = parser.parse(text, message_dt)
        if result is not None:
            return result
    return None
