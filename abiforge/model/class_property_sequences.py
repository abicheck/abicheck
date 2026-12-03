"""Independent C++26 class property sequences and derivation probes."""

from __future__ import annotations

from itertools import product

HEAD = "class-property-specifier-seq"
MIN_EDITION = 2026
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))
CLASSES = ("final", "Other")
INVALID = ("struct D final final {};", "struct D FINAL_PROPERTY final : Parent {};")
_PREAMBLE = """extern "C" int anchor();
#define FINAL_PROPERTY final
#define NOTE_FINAL __attribute__((annotate("final"), annotate("text) final (end")))
struct Parent {};
"""


def header(state: State) -> str:
    first, second, form = state
    declarations = []
    for index, (name, sealed) in enumerate(zip(CLASSES, (first, second), strict=True)):
        alternate = bool(form & (1 << index))
        note = " NOTE_FINAL" if alternate else ""
        marker = (" FINAL_PROPERTY" if alternate else " final") if sealed else ""
        kind, base = ("struct", "") if index == 0 else ("class", " : public Parent")
        declarations.append(f"{kind}{note} {name}{marker}{base} {{}};\n")
    return _PREAMBLE + "".join(declarations)


def class_client(name: str) -> str:
    return f"struct Derived : {name} {{}};\n"
