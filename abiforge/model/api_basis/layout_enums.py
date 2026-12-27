"""Enums of the ``cxx_layout`` family, and their edits."""

from __future__ import annotations

from collections.abc import Sequence

from abiforge.model.api_basis.core import ApiEdit, Fixture
from abiforge.model.api_basis.layout_edits import edit

FIXTURES: dict[str, Fixture] = {}
EDITS: tuple[ApiEdit, ...] = ()


def _enum(
    head: str, name: str, members: Sequence[str], handled: Sequence[str], spell: str
) -> tuple[str, str]:
    """An enum the library dispatches on, ``handled`` in the order of the
    numbers it returns, and reports through a record the client owns."""
    low = name.lower()
    cases = " ".join(
        f"case {spell}{e.split('=')[0].strip()}: return {k + 1};"
        for k, e in enumerate(handled)
        if e
    )
    last = [e for e in handled if e][-1]
    header = (
        f"{head} {{ {', '.join(members)} }};\n"
        f"int {low}_code({name} e);\n"
        f"struct {name}Msg {{ {name} mode; char tail; }};\n"
        f"void {low}_last({name}Msg *m);"
    )
    source = (
        f"int {low}_code({name} e) {{ switch (e) {{ {cases} default: return -7; }} }}\n"
        f"void {low}_last({name}Msg *m) {{ m->mode = {spell}{last}; m->tail = 5; }}"
    )
    return header, source


#: construct -> (enum name, enumerator prefix, how the client spells one)
_ENUMS = {
    "enum": ("LyTone", "LYT_", ""),
    "enum_fixed_underlying": ("LyLevel", "LYL_", ""),
    "enum_class": ("LyMode", "", "LyMode::"),
}


def _head(construct: str, base: str = "") -> str:
    name = _ENUMS[construct][0]
    if construct == "enum":
        return f"enum {name}"
    if construct == "enum_fixed_underlying":
        return f"enum {name} : {base or 'int'}"
    return f"enum class {name}" + (f" : {base}" if base else "")


def _enum_fixture(construct: str) -> Fixture:
    name, prefix, spell = _ENUMS[construct]
    members = [f"{prefix}{e}" for e in ("OFF", "SLOW", "FAST")]
    header, source = _enum(_head(construct), name, members, members, spell)
    low = name.lower()
    passes = " + ".join(
        f"{10**k} * {low}_code({spell}{e})" for k, e in enumerate(members)
    )
    client = (
        f"r += {passes}; {name}Msg m; memset((void *)&m, 0, sizeof m); {low}_last(&m); "
        f"r += 1000 * {low}_code(m.mode) + m.tail;"
    )
    return Fixture(construct, header, client, source, "#include <string.h>")


FIXTURES |= {
    "tone": _enum_fixture("enum"),
    "level": _enum_fixture("enum_fixed_underlying"),
    "mode": _enum_fixture("enum_class"),
}
_ENUM_FIXTURE = {"enum": "tone", "enum_fixed_underlying": "level", "enum_class": "mode"}
_ENUM_WORD = {
    "enum": "plain_enum",
    "enum_fixed_underlying": "fixed_enum",
    "enum_class": "scoped_enum",
}
_VALUE = "ENUM_MEMBER_VALUE_CHANGED|ENUM_LAST_MEMBER_VALUE_CHANGED"
_NUMBER = "The client passes the number it compiled in"

