# SPDX-License-Identifier: Apache-2.0
"""The type a declaration slot names, spelled one way per type.

A header writes one type in many ways: ``L``, ``n::L``, an alias of it,
``vector<T>`` or ``vector<T, allocator<T>>``. A producer that knows what each
name means builds the type from the constructors here and records
:func:`render`'s text beside the written spelling. Two slots recorded by one
producer with equal texts have the same type; with different texts, they have
different ones. A producer that cannot name every part raises
:class:`Unresolved` and records nothing.

The text reads left to right from the innermost type: ``int const*`` is a
pointer to ``const int``, ``int[4]*`` a pointer to an array, and
``{(int)->void}*`` a pointer to a function.
"""

from __future__ import annotations

import re
from typing import Any

from .execution_cache import memoized
from .int_spelling import canonical_int_spelling

__all__ = [
    "ALIGNMENT_SLOT",
    "C_DEFINITION_SLOT",
    "LIBRARY_BODIES_SLOT",
    "MEMBER_CONSTANT_SLOT",
    "MEMBER_RESULT_SLOT",
    "MEMBER_VALUE_SLOT",
    "MEMBER_VIRTUAL_SLOT",
    "NAMESPACE_LINK_SLOT",
    "OTHER_DEFINITION_SLOT",
    "PRIVATE_TYPE_SLOT",
    "SOURCE_TYPE_SLOT",
    "TOOLCHAIN_ALIAS_SLOT",
    "USING_SLOT",
    "INLINE_NAMESPACE_SLOT",
    "FIELD_SLOT",
    "RETURN_SLOT",
    "TAG_SLOT",
    "is_tag_text",
    "TYPEDEF_SLOT",
    "UNNAMED_RECORD",
    "VARIABLE_SLOT",
    "RType",
    "Unresolved",
    "array",
    "arithmetic",
    "function",
    "leaf",
    "member_pointer",
    "parameter",
    "parameter_slot",
    "pointer",
    "qualify",
    "render",
    "slot_key",
    "spells_unnamed_record",
    "typedef_of_slot",
]

#: ``(kind, cv, ...)``: ``leaf`` name; ``*``/``&``/``&&`` inner; ``::*`` owner,
#: inner; ``[]`` bound, element; ``()`` return, parameters, variadic, suffix.
RType = tuple[Any, ...]

RETURN_SLOT = "return"
VARIABLE_SLOT = "variable"
FIELD_SLOT = "field"
TYPEDEF_SLOT = "typedef"
#: The alignment in bits an attribute gives an alias. Such an alias has no
#: ``TYPEDEF_SLOT`` entry: it is more than another name for its target.
ALIGNMENT_SLOT = "alignment"
#: What the debug info of a library without headers says about declarations no
#: other table holds (``extract/dwarf_member_slots``). ``owner, symbol`` -> the
#: result of a function, or the type of a constant, that a class declares and
#: the library may not export; and the value of such a constant.
MEMBER_RESULT_SLOT = "member-result"
MEMBER_CONSTANT_SLOT = "member-constant"
MEMBER_VALUE_SLOT = "member-value"
#: A virtual one of the functions above, of a class that a header declares.
MEMBER_VIRTUAL_SLOT = "member-virtual"
#: A type a source file defines, nested in a class that a header declares.
SOURCE_TYPE_SLOT = "source-type"
#: An export -> the name debug info gives the function whose code it has. The
#: recorded signature is that function's; the export's own type is not stated.
OTHER_DEFINITION_SLOT = "other-definition"
#: Such an export when that function is C, where every record is trivial.
C_DEFINITION_SLOT = "c-definition"
#: A nested type only members and friends of its class can name -> ``private``,
#: or ``unknown`` when the compiler does not write the access of such a type.
PRIVATE_TYPE_SLOT = "private-type"
#: A class each of whose member functions the library defines and exports.
LIBRARY_BODIES_SLOT = "library-bodies"
#: A name a header's using-declaration gives a C function -> its own name.
USING_SLOT = "using"
#: ``scope, namespace``: names looked up in *scope* are found in *namespace*
#: too, by a header's namespace alias or using-directive.
NAMESPACE_LINK_SLOT = "namespace-link"
#: A namespace that is inline, so that its members are found without its name.
INLINE_NAMESPACE_SLOT = "inline-namespace"
#: An alias that only headers of the compiler or the C library declare.
TOOLCHAIN_ALIAS_SLOT = "toolchain-alias"
#: How source names the record or enum an alias declares, or names by its own
#: name: ``struct T``, or ``struct`` alone when that type has no tag. In C and C++
#: alike ``struct T`` is then an error, though every slot reads ``T``.
TAG_SLOT = "tag"

