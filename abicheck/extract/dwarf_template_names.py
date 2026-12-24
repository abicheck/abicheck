# SPDX-License-Identifier: Apache-2.0
"""The full name of a template specialization whose ``DW_AT_name`` is short.

Clang's ``-gsimple-template-names`` writes ``box`` for ``box<int>`` and leaves
the arguments to the ``DW_TAG_template_*`` children, but only where they can be
rebuilt from there; any other name stays whole. The spelling is the one clang
writes without the option, so a library compares equal under either.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .dwarf_refs import resolve_die_ref, stub_definition

__all__ = ["declared_name", "decoded", "expanded_name"]

_RECORDS = ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type")
_SPECIALIZED = (*_RECORDS, "DW_TAG_subprogram", "DW_TAG_variable")
_TYPE_ARGUMENT = "DW_TAG_template_type_param"
_VALUE_ARGUMENT = "DW_TAG_template_value_param"
_TEMPLATE_ARGUMENT = "DW_TAG_GNU_template_template_param"
_PACK = "DW_TAG_GNU_template_parameter_pack"
_ARGUMENTS = frozenset({_TYPE_ARGUMENT, _VALUE_ARGUMENT, _TEMPLATE_ARGUMENT, _PACK})
_OPERATOR = re.compile(r"operator(->|>|>>|<=>|->\*)")
_CV = {
    "DW_TAG_const_type": "const",
    "DW_TAG_volatile_type": "volatile",
    "DW_TAG_restrict_type": "__restrict",
}
_CV_ORDER = ("const", "volatile", "__restrict")
_POINTERS = {
    "DW_TAG_pointer_type": "*",
    "DW_TAG_reference_type": "&",
    "DW_TAG_rvalue_reference_type": "&&",
}
_SUFFIXES = {
    "int": "",
    "long": "L",
    "long long": "LL",
    "unsigned int": "U",
    "unsigned long": "UL",
    "unsigned long long": "ULL",
}
_CHARACTER_PREFIXES = {
    "char": "",
    "wchar_t": "L",
    "char8_t": "u8",
    "char16_t": "u",
    "char32_t": "U",
    "signed char": "(signed char)",
    "unsigned char": "(unsigned char)",
}
_ESCAPES = {
    0: r"\0",
    7: r"\a",
    8: r"\b",
    9: r"\t",
    10: r"\n",
    11: r"\v",
    12: r"\f",
    13: r"\r",
    39: r"\'",
    92: r"\\",
}


def decoded(value: Any) -> str:
    """A DWARF string attribute's value, undecodable bytes replaced."""
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def declared_name(die: Any) -> str:
    """*die*'s source name, with template arguments; ``""`` when it has none.

    For clang's nameless type-unit stub, its definition's name.
    """
    name = die.attributes.get("DW_AT_name")
    if name is None and "DW_AT_signature" in die.attributes:
        try:
            die = stub_definition(die)
            name = die.attributes.get("DW_AT_name")
        except Exception:  # noqa: BLE001 - a missing type unit leaves it unnamed
            return ""
    return "" if name is None else expanded_name(die, decoded(name.value))


def expanded_name(die: Any, name: str) -> str:
    """*name*, with the template arguments clang left out of it."""
    if die.tag not in _SPECIALIZED:
        return name
    if "DW_AT_signature" in die.attributes:
        die = stub_definition(die)
    if name.endswith(">") and not _OPERATOR.fullmatch(name):
        return name
    unit = getattr(die, "cu", None)
    if unit is None or not _may_shorten(unit):
        return name
    known: dict[int, str] = unit.__dict__.setdefault("_abicheck_full_names", {})
    if die.offset not in known:
        known[die.offset] = name  # a self-reference ends here
        known[die.offset] = _with_arguments(die, name)
    return known[die.offset]


def _may_shorten(unit: Any) -> bool:
    """Whether the unit describes template arguments and is not GCC's."""
    answer: bool | None = getattr(unit, "_abicheck_may_shorten", None)
    if answer is None:
        try:
            table = unit.get_abbrev_table()._abbrev_map.values()
            producer = unit.get_top_DIE().attributes.get("DW_AT_producer")
            answer = any(entry["tag"] in _ARGUMENTS for entry in table) and not (
                producer is not None and decoded(producer.value).startswith("GNU ")
            )
        except Exception:  # noqa: BLE001 - not a compile unit read from a file
            answer = False
        unit._abicheck_may_shorten = answer
    return answer


