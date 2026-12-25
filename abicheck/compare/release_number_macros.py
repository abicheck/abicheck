# SPDX-License-Identifier: Apache-2.0
"""Which macros state the number of the release a header belongs to.

Every release changes them, and a client that reads one asks for exactly that.
A name such as ``LIB_VERSION`` only nominates a macro: a configuration format or
a protocol has a version of the same name, and there a client passes the number
on. So a macro is a release number when the macros of its stem show a release in
both headers and the new header shows a later one: its parts
(``LIB_MAJOR``, ``LIB_SUB_VERSION``), or a string that holds the whole
(``"Lua 5.4.6"``). One integer alone (``TLS_VERSION 2``) shows none.

Two numbers (``FOO_VERSION_MAJOR`` and ``_MINOR``) are how a protocol states its
version as well, so they do only when the stem is the name of the library itself.
"""

from __future__ import annotations

import re

from ..model.macro_constants import evaluate
from ..model.macro_definitions import MacroTable
from ..model.name_heuristics import (
    NameHeuristicEffect,
    StructuralFact,
    register_name_heuristic,
)

__all__ = ["RELEASE_NUMBER_MACRO", "release_number_macros"]

#: Words that say a macro gives a version, and which part of it. ``None``: the
#: whole number, or a word that only follows one of these.
_PARTS: dict[str, int | None] = {
    **dict.fromkeys(("MAJOR", "MAJ", "MAIN"), 0),
    **dict.fromkeys(("MINOR", "SUB", "SUBVER"), 1),
    **dict.fromkeys(
        "PATCH PATCHLEVEL MICRO MIC MAINTENANCE TEENY TWEAK REVISION RELEASE BUILD "
        "SUBSUB SUBSUBVER".split(),
        2,
    ),
    "REV": 3,
    **dict.fromkeys(("VERSION", "VER", "VERNUM", "DATE")),
}
_SAYS_VERSION = frozenset({"VERSION", "VER", "VERNUM", "DATE"})
#: Words that nominate nothing by themselves.
_AROUND = frozenset(
    "DOTTED MIN NUM NUMBER NUMERIC INT INTEGER HEX STR STRING SUFFIX FULL COMPLETE EXT ID "
    "LIB LIBRARY PACKAGE BASE NAME S".split()
)
#: The version of something a client and the library agree on.
_CONTRACT = re.compile(
    r"(?i)(?:^|_)(?:ABI|API|PROTO|PROTOCOL|STRUCT|FORMAT|FILE|SCHEMA|INTERFACE|IFACE"
    r"|WIRE|PLUGIN|MODULE|MIN(?=_VER)|MINIMUM|MAX|SO|SONAME|CONFIG|CACHE|DATA|DB|HEADER|MESSAGE"
    r"|OPTIONS|SETTINGS|STATE)(?:_|VER|$)"
)
_DOTTED = re.compile(r"(?<!\d)\d+(?:[._]\d+){2,}")

_Release = tuple[int, ...]


def _words(name: str) -> tuple[str, list[str]] | None:
    """The stem *name* gives a version of and the words that say so."""
    if _CONTRACT.search(name):
        return None
    words = name.upper().split("_")
    first = len(words)
    while first and (words[first - 1] in _PARTS or words[first - 1] in _AROUND):
        first -= 1
    # LIB_VERSION is about LIB: the words around a version are no stem.
    first += first == 0 and words[0] not in _PARTS
    said = words[first:]
    if not any(word in _PARTS for word in said):
        return None
    return "_".join(words[:first]), said


def _part(words: list[str]) -> int | None:
    """Which part of the version *words* name; None for the whole number."""
    named = [part for w in words if (part := _PARTS.get(w)) is not None]
    if not named and "MIN" in words:
        return 1
    return named[0] if len(named) == 1 else None


def _numbers(name: str, table: MacroTable) -> int | str | None:
    d = table.context(name)
    if d is None or d.params is not None:
        return None
    constant = evaluate(table.expansion(name), cxx=False)
    value = None if constant is None else constant.value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return value if isinstance(value, (int, str)) else None


