"""Virtual exception specifications and the two independent ways to seal an override."""

from __future__ import annotations

from enum import StrEnum
from itertools import product


class Finality(StrEnum):
    OPEN = "open"
    METHOD = "method-final"
    CLASS = "class-final"


State = tuple[bool, bool]  # noexcept, alternate spelling
STATES = tuple(product((False, True), repeat=2))
SYMBOL = "_ZNK3api5Entry5valueEv"


def header(finality: Finality, state: State) -> str:
    nonthrowing, alternate = state
    spec = " noexcept" if nonthrowing else ""
    if alternate:
        spec = f" noexcept({str(nonthrowing).lower()})"
    sealed_class = " final" if finality is Finality.CLASS else ""
    sealed_method = " final" if finality is Finality.METHOD else ""
    return (
        "namespace api {\n"
        f"struct Entry{sealed_class} {{\n"
        f"  virtual int value() const{spec}{sealed_method};\n"
        "};\n"
        "}\n"
    )


def provider(state: State) -> str:
    spec = " noexcept" if state[0] else ""
    return f"int api::Entry::value() const{spec} {{ return 42; }}\n"


DIRECT_CLIENT = "int call(const api::Entry& e) { return e.value(); }\n"
OVERRIDE_CLIENT = (
    "struct Client : api::Entry { int value() const override { return 40; } };\n"
)
