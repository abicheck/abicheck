# SPDX-License-Identifier: Apache-2.0
"""Consumer operations for Linux x86-64, independent of detector vocabulary.

The links below nominate experiments. A joint obligation needs a composed
witness. Its component observations alone cannot discharge it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Operation:
    observation: str
    linux_ids: tuple[str, ...]
    c_families: tuple[str, ...]


OPERATIONS = {
    "array-member-address": Operation(
        "Read rows[i].tag at the old offset and stride, varying each independently and together.",
        ("A2", "A3", "A2×D1", "R3×A2"),
        ("array_object", "nested_aggregate_alignment"),
    ),
    "argument-transport": Operation(
        "Receive the old caller's aggregate and trailing sentinel across the register boundary.",
        ("C1", "C3", "L2×C1", "L3×C1", "C1×C3", "L3×C1×C3", "R2×C1"),
        (
            "aggregate_argument",
            "aggregate_argument_class",
            "aggregate_register_exhaustion",
        ),
    ),
    "return-transport": Operation(
        "Read the callee's result from registers or caller-owned result storage.",
        ("C2", "V3×C2"),
        ("aggregate_return", "aggregate_return_class", "aggregate_mixed_memory_return"),
    ),
    "symbol-resolution": Operation(
        "Resolve the original import to its intended provider and call it.",
        ("S1", "M1×S1", "S4", "R4×S4"),
        ("visibility", "weak_binding", "symbol_version"),
    ),
    "symbol-version": Operation(
        "Resolve a frozen name and version when a distinct default is added.",
        ("S2", "M2×S2"),
        ("symbol_version", "symbol_version_default"),
    ),
    "static-lifetime": Operation(
        "Observe shared() across two DSOs through failed initialization, retry, identity and teardown.",
        ("R4", "R4×S4"),
        (),
    ),
}


@dataclass(frozen=True, slots=True)
class Step:
    """One kind of contact between an already-built client and the library."""

    failure: str
    rules: tuple[str, ...]


# Every local rule of the inventory belongs to exactly one step: the first point
# where a frozen client goes wrong when only that rule is violated. Interaction
# rows combine the steps of their components. A step without rules is one the
# platform ABI documents do not govern.
STEPS = {
    "load-image": Step(
        "The loader refuses the image or one of its dependencies.", ("S3", "D3")
    ),
    "bind-symbol": Step(
        "A recorded name or version resolves to nothing, or to another definition.",
        ("M1", "M2", "S1", "S2", "S4"),
    ),
    "access-storage": Step(
        "The client computes a stale address, extent or representation.",
        (
            *("L1", "L2", "L3", "L4", "A1", "A2", "A3", "A4"),
            *("H1", "H2", "M3", "D1", "D2", "D4"),
        ),
    ),
    "transfer-call": Step(
        "Caller and callee disagree on where a value travels.",
        ("C1", "C2", "C3", "C4", "R2"),
    ),
    "follow-class-tables": Step(
        "A table entry or pointer adjustment leads to the wrong function or subobject.",
        ("H3", "H4", "V1", "V2", "V3", "V4", "M4"),
    ),
    "run-protocol": Step(
        "The two sides disagree on construction, destruction, type identity or unwinding.",
        ("R1", "R3", "R4", "E1", "E2", "E3", "E4"),
    ),
    "use-compiled-value": Step(
        "The client keeps using a constant the library no longer agrees with.", ()
    ),
}

# Related generator edits only. A tested edit need not distinguish every
# required observation. In particular two separate edits never prove a joint case.
RELATED = {
    "L1": "enum_underlying_narrow",
    "L2": "struct_swap_fields",
    "L3": "bitfield_width_crosses_unit",
    "L4": "union_member_raises_alignment",
    "A1": "public_record_grew",
    "A2": "union_array_stride_grows",
    "A3": "field_inserted_at_head",
    "A4": "array_grown_into_padding",
    "C1": "by_value_struct_became_nontrivial",
    "C2": "returned_struct_grew_past_registers",
    "C3": "pressure_payload_reordered",
    "C4": "func_became_variadic",
    "H1": "bases_reordered",
    "H2": "nonpod_field_added_in_tail_padding",
    "H3": "virtual_bases_reordered",
    "H4": "base_added_nonvirtual",
    "V1": "virtual_reorder",
    "V2": "secondary_base_became_polymorphic",
    "V3": "override_return_became_covariant",
    "V4": "diamond_construction_tables_reordered",
    "M1": "abi_tag_added",
    "M2": "inline_namespace_version_bumped",
    "M3": "member_data_reordered",
    "M4": "member_virtual_slots_reordered",
    "R1": "destructor_became_nonvirtual",
    "R2": "by_value_struct_became_nontrivial",
    "R3": "array_delete_takes_size",
    "R4": "gnu_unique_static_added",
    "E1": "class_rtti_became_protected",
    "E2": "base_access_narrowed",
    "E3": "exception_base_became_private",
    "E4": "exception_base_became_private",
    "S1": "export_localized_header_kept",
    "S2": "symbol_moved_version_node",
    "S3": "needed_removed",
    "S4": "weak_became_global",
    "D1": "object_shrank",
    "D2": "object_became_tls",
    "D3": "glibc_floor_raised",
    "D4": "std_string_abi_flipped",
}


# Each entry names observations in a real campaign; these are bounded
# samples of a requirement, never a certificate for the entire family.
PROBES = {
    "layout": ("-m abiforge.run.linux_map_layout", "L1 L2 A2 A3 D1 A2×D1"),
    "layout_cpp17": (
        "-m abiforge.run.linux_map_layout --cc g++ --std c++17",
        "L1 L2 A2 A3 D1 A2×D1",
    ),
    "enum_endpoints": (
        "enum-certificate/checker.py --driver g++ --driver clang++",
        "L1 C1 C4 L1×C4",
    ),
    "bitfields": ("packed_pressure.py --bitfields", "L3 L3×C1 L3×C1×C3"),
    "shared_runtime": ("shared-runtime/checker.py", "R4×S4 D2×S4"),
    "placement": ("packed_pressure.py", "C1 C3 C1×C3"),
    "members": ("member-pointers/checker.py", "L2 V1 M3 M4 H4 H4×M4"),
    "construction": ("followup/cpp/map_checker.py", "H3 V4 E1 E2 E3 E4 H3×V4 H3×E2"),
    "destruction": ("array-delete/checker.py", "R1 R3 A2 R3×A2"),
    "binding": ("versioned-template/checker.py", "M1 M2 S1 S2 M1×S1 M2×S2"),
    "guard": ("shared-guard/checker.py", "R4 S4"),
    "tls": ("tls/checker.py", "D2"),
    "covariant": ("covariant/checker.py", "H1 V3 V3×C2"),
    "nested": ("nested/checker.py", "L4 A1 A4"),
    "runtime": ("runtime-floor/checker.py", "S3 D3"),
    "subobjects": ("subobjects/checker.py", "H1 H2 V2 H1×V2 H3×V2 V2×R1"),
    "dual_string": ("dual-string/checker.py", "D4 D4×M1"),
    "binding_rtti": ("rtti-binding/checker.py", "E1×S4"),
    "variadic": ("varargs/checker.py", "C4 L1×C4"),
    "field_transport": ("field-transport/checker.py", "L2×C1"),
    "transport": ("-m formal.experiments.linux_l2_contracts", "C1 C2 R2 R2×C1"),
}
