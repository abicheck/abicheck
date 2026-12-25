# SPDX-License-Identifier: Apache-2.0
"""What the difference between two definitions of one public macro means.

Both evidence tiers that see macros use it: the header inventory
(:mod:`.public_macro_constants`) and the source replay
(``buildsource.source_diff``), so one edit reads the same at either.
"""

from __future__ import annotations

import re

from ..model.cc_attributes import CC_ATTRIBUTE_BASES
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.macro_definitions import (
    Definition,
    MacroTable,
    evaluate,
    only_decorates,
)

__all__ = [
    "expansion_changed",
    "macro_became_declaration",
    "macro_definition_change",
    "macro_removed",
    "value_changed",
]


#: The library's own release number. Every release changes it, and a client that
#: reads it asks for exactly that. A version of a format, protocol or interface
#: is a contract instead.
_RELEASE = re.compile(
    r"(?i)(?:\w*_)?VER(?:SION)?(?:_?(?:MAJOR|MINOR|PATCH|MICRO|TEENY|TWEAK|BUILD"
    r"|REVISION|RELEASE|NUM|NUMBER|INT|HEX|STR|STRING|SUFFIX|FULL))*"
    r"|(?:\w*_)?(?:MAJOR|MINOR|PATCH|MICRO|BUILD|REVISION)_VER(?:SION)?"
)
_CONTRACT = re.compile(
    r"(?i)(?:^|_)(?:ABI|API|PROTO|PROTOCOL|STRUCT|FORMAT|FILE|SCHEMA|INTERFACE|IFACE"
    r"|WIRE|PLUGIN|MODULE|MIN|MINIMUM|MAX|SO|SONAME)(?:_|VER)"
)


def _is_release_number(name: str) -> bool:
    return bool(_RELEASE.fullmatch(name)) and not _CONTRACT.search(name)


def value_changed(name: str, before: str, after: str, what: str) -> Change:
    kind = (
        ChangeKind.PUBLIC_MACRO_VERSION_CHANGED
        if _is_release_number(name)
        else ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
    )
    return Change(
        kind=kind, symbol=name, description=what, old_value=before, new_value=after
    )


def macro_removed(name: str, before: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_REMOVED,
        symbol=name,
        description=(
            f"Public macro {name!r} was removed from the headers. Source that "
            "uses it no longer compiles; there is no binary footprint."
        ),
        old_value=before,
        new_value="",
    )


def expansion_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


def macro_definition_change(
    name: str, before: MacroTable, after: MacroTable, cxx: bool
) -> Change | None:
    """The finding for a macro both headers define, or None for the same one."""
    a, b = before.get(name), after.get(name)
    assert a is not None and b is not None
    old_text, new_text = before.expansion(name), after.expansion(name)
    shown = a.spelling(), b.spelling()
    if not _same_calls(a, b):
        what = (
            f"Public macro {name!r} is used another way: {_form(a)} became {_form(b)}. "
            "A use written for the old form does not compile."
        )
        return value_changed(name, *shown, what)
    if old_text == new_text and (a.params is None) == (b.params is None):
        return None
    if only_decorates(old_text) and only_decorates(new_text):
        was, now = _conventions(old_text), _conventions(new_text)
        if was == now:
            return None
        what = (
            f"Public macro {name!r} gives another calling convention: "
            f"{was or 'the default'} became {now or 'the default'}. A callback declared "
            "with it no longer fits after a rebuild."
        )
        return value_changed(name, *shown, what)
    if a.params is None and b.params is None:
        x, y = evaluate(old_text, cxx=cxx), evaluate(new_text, cxx=cxx)
        if x is not None and y is not None:
            if x == y:
                return None
            if x.value != y.value:
                shown = x.spelling(), y.spelling()
                what = f"Public macro {name!r} changed value from {shown[0]} to {shown[1]}."
                return value_changed(name, *shown, what)
            what = (
                f"Public macro {name!r} keeps its value and changes its type from "
                f"{x.type} to {y.type}. A comparison, an overload or a format string "
                "that uses it can give another result."
            )
            return expansion_changed(name, *shown, what)
    what = (
        f"Public macro {name!r} expands to other text. Rebuilt code gets the new "
        "expansion; built code keeps the old one."
    )
    return expansion_changed(name, *shown, what)


def _conventions(tokens: tuple[str, ...]) -> str:
    """The calling conventions a decoration names, without the usual defaults.
    The declarations of the library show theirs; a client's own do not."""
    names = {t.strip("_") for t in tokens} & CC_ATTRIBUTE_BASES
    return " ".join(sorted(names - {"cdecl", "sysv_abi"}))


def _form(d: Definition) -> str:
    if d.params is None:
        return "an object-like macro"
    n = d.fixed
    more = " or more" if d.variadic else ""
    return f"a macro of {n}{more} argument{'' if n == 1 and not more else 's'}"


def _same_calls(a: Definition, b: Definition) -> bool:
    """Whether every use *a* allows is written the same way for *b*."""
    if a.params is None or b.params is None:
        return a.params is b.params or a.names_one or b.names_one
    if b.variadic:
        return b.fixed <= a.fixed
    return not a.variadic and a.fixed == b.fixed


def macro_became_declaration(name: str, before: str) -> Change:
    """The macro is gone and the new headers declare its name."""
    what = (
        f"Public macro {name!r} is a declaration now. Rebuilt code uses the "
        "declaration; built code keeps the expansion, and '#ifdef' no longer sees "
        "the name."
    )
    return expansion_changed(name, before, "", what)
