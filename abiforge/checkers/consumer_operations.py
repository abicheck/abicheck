# SPDX-License-Identifier: Apache-2.0
"""The consumer step each ``BREAKING`` kind can break.

An already-built consumer meets a library only through a few kinds of step: it
gets the image accepted, looks a name up, reads or writes storage, makes a
call, follows a class's tables, takes part in a runtime protocol, or relies on
a value it copied when it was compiled. :class:`ConsumerOperation` names those
steps, and :data:`CONSUMER_OPERATIONS` states which of them the fact a kind
reports can make fail.

A kind lists every step its *own* fact can break, not the steps of findings
that usually accompany it. Every kind whose default verdict is ``BREAKING`` has
exactly one row, and no other kind has one. A new breaking kind that fits no
step is evidence against this list of steps: extend :class:`ConsumerOperation`
with a definition of its own rather than picking the nearest row.

The steps are a hypothesis about already-built consumers. Whether unchanged
source still compiles is a separate question that this table does not answer,
and a finite list of steps is not a bound on the number of tests.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "CONSUMER_OPERATIONS",
    "ConsumerOperation",
    "OperationRow",
    "build_consumer_operations",
    "consumer_operations",
]


class ConsumerOperation(StrEnum):
    """A step of an already-built consumer that a library change can break."""

    #: The loader, the runtime or the device accepts the image and what it
    #: depends on, in the consumer's environment. Nothing was looked up yet.
    LOAD = "load-image"
    #: A name, version or ordinal recorded in the consumer resolves to the
    #: definition it meant, of the kind it expects.
    BIND = "bind-symbol"
    #: The consumer computes the address, extent and representation of storage
    #: that both sides use.
    ACCESS = "access-storage"
    #: Caller and callee agree where arguments and results travel.
    CALL = "transfer-call"
    #: The consumer follows a class's tables and pointer adjustments to a
    #: virtual function or a base subobject.
    DISPATCH = "follow-class-tables"
    #: Both sides take part in one runtime protocol: construction, destruction,
    #: initialization, type identity or unwinding.
    PROTOCOL = "run-protocol"
    #: The consumer relies on a constant compiled into it.
    VALUE = "use-compiled-value"


#: ``(steps, kinds)``.
OperationRow = tuple[frozenset[ConsumerOperation], tuple[str, ...]]

_Op = ConsumerOperation

_ROWS: tuple[OperationRow, ...] = (
    (
        frozenset({_Op.LOAD}),
        (
            "bundle_library_removed",
            "bundle_soname_skew",
            "compat_version_changed",
            "elf_class_changed",
            "elf_endianness_changed",
            "elf_machine_changed",
            "imported_symbol_unprovided",
            "macho_cpu_type_changed",
            "macho_filetype_changed",
            "musllinux_glibc_dependency_detected",
            "numpy_abi_major_incompatible",
            "pe_machine_changed",
            "sanitizer_runtime_required",
            "support_promise_component_retired",
            "sycl_image_target_removed",
            "sycl_implementation_changed",
            # The runtime refuses the launch itself, before any argument moves.
            "sycl_kernel_aspect_required",
            "sycl_kernel_launch_size_required",
            "sycl_pi_version_changed",
            "sycl_plugin_removed",
            "wheel_closure_dependency_violation",
            "wheel_tag_architecture_mismatch",
        ),
    ),
    (
        frozenset({_Op.BIND}),
        (
            "abi_tag_changed",
            "bundle_intra_dep_removed",
            "bundle_manifest_instantiation_removed",
            "char8t_migration",
            "consumer_required_symbol_removed",
            "cpo_kind_changed",
            "default_template_arg_changed",
            "func_cv_changed",
            "func_deleted",
            "func_deleted_dwarf",
            "func_deleted_elf_fallback",
            "func_language_linkage_changed",
            "func_likely_renamed",
            "func_ref_qual_changed",
            "func_removed",
            "func_removed_elf_only",
            "func_visibility_changed",
            "inline_namespace_moved",
            "inline_namespace_version_bumped",
            "instantiation_missing_from_binary",
            "internal_symbol_required_by_public_api",
            "internal_template_leaks_via_public_api",
            "kabi_crc_changed",
            "kabi_symbol_namespace_changed",
            "kabi_symbol_removed",
            "pe_forwarder_changed",
            "pe_ordinal_retargeted",
            "sycl_device_export_removed",
            "sycl_overload_set_removed",
            "sycl_pi_entrypoint_removed",
            "symbol_moved_version_node",
            # The name resolves, but to another declaration.
            "symbol_rebound",
            "symbol_renamed_batch",
            "symbol_version_defined_removed",
            "symbol_version_node_removed",
            "var_removed",
            "var_removed_elf_only",
            "var_visibility_changed",
        ),
    ),
    (
        frozenset({_Op.ACCESS}),
        (
            # The accessor compiled into the consumer reads at the old offset.
            "inline_body_references_renamed_member",
            "sycl_device_global_size_changed",
            "sycl_spec_constant_size_changed",
            "symbol_size_changed",
            "symbol_size_changed_const_object",
            "symbol_size_changed_internal",
            "tls_var_size_changed",
            "var_alignment_changed",
            "var_became_const",
            "var_type_changed",
        ),
    ),
    # A record's or scalar's layout also decides how it is passed by value.
    (
        frozenset({_Op.ACCESS, _Op.CALL}),
        (
            "anon_field_changed",
            "bundle_intra_type_changed",
            "enum_underlying_signedness_changed",
            "enum_underlying_size_changed",
            "field_bitfield_changed",
            "struct_alignment_changed",
            "struct_field_offset_changed",
            "struct_field_removed",
            "struct_field_type_changed",
            "struct_packing_changed",
            "struct_size_changed",
            "type_alignment_changed",
            "type_field_added",
            "type_field_offset_changed",
            "type_field_removed",
            "type_field_type_changed",
            "type_kind_changed",
            "type_size_changed",
            "union_field_removed",
            "union_field_type_changed",
        ),
    ),
    (
        frozenset({_Op.CALL}),
        (
            "bundle_intra_dep_signature_changed",
            "calling_convention_changed",
            "func_static_changed",
            "struct_return_convention_changed",
            "sysv_return_state_violated",
            "trivially_copyable_lost",
            "value_abi_trait_changed",
            "vector_abi_changed",
        ),
    ),
    (
        frozenset({_Op.DISPATCH}),
        (
            "func_pure_virtual_added",
            "func_virtual_added",
            "func_virtual_became_pure",
            "func_virtual_removed",
            "secondary_vtable_group_changed",
            "type_vtable_changed",
            "virtual_base_offset_changed",
            "vtable_slot_count_changed",
            "vtt_entry_target_changed",
            "vtt_slot_count_changed",
        ),
    ),
    # A thunk's name spells the offset it adjusts by. A class the consumer derives
    # has a table that names the library's thunks, so a moved base can already fail
    # at the lookup.
    (
        frozenset({_Op.BIND, _Op.DISPATCH}),
        ("vtable_thunk_offset_changed", "vtable_thunk_set_changed"),
    ),
    (
        frozenset({_Op.BIND, _Op.ACCESS, _Op.DISPATCH}),
        (
            "base_class_offset_changed",
            "base_class_position_changed",
            "base_class_virtual_changed",
            "type_base_changed",
        ),
    ),
    # A new vtable pointer also moves the data after it.
    (
        frozenset({_Op.ACCESS, _Op.DISPATCH}),
        (
            "virtual_method_added",
            "vptr_introduced",
        ),
    ),
    (
        frozenset({_Op.PROTOCOL}),
        ("array_cookie_changed", "tls_constant_initialization_lost"),
    ),
    (
        frozenset({_Op.VALUE}),
        (
            "enum_member_removed",
            "enum_member_value_changed",
            "serialization_tag_changed",
            "var_lost_const",
        ),
    ),
    # A C++ name spells the function's parameter types, and a template's return
    # type too. An old C++ caller then fails at the lookup, while a C caller finds
    # the name and goes wrong afterwards.
    (
        frozenset({_Op.BIND, _Op.CALL}),
        (
            "func_params_changed",
            "func_return_changed",
            "func_variadic_added",
            "func_variadic_removed",
            "sycl_device_function_abi_changed",
        ),
    ),
    (
        frozenset({_Op.BIND, _Op.ACCESS, _Op.CALL}),
        (
            "atomic_qualifier_changed",
            "bit_int_width_changed",
            "integer_model_changed",
            "long_double_abi_changed",
            "template_return_type_changed",
            "time64_abi_changed",
            "typedef_base_changed",
        ),
    ),
    # Kinds whose fact is a cause with several separate consequences.
    (frozenset({_Op.LOAD, _Op.CALL}), ("elf_abi_flags_changed",)),
    (
        frozenset({_Op.BIND, _Op.ACCESS}),
        (
            # Two names stopped sharing one object: a write through one of them
            # no longer reaches the other.
            "exported_object_alias_changed",
            "glibcxx_dual_abi_changed",
            # A pointer still travels in the same place; what it points to is
            # read as something else, and a C++ name spells the pointer type.
            "handle_type_changed",
            "param_pointer_level_changed",
            "return_pointer_level_changed",
            # The name now denotes another kind of object: calling it, or
            # reading it with the old thread-local or plain access, goes wrong.
            "symbol_type_changed",
            "template_param_type_changed",
        ),
    ),
    (frozenset({_Op.BIND, _Op.PROTOCOL}), ("type_visibility_changed",)),
    (
        frozenset({_Op.ACCESS, _Op.DISPATCH, _Op.PROTOCOL}),
        ("rtti_inheritance_changed",),
    ),
    (
        frozenset({_Op.ACCESS, _Op.CALL, _Op.DISPATCH}),
        ("internal_type_leaks_via_public_api",),
    ),
)


def build_consumer_operations(
    rows: Iterable[OperationRow],
) -> Mapping[str, frozenset[ConsumerOperation]]:
    """Flatten *rows* into ``kind -> steps``; a duplicate or empty row is an error."""
    table: dict[str, frozenset[ConsumerOperation]] = {}
    for steps, kinds in rows:
        if not steps:
            raise ValueError(f"no consumer step for {kinds}")
        for kind in kinds:
            if kind in table:
                raise ValueError(f"{kind!r} has more than one consumer-operation row")
            table[kind] = steps
    return MappingProxyType(table)


CONSUMER_OPERATIONS: Mapping[str, frozenset[ConsumerOperation]] = (
    build_consumer_operations(_ROWS)
)


def consumer_operations(kind_name: str) -> frozenset[ConsumerOperation]:
    """The steps a break of the kind member *kind_name* can fail at.

    Empty for a kind without a ``BREAKING`` default.
    """
    return CONSUMER_OPERATIONS.get(kind_name.lower(), frozenset())