def _with_arguments(die: Any, name: str) -> str:
    try:
        parameters = [c for c in die.iter_children() if c.tag in _ARGUMENTS]
        if not parameters:
            return name
        arguments = [_argument(p) for p in _unpacked(parameters)]
    except Exception:  # noqa: BLE001 - a dangling argument leaves the short name
        return name
    joined = ", ".join(arguments)
    return f"{name}<{joined}{' ' if joined.endswith('>') else ''}>"


def _unpacked(parameters: list[Any]) -> Iterator[Any]:
    for parameter in parameters:
        if parameter.tag == _PACK:
            yield from (c for c in parameter.iter_children() if c.tag in _ARGUMENTS)
        else:
            yield parameter


def _argument(die: Any) -> str:
    if die.tag == _TEMPLATE_ARGUMENT:
        return decoded(die.attributes["DW_AT_GNU_template_name"].value)
    if die.tag == _TYPE_ARGUMENT:
        return _spelled(_target(die))
    return _value(_target(die), die.attributes["DW_AT_const_value"].value)


def _value(kind: Any, raw: Any) -> str:
    """An integral template argument as clang writes it."""
    if not isinstance(raw, int):
        raise ValueError("not an integral template argument")
    if kind.tag == "DW_TAG_enumeration_type":
        return _enumerator(kind, raw) or f"({_spelled(kind)}){raw}"
    name = _spelled(kind)
    if name == "bool":
        return "true" if raw else "false"
    if name in _CHARACTER_PREFIXES:
        return f"{_CHARACTER_PREFIXES[name]}'{_character(raw)}'"
    if name in _SUFFIXES:
        return f"{raw}{_SUFFIXES[name]}"
    return f"({name}){raw}"


def _enumerator(kind: Any, raw: int) -> str | None:
    """Clang before 15 names the enumerator where there is one."""
    producer = kind.cu.get_top_DIE().attributes.get("DW_AT_producer")
    if producer is None:  # a type unit: the library's first unit tells
        first = next(iter(kind.cu.dwarfinfo.iter_CUs()))
        producer = first.get_top_DIE().attributes.get("DW_AT_producer")
    version = (
        re.search(r"clang version (\d+)", decoded(producer.value)) if producer else None
    )
    if version is None or int(version[1]) >= 15:
        return None
    scoped = "DW_AT_enum_class" in kind.attributes
    for child in kind.iter_children():
        value = child.attributes.get("DW_AT_const_value")
        if value is not None and value.value == raw:
            scope = _spelled(kind) if scoped else _scope(kind).removesuffix("::")
            own = decoded(child.attributes["DW_AT_name"].value)
            return f"{scope}::{own}" if scope else own
    return None


def _character(raw: int) -> str:
    if raw in _ESCAPES:
        return _ESCAPES[raw]
    if 0x20 <= raw < 0x7F:
        return chr(raw)
    raw &= 0xFFFFFFFF if raw >= 0 else 0xFF
    if raw <= 0xFF:
        return f"\\x{raw:02x}"
    return f"\\u{raw:04x}" if raw <= 0xFFFF else f"\\U{raw:08x}"


def _target(die: Any) -> Any:
    """The type *die* refers to; ``None`` is ``void``."""
    if "DW_AT_type" not in die.attributes:
        return None
    return resolve_die_ref(die, "DW_AT_type", die.cu)


def _scope(die: Any) -> str:
    """``ns::Outer<int>::`` for a DIE declared there."""
    if "DW_AT_specification" in die.attributes:
        die = resolve_die_ref(die, "DW_AT_specification", die.cu)
    parent = die.get_parent()
    if parent is None or parent.tag not in (*_RECORDS, "DW_TAG_namespace"):
        return ""
    if parent.tag == "DW_TAG_namespace" and "DW_AT_name" not in parent.attributes:
        return f"{_scope(parent)}(anonymous namespace)::"
    return f"{_scope(parent)}{declared_name(parent)}::"