_CV = ("const", "volatile")
_WORDS = frozenset(
    "void bool _Bool char wchar_t char8_t char16_t char32_t short int long "
    "signed unsigned float double __int128 _Float16 __float128 _Complex "
    "nullptr_t".split()
)


class Unresolved(Exception):
    """A part of the type is not known."""


def is_tag_text(text: str | None) -> bool:
    """Whether *text* is a ``TAG_SLOT``'s value for a type that has a tag."""
    word, _, tag = (text or "").partition(" ")
    return word in ("struct", "class", "union", "enum") and bool(tag)


def slot_key(slot: str, *owner: str) -> str:
    """The table key of one slot of the declaration *owner* names."""
    return "\t".join((slot, *owner))


def typedef_of_slot(key: str) -> str | None:
    """The alias whose own type *key* records, or ``None`` for another slot."""
    slot, separator, alias = key.partition("\t")
    return alias if separator and slot == TYPEDEF_SLOT else None


@memoized(maxsize=1024)
def parameter_slot(index: int) -> str:
    return f"param{index}"


def leaf(name: str) -> RType:
    if not name or "?" in name:
        raise Unresolved
    return ("leaf", frozenset(), name)


def arithmetic(spelling: str) -> RType | None:
    """The builtin type *spelling* names in any specifier order, or ``None``."""
    words = spelling.split()
    if not words or not _WORDS.issuperset(words):
        return None
    if "_Bool" in words:
        words = ["bool" if word == "_Bool" else word for word in words]
    known = {"signed", "unsigned", "short", "int", "long", "char"}
    text = " ".join(words)
    if known.issuperset(words):
        text = canonical_int_spelling(text)
    else:
        text = " ".join(sorted(words, reverse=True))
    return ("leaf", frozenset(), text)


def qualify(rtype: RType, *qualifiers: str) -> RType:
    """*rtype* with *qualifiers* added (an array's go to its element)."""
    cv = frozenset(qualifiers)
    if not cv or rtype[0] in ("&", "&&", "()"):
        return rtype
    if rtype[0] == "[]":
        return ("[]", rtype[1], rtype[2], qualify(rtype[3], *qualifiers))
    return (rtype[0], rtype[1] | cv, *rtype[2:])


def pointer(inner: RType, declarator: str = "*") -> RType:
    if declarator != "*" and inner[0] in ("&", "&&"):
        # Reference collapsing ([dcl.ref]/6).
        return ("&" if "&" in (declarator, inner[0]) else "&&", frozenset(), inner[2])
    return (declarator, frozenset(), inner)


def member_pointer(owner: str, inner: RType) -> RType:
    return ("::*", frozenset(), owner, inner)


def array(element: RType, bound: str) -> RType:
    return ("[]", frozenset(), bound, element)


def function(
    returned: RType, parameters: list[RType], variadic: bool, suffix: str = ""
) -> RType:
    return (
        "()",
        frozenset(),
        returned,
        tuple(parameter(p) for p in parameters),
        variadic,
        suffix,
    )


def parameter(rtype: RType) -> RType:
    """The adjusted type of a parameter ([dcl.fct]/5, C17 6.7.6.3)."""
    if rtype[0] == "[]":
        return ("*", frozenset(), rtype[3])
    if rtype[0] == "()":
        return ("*", frozenset(), rtype)
    return (rtype[0], frozenset(), *rtype[2:])


def render(rtype: RType) -> str:
    kind = rtype[0]
    cv = "".join(f" {q}" for q in _CV if q in rtype[1])
    if kind == "leaf":
        return f"{rtype[2]}{cv}"
    if kind == "[]":
        # Bounds read outermost first, as C writes them.
        bounds, element = "", rtype
        while element[0] == "[]":
            bounds += f"[{element[2]}]"
            element = element[3]
        return render(element) + bounds
    if kind == "::*":
        return f"{render(rtype[3])} {rtype[2]}::*{cv}"
    if kind == "()":
        names = [render(p) for p in rtype[3]] + (["..."] if rtype[4] else [])
        return f"{{({', '.join(names)}){rtype[5]}->{render(rtype[2])}}}"
    return f"{render(rtype[2])}{kind}{cv}"


#: The head of a record that is written out by its members.
UNNAMED_RECORD = re.compile(r"\b(?:struct|class|union)(?:\[[^\]]*\])?\{")


def spells_unnamed_record(text: str) -> bool:
    """Whether *text* spells a record by its members, for want of a name."""
    return UNNAMED_RECORD.search(text) is not None
