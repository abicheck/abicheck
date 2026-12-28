"""The representative edit of a class, carried into another scope or standard.

A class whose edit names no operand type still has two factors: the scope its
declarations stand in and the standard both programs are read under. The
fixture and the edit of ``abiforge.model.api_basis`` are written once; this
module puts them into a scope and leaves their text alone.
"""

from __future__ import annotations

import re
from functools import cache

from abiforge.model.api_basis import FAMILIES, ApiEdit, Family
from abiforge.model.api_variants.core import Instance, Pair
from abiforge.model.api_variants.older import older
from abiforge.model.api_variants.types import lang

_YEAR = {
    201103: "c++11",
    201402: "c++14",
    201703: "c++17",
    202002: "c++20",
    202100: "c++23",
}


@cache
def basis() -> dict[str, tuple[Family, ApiEdit]]:
    """The first basis edit of every class that has one."""
    out: dict[str, tuple[Family, ApiEdit]] = {}
    for family in FAMILIES:
        for edit in family.edits:
            for cls in edit.classes:
                out.setdefault(cls, (family, edit))
    return older() | out


def since(cls: str) -> str:
    """The first C++ standard that has the class's fixture and edit."""
    family, edit = basis()[cls]
    first = max(family.fixtures[edit.fixture].since, edit.since or 0)
    return _YEAR[first]


def c_only(cls: str) -> bool:
    """Whether the client is written with ``_Generic``, which C++ lacks."""
    family, edit = basis()[cls]
    return "_Generic" in family.fixtures[edit.fixture].client


def _split(text: str) -> tuple[str, str]:
    """Preprocessor lines first: no scope may hold an ``#include``."""
    found = [x for x in text.split("\n") if x.lstrip().startswith("#include")]
    rest = [x for x in text.split("\n") if not x.lstrip().startswith("#include")]
    return "\n".join(found), "\n".join(rest)


def _befriended(header: str, client: str) -> bool:
    """Whether the client defines a class the header names as a friend."""
    friends = re.findall(r"\bfriend class (\w+);", header)
    return any(re.search(rf"\bclass {name} \{{", client) for name in friends)


def carried_pair(inst: Instance) -> Pair:
    family, edit = basis()[inst.cls]
    fixture = family.fixtures[edit.fixture]
    c_family = family.lang == "c"

    def wrap(text: str) -> str:
        top, rest = _split(text)
        if c_family and lang(inst.std) == "c++":
            rest = f'extern "C" {{\n{rest}\n}}'
        return f"{top}\n{inst.scope.wrap(rest)}"

    header = fixture.header if edit.header is None else edit.header
    source = fixture.source if edit.source is None else edit.source
    using = f"using namespace {inst.scope.path[:-2]};\n" if inst.scope.path else ""
    top, decls = _split(fixture.client_decl)
    if _befriended(fixture.header, decls):
        # A friend is a class of the scope that befriends it ([namespace.memdef]/3).
        decls = inst.scope.wrap(decls)

    def beside(text: str | None) -> tuple[tuple[str, str], ...]:
        """The fixture's second header; ``""``: this release has none."""
        text = fixture.file_text if text is None else text
        return ((fixture.file, text),) if fixture.file and text else ()

    return Pair(
        (
            f"#include <stddef.h>\n{wrap(fixture.header)}",
            f"#include <stddef.h>\n{wrap(header)}",
        ),
        (wrap(fixture.source), wrap(source)),
        fixture.client,
        f"{top}\n{using}{decls}",
        (beside(None), beside(edit.file_text)),
    )