def _joined(base: str, declarator: str) -> str:
    gap = "" if not declarator or declarator.startswith("[") else " "
    return base + gap + declarator


def _spelled(die: Any, declarator: str = "", cv: frozenset[str] = frozenset()) -> str:
    """The C++ type *die* around *declarator*, in clang's spacing."""
    qualifiers = " ".join(q for q in _CV_ORDER if q in cv)
    leading = f"{qualifiers} " if qualifiers else ""
    if die is None:
        return _joined(f"{leading}void", declarator)
    tag = die.tag
    if tag in _CV:
        return _spelled(_target(die), declarator, cv | {_CV[tag]})
    if tag in _POINTERS or tag == "DW_TAG_ptr_to_member_type":
        return _pointer(die, declarator, qualifiers)
    if tag == "DW_TAG_array_type":
        if "DW_AT_GNU_vector" in die.attributes:
            lanes = _bounds(die).strip("[]")
            element = _spelled(_target(die))
            vector = f"__attribute__((__vector_size__({lanes} * sizeof({element}))))"
            return _joined(f"{leading}{vector} {element}", declarator)
        return _spelled(_target(die), declarator + _bounds(die), cv)
    if tag == "DW_TAG_subroutine_type":
        return _spelled(_target(die), declarator + _signature(die))
    if tag == "DW_TAG_atomic_type":
        return _joined(f"{leading}_Atomic({_spelled(_target(die))})", declarator)
    name = declared_name(die)
    if not name:
        raise ValueError("unnamed template argument")
    if name == "decltype(nullptr)":
        name = "std::nullptr_t"
    return _joined(f"{leading}{_scope(die)}{name}", declarator)


def _pointer(die: Any, declarator: str, qualifiers: str) -> str:
    target = _target(die)
    member = die.tag == "DW_TAG_ptr_to_member_type"
    if member:
        owner = resolve_die_ref(die, "DW_AT_containing_type", die.cu)
        operator = f"{_scope(owner)}{declared_name(owner)}::*"
    else:
        operator = _POINTERS[die.tag]
    if qualifiers:
        declarator = f"{qualifiers} {declarator}".rstrip()
    declarator = operator + declarator
    pointee = target
    while pointee is not None and pointee.tag in _CV:
        pointee = _target(pointee)
    if pointee is not None and pointee.tag == "DW_TAG_subroutine_type":
        suffix = _signature(pointee, member=member)
        return _spelled(_target(pointee), f"({declarator}){suffix}")
    if (
        pointee is not None
        and pointee.tag == "DW_TAG_array_type"
        and "DW_AT_GNU_vector" not in pointee.attributes
    ):
        declarator = f"({declarator})"
    return _spelled(target, declarator)


def _bounds(array: Any) -> str:
    bounds: list[str] = []
    for child in array.iter_children():
        if child.tag == "DW_TAG_subrange_type":
            count = child.attributes.get("DW_AT_count")
            upper = child.attributes.get("DW_AT_upper_bound")
            if count is not None:
                bounds.append(f"[{count.value}]")
            else:
                bounds.append("[]" if upper is None else f"[{upper.value + 1}]")
    return "".join(bounds)


def _signature(die: Any, *, member: bool = False) -> str:
    """``(long, ...) const &``: what follows a function declarator."""
    parameters: list[str] = []
    suffix = ""
    for child in die.iter_children():
        if child.tag == "DW_TAG_unspecified_parameters":
            parameters.append("...")
        elif child.tag == "DW_TAG_formal_parameter":
            if member and "DW_AT_artificial" in child.attributes:
                pointee = _target(_target(child))
                found = set()
                while pointee is not None and pointee.tag in _CV:
                    found.add(_CV[pointee.tag])
                    pointee = _target(pointee)
                suffix = "".join(f" {q}" for q in _CV_ORDER if q in found)
                member = False
            else:
                parameters.append(_spelled(_target(child)))
    if "DW_AT_reference" in die.attributes:
        suffix += " &"
    elif "DW_AT_rvalue_reference" in die.attributes:
        suffix += " &&"
    return f"({', '.join(parameters)}){suffix}"
