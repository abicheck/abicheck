"""Object-like macros: the constants a client copies when it is compiled.

A macro stands in no scope and declares nothing, so its type and the standard
are its only factors. The type is the one its replacement text has.
"""

from __future__ import annotations

from abiforge.model.api_variants.core import Instance, Pair, includes
from abiforge.model.api_variants.types import TYPES

#: Two literals of each type that has any ([lex.literal]).
_LITERALS = {
    "int": ("7", "9"),
    "uint": ("7U", "9U"),
    "long": ("7L", "9L"),
    "ulong": ("7UL", "9UL"),
    "llong": ("7LL", "9LL"),
    "ullong": ("7ULL", "0x9ULL"),
    "float": ("7.5f", "9.5f"),
    "double": ("7.5", "9.5"),
    "ldouble": ("7.5L", "9.5L"),
    "char": ("'a'", "'b'"),
    "wchar": ("L'a'", "L'b'"),
    "char8": ("u8'a'", "u8'b'"),
    "char16": ("u'a'", "u'b'"),
    "char32": ("U'a'", "U'b'"),
    "bool": ("true", "false"),
    "enum": ("V_RED", "V_BLUE"),
    "enum_fixed": ("V_FIRST", "V_LAST"),
    "enum_class": ("VMode::first", "VMode::last"),
}
#: Types with no literal of their own that a header casts one to.
_CAST = ("schar", "uchar", "short", "ushort", "int128", "uint128", "ptr_void", "handle")


def literals(name: str) -> tuple[str, str] | None:
    """The macro's replacement text in both releases."""
    if name in _CAST:
        unit = TYPES[name].unit
        return f"(({unit})7)", f"(({unit})9)"
    return _LITERALS.get(name)


def macro_pair(inst: Instance) -> Pair:
    t = inst.operand
    found = literals(t.name)
    assert found is not None
    support = includes(t.header, inst.std)
    use = f"int v_use({t.declare('a')})"
    known = "7.5" if t.category == "floating" else found[0]
    # The library knows the first value, so the client's result says which it had.
    body = f"{use} {{ return a == {known} ? 1 : 2; }}"
    return Pair(
        (
            f"{support}\n#define V_LIMIT {found[0]}\n{use};",
            f"{support}\n#define V_LIMIT {found[1]}\n{use};",
        ),
        (body, body),
        "r += v_use(V_LIMIT);",
        "",
    )


MACRO_EDITS = ("macro_value_changed",)
