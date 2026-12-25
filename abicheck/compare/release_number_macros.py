# SPDX-License-Identifier: Apache-2.0
"""Which macros state the number of the release a header belongs to.

Every release changes them, and a client that reads one asks for exactly that.
A name such as ``LIB_VERSION`` only nominates a macro: a configuration format or
a protocol has a version of the same name, and there a client passes the number
on. So a macro is a release number when the macros of its stem show a release
in both headers, and the new header shows a later one.

Three numbers or a dotted string show a release. Two numbers (``FOO_VERSION_MAJOR``
and ``_MINOR``) are how a protocol states its version as well, so they do only when
the stem is the name of the library itself.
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

_RELEASE = re.compile(
    r"(?i)(?P<stem>\w*?_)??(?:VER(?:SION)?"
    r"(?:_?(?:MAJOR|MINOR|PATCH|MICRO|TEENY|TWEAK|REVISION|RELEASE|BUILD"
    r"|NUM|NUMBER|INT|HEX|STR|STRING|SUFFIX|FULL))*"
    r"|(?:MAJOR|MINOR|PATCH|MICRO|BUILD|REVISION)_VER(?:SION)?)"
)
#: The version of something a client and the library agree on.
_CONTRACT = re.compile(
    r"(?i)(?:^|_)(?:ABI|API|PROTO|PROTOCOL|STRUCT|FORMAT|FILE|SCHEMA|INTERFACE|IFACE"
    r"|WIRE|PLUGIN|MODULE|MIN|MINIMUM|MAX|SO|SONAME)(?:_|VER)"
)
_PART = re.compile(
    r"(?i)_(?:(MAJOR)|(MINOR)|(PATCH|MICRO|TEENY|TWEAK|REVISION|RELEASE|BUILD))"
    r"(?:_VER(?:SION)?)?$"
)
_DOTTED = re.compile(r"(\d+)\.(\d+)\.(\d+)(?!\d)")

_Release = tuple[int, int, int]


def _stem(name: str) -> str | None:
    """What *name* gives the version of, or None when it is no version name."""
    match = _RELEASE.fullmatch(name)
    if match is None or _CONTRACT.search(name):
        return None
    return (match["stem"] or "").upper()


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
        stem = _stem(name)
        d = table.context(name)
        if stem is None or d is None or d.params is not None:
            continue
        constant = evaluate(table.expansion(name), cxx=False)
        value = None if constant is None else constant.value
        if isinstance(value, str) and (dotted := _DOTTED.match(value)):
            major, minor, last = map(int, dotted.groups())
            found[stem] = (major, minor, last)
        elif isinstance(value, int) and (part := _PART.search(name)):
            parts.setdefault(stem, {})[(part.lastindex or 0) - 1] = value
    for stem, numbers in parts.items():
        if len(numbers) == 3:
            found[stem] = (numbers[0], numbers[1], numbers[2])
        elif numbers.keys() == {0, 1} and own and _plain(stem) in (own, f"LIB{own}"):
            found.setdefault(stem, (numbers[0], numbers[1], 0))
    return found


def _states_a_later_release(
    fact_input: tuple[str, dict[str, _Release], dict[str, _Release]],
) -> bool:
    name, before, after = fact_input
    stem = _stem(name)
    if stem is None or stem not in before or stem not in after:
        return False
    return before[stem] < after[stem]


#: The name lowers a changed constant to ``public_macro_version_changed`` only
#: when the macros beside it state a release, and a later one than before.
RELEASE_NUMBER_MACRO = register_name_heuristic(
    "release_number_macro",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=("PUBLIC_MACRO_VALUE_CHANGED", "PUBLIC_MACRO_EXPANSION_CHANGED"),
    description=(
        "macro named for a version (LIB_VERSION, LIB_VERSION_MAJOR): the "
        "library's own release number"
    ),
    matcher=lambda name: _stem(name) is not None,
    helpers=(_stem, _releases, _library_stem, _plain),
    patterns=(_RELEASE, _CONTRACT, _PART, _DOTTED),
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