#: class -> (outcome, why, enumerators, handled, kinds, any_of); ``{}`` is the
#: enumerator prefix.
_ENUM_EDITS: dict[str, tuple[str, str, str, str, str, str]] = {
    "enumerator_appended": (
        "keeps/accepts",
        "No old enumerator changes its number",
        "{}OFF {}SLOW {}FAST {}MAX",
        "{}OFF {}SLOW {}FAST",
        "ENUM_MEMBER_ADDED",
        "",
    ),
    "enumerator_inserted": (
        "breaks/accepts",
        f"{_NUMBER}, and the enumerators behind the new one move up by one",
        "{}OFF {}IDLE {}SLOW {}FAST",
        "{}OFF {}SLOW {}FAST",
        "",
        _VALUE,
    ),
    "enumerator_removed": (
        "breaks/rejects",
        f"{_NUMBER}, which the library no longer handles",
        "{}OFF {}SLOW",
        "{}OFF {}SLOW",
        "ENUM_MEMBER_REMOVED",
        "",
    ),
    "enumerator_value_changed": (
        "breaks/accepts",
        f"{_NUMBER}; the library now gives the name another one",
        "{}OFF {}SLOW=10 {}FAST",
        "{}OFF {}SLOW {}FAST",
        "",
        _VALUE,
    ),
    "enumerator_values_swapped": (
        "breaks/accepts",
        f"{_NUMBER}, which now means the other enumerator",
        "{}OFF {}SLOW=2 {}FAST=1",
        "{}OFF {}SLOW {}FAST",
        "",
        f"{_VALUE}|SERIALIZATION_TAG_CHANGED",
    ),
    "enumerator_renamed": (
        "keeps/rejects",
        "The number stays; the source uses the old name",
        "{}OFF {}SLOW {}QUICK",
        "{}OFF {}SLOW {}QUICK",
        "ENUM_MEMBER_RENAMED",
        "",
    ),
    "enumerator_alias_added": (
        "keeps/accepts",
        "Another name for a number that is already there",
        "{}OFF {}SLOW {}FAST {}TURBO={}FAST",
        "{}OFF {}SLOW {}FAST",
        "ENUM_MEMBER_ADDED",
        "",
    ),
}


def _enum_edit(construct: str, cls: str) -> ApiEdit:
    outcome, why, members, handled, kinds, any_of = _ENUM_EDITS[cls]
    name, prefix, spell = _ENUMS[construct]
    return edit(
        f"dispatched_{_ENUM_WORD[construct]}_{cls}",
        f"{construct}/{cls}",
        _ENUM_FIXTURE[construct],
        outcome,
        why,
        _enum(
            _head(construct),
            name,
            members.replace("{}", prefix).split(),
            handled.replace("{}", prefix).split(),
            spell,
        ),
        kinds,
        any_of,
    )


def _enum_text(
    construct: str, head: str, members: str = "{}OFF {}SLOW {}FAST", spell: str = ""
) -> tuple[str, str]:
    name, prefix, own = _ENUMS[construct]
    names = members.replace("{}", prefix).split()
    return _enum(head, name, names, names[:3], spell or own)


def _opaque(construct: str) -> tuple[str, str]:
    """The definition moves into the library; the header keeps the type."""
    header, source = _enum_text(construct, _head(construct))
    definition, rest = header.split("\n", 1)
    return f"{_head(construct)};\n{rest}", f"{definition}\n{source}"


