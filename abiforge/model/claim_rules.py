# SPDX-License-Identifier: Apache-2.0
"""What each supported ``ChangeKind`` asserts about measured facts.

Two tables with separate jobs. ``CLAIM_RULES`` says which measurement decides
a reported kind: the claim must be true. ``OBLIGATIONS`` says which kinds may
account for a measured change: nothing observed may be dropped. Both are
written from the ELF, DWARF and Itanium definitions of the properties. Neither
reads a detector, and a kind in no table is ``unsupported``, never assumed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from abiforge.model.claims import Value

Relation = Literal["changed", "removed", "added"]

_BREAK = frozenset({"BREAKING"})
_SAFE = frozenset({"COMPATIBLE", "COMPATIBLE_WITH_RISK"})
_ANY = frozenset({"BREAKING", "API_BREAK", *_SAFE})


@dataclass(frozen=True)
class ClaimRule:
    aspect: str
    relation: Relation
    family: str
    decisions: frozenset[str] = _BREAK
    #: Render a measured value the way the report spells it. ``None``: the
    #: report's text is display only, so its value stays unverified.
    render: Callable[[Value], str] | None = None
    #: The subject is ``Owner::member`` when no separate slot is given.
    member: bool = False
    #: The claim names a side of a whole tuple (a vtable, a base list).
    unverified: tuple[str, ...] = ()
    #: Several facts of one entity may carry the change. Any one decides.
    any_slot: bool = False
    #: A second aspect that also makes the claim true, for a kind that covers
    #: two properties. The DWARF layout diff calls a member's type changed when
    #: its name or its size did.
    also: str = ""
    #: What the first aspect has to be on both sides for ``also`` to count.
    also_when: Value | None = None
    #: For a kind that names a direction: whether old to new goes that way.
    direction: Callable[[Value, Value], bool] | None = None


@dataclass(frozen=True)
class Obligation:
    aspect: str
    relation: Relation
    kinds: frozenset[str]


def _bits(value: Value) -> str:
    return str(value)


def _width(value: Value) -> str:
    return f"bits={value}"


def _bytes(value: Value) -> str:
    return str(int(value) // 8) if isinstance(value, int) else str(value)


def _variadic(value: Value) -> str:
    return "variadic" if value else "fixed-arity"


def _gained(old: Value, new: Value) -> bool:
    return not old and bool(new)


def _lost(old: Value, new: Value) -> bool:
    return bool(old) and not new


def _strengthened(old: Value, new: Value) -> bool:
    return (old, new) == ("weak", "global")


def _not_strengthened(old: Value, new: Value) -> bool:
    return not _strengthened(old, new)


_LAYOUT = ("runtime_object_usage", "consumer_reads_member")
_CALL = ("call_sites_in_consumers", "spelling_of_types")
_LOADER = ("consumer_imports_symbol",)
_VIRTUAL = ("dynamic_type_at_call_site", "spelling_of_slots")

CLAIM_RULES: dict[str, ClaimRule] = {
    # Records, from DWARF, a compiled probe and the compiler's class dump.
    "type_size_changed": ClaimRule(
        "record.size", "changed", "record", render=_bits, unverified=_LAYOUT
    ),
    "struct_size_changed": ClaimRule(
        "record.size", "changed", "record", unverified=_LAYOUT
    ),
    "type_alignment_changed": ClaimRule(
        "record.align", "changed", "record", render=_bits, unverified=_LAYOUT
    ),
    "struct_packing_changed": ClaimRule(
        "record.packed",
        "changed",
        "record",
        unverified=(*_LAYOUT, "packing_attribute"),
        # The limit of a packed record may change. ``aligned(16)`` packs nothing.
        also="record.align",
        also_when=True,
    ),
    "type_field_offset_changed": ClaimRule(
        "field.offset",
        "changed",
        "record",
        render=_bits,
        member=True,
        unverified=_LAYOUT,
    ),
    "struct_field_offset_changed": ClaimRule(
        "field.offset", "changed", "record", member=True, unverified=_LAYOUT
    ),
    "type_field_removed": ClaimRule(
        "field.offset", "removed", "record", member=True, unverified=_LAYOUT
    ),
    "struct_field_removed": ClaimRule(
        "field.offset", "removed", "record", member=True, unverified=_LAYOUT
    ),
    "union_field_removed": ClaimRule(
        "field.offset", "removed", "record", member=True, unverified=_LAYOUT
    ),
    "type_field_added": ClaimRule(
        "field.offset", "added", "record", member=True, unverified=_LAYOUT
    ),
    "type_field_added_compatible": ClaimRule(
        "field.offset",
        "added",
        "record",
        decisions=_SAFE,
        member=True,
        unverified=_LAYOUT,
    ),
    "union_field_added": ClaimRule(
        "field.offset",
        "added",
        "record",
        decisions=_SAFE,
        member=True,
        unverified=_LAYOUT,
    ),
    "type_field_type_changed": ClaimRule(
        "field.type",
        "changed",
        "record",
        member=True,
        unverified=(*_LAYOUT, "spelling_of_types"),
    ),
    "struct_field_type_changed": ClaimRule(
        "field.type",
        "changed",
        "record",
        also="field.size",
        member=True,
        unverified=(*_LAYOUT, "spelling_of_types"),
    ),
    "union_field_type_changed": ClaimRule(
        "field.type",
        "changed",
        "record",
        member=True,
        unverified=(*_LAYOUT, "spelling_of_types"),
    ),
    "field_bitfield_changed": ClaimRule(
        "field.width",
        "changed",
        "record",
        render=_width,
        member=True,
        unverified=_LAYOUT,
    ),
    # Enumerators.
    "enum_member_value_changed": ClaimRule(
        "enum.value", "changed", "enum", render=_bits, member=True
    ),
    "enum_member_removed": ClaimRule(
        "enum.value", "removed", "enum", render=_bits, member=True
    ),
    "enum_member_added": ClaimRule(
        "enum.value", "added", "enum", decisions=_ANY, render=_bits, member=True
    ),
    "enum_underlying_size_changed": ClaimRule("enum.size", "changed", "enum"),
    # The dynamic symbol table.
    "func_removed": ClaimRule(
        "symbol.binding", "removed", "symbol", unverified=_LOADER
    ),
    "func_removed_elf_only": ClaimRule(
        "symbol.binding", "removed", "symbol", unverified=_LOADER
    ),
    "var_removed": ClaimRule("symbol.binding", "removed", "symbol", unverified=_LOADER),
    "var_removed_elf_only": ClaimRule(
        "symbol.binding", "removed", "symbol", unverified=_LOADER
    ),
    "func_visibility_changed": ClaimRule(
        "symbol.binding", "removed", "symbol", unverified=_LOADER
    ),
    "var_visibility_changed": ClaimRule(
        "symbol.binding", "removed", "symbol", unverified=_LOADER
    ),
    "func_added": ClaimRule(
        "symbol.binding", "added", "symbol", decisions=_SAFE, unverified=_LOADER
    ),
    "func_added_elf_only": ClaimRule(
        "symbol.binding", "added", "symbol", decisions=_SAFE, unverified=_LOADER
    ),
    "var_added": ClaimRule(
        "symbol.binding", "added", "symbol", decisions=_SAFE, unverified=_LOADER
    ),
    "var_added_elf_only": ClaimRule(
        "symbol.binding", "added", "symbol", decisions=_SAFE, unverified=_LOADER
    ),
    "symbol_binding_changed": ClaimRule(
        "symbol.binding",
        "changed",
        "symbol",
        decisions=_SAFE,
        render=_bits,
        unverified=_LOADER,
        direction=_not_strengthened,
    ),
    "symbol_binding_strengthened": ClaimRule(
        "symbol.binding",
        "changed",
        "symbol",
        decisions=_SAFE,
        render=_bits,
        unverified=_LOADER,
        direction=_strengthened,
    ),
    "func_visibility_protected_changed": ClaimRule(
        "symbol.visibility",
        "changed",
        "symbol",
        decisions=_SAFE,
        render=_bits,
        unverified=(*_LOADER, "symbol_interposition"),
    ),
    "symbol_moved_version_node": ClaimRule(
        "symbol.versions", "changed", "symbol", unverified=_LOADER
    ),
    "symbol_version_defined_removed": ClaimRule(
        "version.node", "removed", "symbol", unverified=_LOADER
    ),
    "symbol_version_node_removed": ClaimRule(
        "version.node", "removed", "symbol", unverified=_LOADER
    ),
    "symbol_version_defined_added": ClaimRule(
        "version.node", "added", "symbol", decisions=_SAFE, unverified=_LOADER
    ),
    "symbol_size_changed": ClaimRule(
        "symbol.size",
        "changed",
        "symbol",
        render=_bytes,
        unverified=("copy_relocation",),
    ),
    "vtable_slot_count_changed": ClaimRule(
        "symbol.size", "changed", "cxx", render=_bytes, unverified=_VIRTUAL
    ),
    # Signatures, from DWARF subprograms.
    "func_params_changed": ClaimRule(
        "function.params",
        "changed",
        "function",
        decisions=frozenset({"BREAKING", "API_BREAK"}),
        unverified=_CALL,
    ),
    "func_return_changed": ClaimRule(
        "function.return",
        "changed",
        "function",
        decisions=frozenset({"BREAKING", "API_BREAK"}),
        unverified=_CALL,
    ),
    "param_pointer_level_changed": ClaimRule(
        "function.param_depth", "changed", "function", render=_bits, unverified=_CALL
    ),
    "return_pointer_level_changed": ClaimRule(
        "function.return_depth", "changed", "function", render=_bits, unverified=_CALL
    ),
    "func_variadic_added": ClaimRule(
        "function.variadic",
        "changed",
        "function",
        render=_variadic,
        unverified=_CALL,
        direction=_gained,
    ),
    "func_variadic_removed": ClaimRule(
        "function.variadic",
        "changed",
        "function",
        render=_variadic,
        unverified=_CALL,
        direction=_lost,
    ),
    "struct_return_convention_changed": ClaimRule(
        "function.return_abi", "changed", "function", unverified=_CALL
    ),
    "var_type_changed": ClaimRule(
        "object.type", "changed", "function", unverified=("spelling_of_types",)
    ),
    # C++ records, from DWARF inheritance and the class dump. ``record.bases``
    # are the direct non-virtual bases, ``record.virtual_bases`` the others.
    "type_base_changed": ClaimRule(
        "record.bases",
        "changed",
        "cxx",
        also="record.virtual_bases",
        unverified=_LAYOUT,
    ),
    "base_class_position_changed": ClaimRule(
        "record.bases", "changed", "cxx", unverified=_LAYOUT
    ),
    "base_class_virtual_changed": ClaimRule(
        "record.virtual_bases", "changed", "cxx", unverified=_LAYOUT
    ),
    "base_class_offset_changed": ClaimRule(
        "base.offset",
        "changed",
        "cxx",
        render=_bits,
        any_slot=True,
        unverified=(*_LAYOUT, "which_base_when_reported_without_one"),
    ),
    "type_vtable_changed": ClaimRule(
        "record.vtable", "changed", "cxx", unverified=_VIRTUAL
    ),
    "func_virtual_removed": ClaimRule(
        "method.slot", "removed", "cxx", unverified=_VIRTUAL
    ),
    "func_virtual_added": ClaimRule("method.slot", "added", "cxx", unverified=_VIRTUAL),
}

_FUNCTION_EDIT = frozenset(
    {
        "func_params_changed",
        "func_return_changed",
        "func_variadic_added",
        "func_variadic_removed",
        "param_pointer_level_changed",
        "return_pointer_level_changed",
    }
)
_EXPORT_GONE = _FUNCTION_EDIT | {
    "func_removed",
    "func_removed_elf_only",
    "var_removed",
    "var_removed_elf_only",
    "func_visibility_changed",
    "var_visibility_changed",
    "func_likely_renamed",
    "func_deleted",
    "func_deleted_elf_fallback",
    "func_deleted_dwarf",
    "func_became_inline",
    "vtable_symbol_identity_changed",
}

OBLIGATIONS: tuple[Obligation, ...] = (
    Obligation(
        "record.size",
        "changed",
        frozenset({"type_size_changed", "struct_size_changed"}),
    ),
    Obligation(
        "record.align",
        "changed",
        frozenset(
            {
                "type_alignment_changed",
                "struct_alignment_changed",
                "struct_packing_changed",
            }
        ),
    ),
    Obligation(
        "field.offset",
        "changed",
        frozenset({"type_field_offset_changed", "struct_field_offset_changed"}),
    ),
    Obligation(
        "field.offset",
        "removed",
        frozenset(
            {
                "type_field_removed",
                "struct_field_removed",
                "union_field_removed",
                "field_renamed",
            }
        ),
    ),
    Obligation(
        "field.offset",
        "added",
        frozenset(
            {
                "type_field_added",
                "type_field_added_compatible",
                "union_field_added",
                "field_renamed",
                "used_reserved_field",
            }
        ),
    ),
    Obligation("field.width", "changed", frozenset({"field_bitfield_changed"})),
    Obligation(
        "field.type",
        "changed",
        frozenset(
            {
                "type_field_type_changed",
                "struct_field_type_changed",
                "union_field_type_changed",
                "abi_equivalent_type_changed",
            }
        ),
    ),
    Obligation(
        "record.bases",
        "changed",
        frozenset(
            {
                "type_base_changed",
                "base_class_position_changed",
                "base_class_virtual_changed",
            }
        ),
    ),
    Obligation(
        "record.virtual_bases",
        "changed",
        frozenset({"base_class_virtual_changed", "type_base_changed"}),
    ),
    Obligation(
        "base.offset",
        "changed",
        frozenset(
            {
                "base_class_offset_changed",
                "base_class_virtual_changed",
                "type_base_changed",
                "virtual_base_offset_changed",
            }
        ),
    ),
    Obligation(
        "record.vtable",
        "changed",
        frozenset(
            {
                "type_vtable_changed",
                "virtual_method_added",
                "vptr_introduced",
                "secondary_vtable_group_changed",
            }
        ),
    ),
    Obligation(
        "enum.value",
        "changed",
        frozenset({"enum_member_value_changed", "enum_last_member_value_changed"}),
    ),
    Obligation(
        "enum.value",
        "removed",
        frozenset({"enum_member_removed", "enum_member_renamed"}),
    ),
    Obligation(
        "enum.value", "added", frozenset({"enum_member_added", "enum_member_renamed"})
    ),
    Obligation("symbol.binding", "removed", _EXPORT_GONE),
    Obligation(
        "symbol.binding",
        "changed",
        frozenset(
            {
                "symbol_binding_changed",
                "symbol_binding_strengthened",
                "symbol_binding_became_unique",
                "symbol_binding_lost_unique",
            }
        ),
    ),
    Obligation(
        "symbol.size",
        "changed",
        frozenset(
            {
                "symbol_size_changed",
                "symbol_size_changed_const_object",
                "symbol_size_changed_internal",
            }
        ),
    ),
    Obligation(
        "symbol.visibility",
        "changed",
        frozenset(
            {
                "func_visibility_protected_changed",
                "symbol_elf_visibility_changed",
                "protected_visibility_changed",
            }
        ),
    ),
    Obligation(
        "symbol.versions",
        "changed",
        frozenset(
            {
                "symbol_moved_version_node",
                "symbol_version_alias_changed",
                "symbol_version_defined_removed",
            }
        ),
    ),
    Obligation(
        "function.params",
        "changed",
        frozenset(
            {
                "func_params_changed",
                "param_pointer_level_changed",
                "abi_equivalent_type_changed",
            }
        ),
    ),
    Obligation(
        "function.return",
        "changed",
        frozenset(
            {
                "func_return_changed",
                "return_pointer_level_changed",
                "abi_equivalent_type_changed",
            }
        ),
    ),
    Obligation(
        "function.variadic",
        "changed",
        frozenset({"func_variadic_added", "func_variadic_removed"}),
    ),
)

_IDENT = re.compile(r"[A-Za-z_]\w*")


def _slot(value: Value) -> tuple[str, str]:
    """The register class and width a canonical ``class:bits`` type takes."""
    text = str(value)
    head, _, rest = text.partition(":")
    if head.startswith("*"):
        return "integer", "64"
    kind = "integer" if head in ("signed", "unsigned", "bool") else head
    return kind, _IDENT.sub("", rest) if kind == "integer" else rest


def call_preserved(old: Value, new: Value) -> bool:
    """Whether every slot an old caller fills still means the same thing.

    The parameter values are canonical ``class:bits`` tuples from DWARF. An
    old caller stays correct when the new list is no longer than the old one
    and each remaining slot has the same class and width. This is the only
    shape in which a changed list may be reported as source-only.
    """
    if not isinstance(old, tuple) or not isinstance(new, tuple):
        return False

    return len(new) <= len(old) and all(
        _slot(a) == _slot(b) for a, b in zip(new, old, strict=False)
    )


def return_preserved(
    old: Value, new: Value, old_way: Value | None, new_way: Value | None
) -> bool | None:
    """Whether an old caller still finds its result. ``None``: not established.

    A scalar's class and width settle it. A record needs its measured return
    convention (*old_way*, *new_way*). Another convention breaks the caller. The
    same one does not prove that the members mean the same, so it settles nothing.
    """
    if old == "void":
        # The old caller reads nothing, but it reserves no memory either.
        return True if _is_scalar(new) else False if new_way == "memory" else None
    if new == "void":
        return False
    if _is_scalar(old) and _is_scalar(new):
        return _slot(old) == _slot(new)
    if old_way is not None and new_way is not None and old_way != new_way:
        return False
    if (_is_scalar(old) and new_way == "memory") or (
        _is_scalar(new) and old_way == "memory"
    ):
        return False
    return None


def _is_scalar(value: Value) -> bool:
    return _slot(value)[0] in ("integer", "float")
