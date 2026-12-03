"""Independent UTF-8 and UCN spellings of an XID start and continuation."""

from __future__ import annotations

from . import keyword_identifiers
from .keyword_identifiers import TYPES, State

HEADS = ("identifier-start", "identifier-continue")
MIN_EDITION = 2023
FUNCTIONS = ("élan", "r·n")
SYMBOLS = tuple(f"_Z{len(name.encode('utf-8'))}{name}i" for name in FUNCTIONS)


def header(state: State) -> str:
    first, second, spelling = state
    first_name = r"\u{E9}lan" if spelling & 1 else FUNCTIONS[0]
    second_name = r"r\N{MIDDLE DOT}n" if spelling & 2 else FUNCTIONS[1]
    return f"{TYPES[first]} {first_name}(int);\n{TYPES[second]} {second_name}(int);\n"


def provider(state: State) -> str:
    return keyword_identifiers.provider(state, names=FUNCTIONS)


def client() -> str:
    return keyword_identifiers.client(FUNCTIONS)