EDITS += tuple(
    _enum_edit(construct, cls) for construct in _ENUMS for cls in _ENUM_EDITS
)
EDITS += (
    edit(
        "dispatched_plain_enum_outgrew_int",
        "enum/range_exceeds_underlying",
        "tone",
        "breaks/accepts",
        "[dcl.enum]/7: a value over 32 bits makes the implied type 64 bits wide",
        _enum_text("enum", "enum LyTone", "{}OFF {}SLOW {}FAST {}ALL=0x100000000"),
        any_of="ENUM_UNDERLYING_SIZE_CHANGED",
    ),
    edit(
        "dispatched_plain_enum_packed",
        "enum/underlying_type_change",
        "tone",
        "breaks/accepts",
        "packed makes the implied type the smallest that fits, one byte here",
        _enum_text("enum", "enum __attribute__((packed)) LyTone"),
        any_of="ENUM_UNDERLYING_SIZE_CHANGED",
        needs=("int_enum",),
    ),
    edit(
        "dispatched_fixed_enum_narrowed",
        "enum_fixed_underlying/underlying_type_change",
        "level",
        "breaks/accepts",
        "The object is one byte, so what follows it in a record moves",
        _enum_text("enum_fixed_underlying", _head("enum_fixed_underlying", "char")),
        any_of="ENUM_UNDERLYING_SIZE_CHANGED",
    ),
    edit(
        "dispatched_scoped_enum_narrowed",
        "enum_class/underlying_type_change",
        "mode",
        "breaks/accepts",
        "The object is one byte, so what follows it in a record moves",
        _enum_text("enum_class", _head("enum_class", "char")),
        any_of="ENUM_UNDERLYING_SIZE_CHANGED",
    ),
    edit(
        "dispatched_plain_enum_became_scoped",
        "enum/scoped_change",
        "tone",
        "keeps/rejects",
        "[dcl.enum]/11: a scoped enumerator is not visible outside its enum",
        _enum_text("enum", "enum class LyTone", spell="LyTone::"),
        "ENUM_BECAME_SCOPED",
        needs=("int_enum",),
    ),
    edit(
        "dispatched_fixed_enum_became_scoped",
        "enum_fixed_underlying/scoped_change",
        "level",
        "keeps/rejects",
        "[dcl.enum]/11: a scoped enumerator is not visible outside its enum",
        _enum_text(
            "enum_fixed_underlying", "enum class LyLevel : int", spell="LyLevel::"
        ),
        "ENUM_BECAME_SCOPED",
    ),
    edit(
        "dispatched_scoped_enum_became_plain",
        "enum_class/scoped_change",
        "mode",
        "keeps/accepts",
        "LyMode::FAST names an unscoped enumerator too ([expr.prim.id.qual]); a "
        "client that has its own FAST at that scope no longer compiles",
        _enum_text("enum_class", "enum LyMode : int"),
        "ENUM_LOST_SCOPED",
        verdict_max="API_BREAK",
    ),
    edit(
        "dispatched_fixed_enum_became_opaque",
        "enum_fixed_underlying/became_opaque",
        "level",
        "keeps/rejects",
        "The library handles the same numbers; the header no longer names them",
        _opaque("enum_fixed_underlying"),
        "TYPE_BECAME_OPAQUE",
    ),
    edit(
        "dispatched_scoped_enum_became_opaque",
        "enum_class/became_opaque",
        "mode",
        "keeps/rejects",
        "The library handles the same numbers; the header no longer names them",
        _opaque("enum_class"),
        "TYPE_BECAME_OPAQUE",
    ),
)

#: Constants the client sizes its own buffer by: the enum is in no signature.
_LIMITS = {
    "enum": "enum LyLimit { LY_LIMIT = 8 };",
    "enum_fixed_underlying": "enum LyQuota : int { LY_QUOTA = 8 };",
    "enum_class": "enum class LyBound : int { TOP = 8 };",
}
_LIMIT_USE = {
    "enum": "LY_LIMIT",
    "enum_fixed_underlying": "LY_QUOTA",
    "enum_class": "(int)LyBound::TOP",
}
for _con, _text in _LIMITS.items():
    _key = {"enum": "limit", "enum_fixed_underlying": "quota", "enum_class": "bound"}[
        _con
    ]
    _fill = f"int ly_{_key}_fill(char *to, int size);"
    FIXTURES[_key] = Fixture(
        _con,
        f"{_text}\n{_fill}",
        f"char b[{_LIMIT_USE[_con]}]; r += ly_{_key}_fill(b, sizeof b) + b[0];",
        f"int ly_{_key}_fill(char *to, int size) "
        "{ for (int i = 0; i < size; ++i) to[i] = 3; return size; }",
    )
    EDITS += (
        edit(
            f"used_{_ENUM_WORD[_con]}_removed",
            f"{_con}/enum_removed",
            _key,
            "keeps/rejects",
            "No function takes the enum, so its number is only in the client",
            (_fill, None),
            "TYPE_REMOVED",
        ),
    )
