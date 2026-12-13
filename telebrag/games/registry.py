from __future__ import annotations

from datetime import datetime

from telebrag.games.anthropeum import parser as anthropeum_parser
from telebrag.games.base import ParsedScore, ScoreParser
from telebrag.games.factmap import parser as factmap_parser
from telebrag.games.krillion import parser as krillion_parser
from telebrag.games.maptap import parser as maptap_parser
from telebrag.games.rules import (
    ANTHROPEUM_RULES,
    FACTMAP_RULES,
    KRILLION_RULES,
    MAPTAP_RULES,
    WORDLE_RULES,
    StandingsRules,
    register_rules,
    rules_for,
)
from telebrag.games.wordle import parser as wordle_parser

_PARSERS: dict[str, ScoreParser] = {
    maptap_parser.game_name: maptap_parser,
    wordle_parser.game_name: wordle_parser,
    krillion_parser.game_name: krillion_parser,
    factmap_parser.game_name: factmap_parser,
    anthropeum_parser.game_name: anthropeum_parser,
}

register_rules(maptap_parser.game_name, MAPTAP_RULES)
register_rules(wordle_parser.game_name, WORDLE_RULES)
register_rules(krillion_parser.game_name, KRILLION_RULES)
register_rules(factmap_parser.game_name, FACTMAP_RULES)
register_rules(anthropeum_parser.game_name, ANTHROPEUM_RULES)


def register(parser: ScoreParser, rules: StandingsRules | None = None) -> None:
    """Register a game parser (used by tests / future plugins)."""
    _PARSERS[parser.game_name] = parser
    if rules is not None:
        register_rules(parser.game_name, rules)


def get_parser(game_name: str) -> ScoreParser | None:
    return _PARSERS.get(game_name)


def get_rules(game_name: str) -> StandingsRules:
    return rules_for(game_name)


def iter_parsers() -> list[ScoreParser]:
    return list(_PARSERS.values())


def try_parse(text: str, message_dt: datetime) -> ParsedScore | None:
    """Try each registered parser; first match wins."""
    for parser in _PARSERS.values():
        result = parser.parse(text, message_dt)
        if result is not None:
            return result
    return None