def _stem(name: str) -> str | None:
    """What *name* gives the version of. ``LIB_MAJOR`` can be about something
    else than ``LIB_VERSION_MAJOR`` is, so it has a stem of its own."""
    nominated = _words(name)
    if nominated is None:
        return None
    stem, words = nominated
    return stem if _SAYS_VERSION.intersection(words) else f"{stem} parts"


def _plain(name: str) -> str:
    return "".join(filter(str.isalnum, name)).upper()


def _library_stem(library: str) -> str:
    """``FOO`` for ``libfoo-1.2.so.3``."""
    base = re.split(r"[/\\]", library)[-1].removeprefix("lib")
    return _plain(re.split(r"\.(?:so|dll|dylib|\d)|-\d", base)[0])


def _releases(table: MacroTable, library: str = "") -> dict[str, _Release]:
    """Stem -> the release its macros state: three numbers of one release, or a
    string that starts with them, or two numbers of *library* itself."""
    own = _library_stem(library)
    parts: dict[str, dict[int, int]] = {}
    found: dict[str, _Release] = {}
    for name in sorted(table.every_name()):
        stem, read = _stem(name), _numbers(name, table)
        if stem is None or read is None:
            continue
        words = (_words(name) or ("", []))[1]
        if isinstance(read, str):
            if whole := _DOTTED.search(read):
                found[stem] = tuple(map(int, re.split(r"[._]", whole[0])))
        elif (part := _part(words)) is not None:
            parts.setdefault(stem, {}).setdefault(part, read)
    for stem, numbers in parts.items():
        # LIB_MAJOR_VERSION, LIB_MINOR_VERSION and LIB_PATCHLEVEL.
        last = parts.get(f"{stem} parts", {})
        completed = 2 not in numbers and 2 in last
        if completed:
            numbers[2] = last[2]
        if numbers.keys() >= {0, 1, 2}:
            found[stem] = tuple(numbers[part] for part in sorted(numbers))
            if completed:
                found[f"{stem} parts"] = found[stem]
        elif numbers.keys() == {0, 1} and own:
            named = _plain(stem.removesuffix(" parts"))
            if named in (own, f"LIB{own}"):
                found.setdefault(stem, (numbers[0], numbers[1], 0))
    return found


def _states_a_later_release(
    fact_input: tuple[str, dict[str, _Release], dict[str, _Release]],
) -> bool:
    name, before, after = fact_input
    stem = _stem(name)
    if stem is None:
        return False
    old, new = before.get(stem), after.get(stem)
    return old is not None and new is not None and len(old) == len(new) and old < new


#: The name lowers a changed constant to ``public_macro_version_changed`` only
#: when the macros beside it state a release, and a later one than before.
RELEASE_NUMBER_MACRO = register_name_heuristic(
    "release_number_macro",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=("PUBLIC_MACRO_VALUE_CHANGED", "PUBLIC_MACRO_EXPANSION_CHANGED"),
    description=(
        "macro named for a version (LIB_VERSION, LIB_MAJOR, LIB_DATE): the "
        "library's own release number"
    ),
    matcher=lambda name: _stem(name) is not None,
    helpers=(_words, _part, _stem, _numbers, _releases, _library_stem, _plain),
    patterns=(_CONTRACT, _DOTTED),
    confirmed_by=StructuralFact(
        "compare.release_number_macros.states_a_later_release",
        _states_a_later_release,
    ),
)


def release_number_macros(
    before: MacroTable, after: MacroTable, library: str = ""
) -> frozenset[str]:
    """The macros on both sides that state the release number of *library*."""
    names = before.every_name() & after.every_name()
    nominated = [n for n in names if RELEASE_NUMBER_MACRO.matches(n)]
    if not nominated:
        return frozenset()
    old, new = _releases(before, library), _releases(after, library)
    return frozenset(
        n for n in nominated if RELEASE_NUMBER_MACRO.confirmed(n, (n, old, new))
    )
