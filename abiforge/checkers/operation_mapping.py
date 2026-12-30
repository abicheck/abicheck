# SPDX-License-Identifier: Apache-2.0
"""Which ABI rule each finding kind can report, joined to the consumer steps.

Two tables written from different sides meet here. ``KIND_RULES`` reads a kind
and names the local rules of the Linux inventory whose violation it reports.
``consumer_operations.py`` reads the same kind and names the consumer steps it
can break. ``conflicts`` compares them through the rule partition of
``model/operation_inventory.STEPS``, so an error in either table shows up.

The links nominate detectors. A rule with a kind is not thereby covered, and
nothing here defines ground truth.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from abiforge.checkers.consumer_operations import consumer_operations
from abiforge.checkers.kind_catalog import default_verdict, kind_names
from abiforge.model.operation_inventory import OPERATIONS, STEPS

# (rules, kinds). A kind with a non-breaking default verdict appears where it is
# the checker's only answer, or an additional one, for that rule.
_RULE_ROWS: tuple[tuple[str, str], ...] = (
    # Object layout and aggregates
    (
        "L2 A1 A2 A4 C1 C2 C3",
        "TYPE_SIZE_CHANGED STRUCT_SIZE_CHANGED TYPE_FIELD_ADDED TYPE_FIELD_REMOVED"
        " STRUCT_FIELD_REMOVED BUNDLE_INTRA_TYPE_CHANGED",
    ),
    (
        "L2 A1 A3 M3 C1 C2 C3",
        "TYPE_FIELD_OFFSET_CHANGED STRUCT_FIELD_OFFSET_CHANGED",
    ),
    (
        "L1 L2 A1 A4 C1 C2",
        "TYPE_FIELD_TYPE_CHANGED STRUCT_FIELD_TYPE_CHANGED",
    ),
    ("L2 L4 C1 C2", "ANON_FIELD_CHANGED TYPE_KIND_CHANGED"),
    ("L4 C1 C2", "UNION_FIELD_REMOVED UNION_FIELD_TYPE_CHANGED"),
    ("L4 A1 C1 C3", "TYPE_ALIGNMENT_CHANGED STRUCT_ALIGNMENT_CHANGED"),
    ("L3 C1", "FIELD_BITFIELD_CHANGED STRUCT_PACKING_CHANGED"),
    (
        "L1 C1 C2",
        "ENUM_UNDERLYING_SIGNEDNESS_CHANGED ENUM_UNDERLYING_SIZE_CHANGED",
    ),
    ("L1 L2 C1 C2 M1", "TIME64_ABI_CHANGED"),
    (
        "L1 C1 C2 M1",
        "ATOMIC_QUALIFIER_CHANGED BIT_INT_WIDTH_CHANGED INTEGER_MODEL_CHANGED"
        " LONG_DOUBLE_ABI_CHANGED TYPEDEF_BASE_CHANGED",
    ),
    (
        "L1 M1",
        "HANDLE_TYPE_CHANGED PARAM_POINTER_LEVEL_CHANGED RETURN_POINTER_LEVEL_CHANGED",
    ),
    ("L2", "INLINE_BODY_REFERENCES_RENAMED_MEMBER"),
    ("L2 C2 M1", "TEMPLATE_RETURN_TYPE_CHANGED"),
    ("L2 M2", "TEMPLATE_PARAM_TYPE_CHANGED"),
    ("L2 C1 V1", "INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API"),
    (
        "L1",
        "CHAR_SIGNEDNESS_CHANGED WCHAR_MODEL_CHANGED",
    ),
    # Calls
    ("C1 C2 C3", "CALLING_CONVENTION_CHANGED"),
    ("C1 C3 M1", "FUNC_PARAMS_CHANGED"),
    ("C1 C3", "FUNC_STATIC_CHANGED"),
    ("C2 M1", "FUNC_RETURN_CHANGED"),
    ("C2", "STRUCT_RETURN_CONVENTION_CHANGED"),
    ("C1 C2", "BUNDLE_INTRA_DEP_SIGNATURE_CHANGED VECTOR_ABI_CHANGED"),
    ("C4 M1", "FUNC_VARIADIC_ADDED FUNC_VARIADIC_REMOVED"),
    ("R2 C1 C2", "TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED"),
    # Inheritance and virtual dispatch
    (
        "H1 H2 H4 S1",
        "BASE_CLASS_OFFSET_CHANGED BASE_CLASS_POSITION_CHANGED TYPE_BASE_CHANGED",
    ),
    ("H1 H3 H4 S1", "BASE_CLASS_VIRTUAL_CHANGED"),
    ("H2", "TAIL_PADDING_REUSE_CHANGED"),
    ("H3 H4", "VIRTUAL_BASE_OFFSET_CHANGED"),
    ("L2 V1", "VIRTUAL_METHOD_ADDED VPTR_INTRODUCED"),
    (
        "V1 M4",
        "FUNC_PURE_VIRTUAL_ADDED FUNC_VIRTUAL_ADDED FUNC_VIRTUAL_REMOVED"
        " TYPE_VTABLE_CHANGED VTABLE_SLOT_COUNT_CHANGED",
    ),
    ("V1", "FUNC_VIRTUAL_BECAME_PURE"),
    ("V2", "SECONDARY_VTABLE_GROUP_CHANGED"),
    ("V2 V3 S1", "VTABLE_THUNK_OFFSET_CHANGED VTABLE_THUNK_SET_CHANGED"),
    ("V3", "FUNC_RETURN_COVARIANT_NARROWED"),
    ("V4", "VTT_ENTRY_TARGET_CHANGED VTT_SLOT_COUNT_CHANGED"),
    ("C3", "SYSV_RETURN_STATE_VIOLATED"),
    # Names and binding
    (
        "M1 S1",
        "ABI_TAG_CHANGED CHAR8T_MIGRATION CPO_KIND_CHANGED FUNC_CV_CHANGED"
        " FUNC_LANGUAGE_LINKAGE_CHANGED FUNC_REF_QUAL_CHANGED",
    ),
    (
        "M2 S1",
        "DEFAULT_TEMPLATE_ARG_CHANGED INLINE_NAMESPACE_MOVED"
        " INLINE_NAMESPACE_VERSION_BUMPED INSTANTIATION_MISSING_FROM_BINARY"
        " INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API",
    ),
    (
        "S1",
        "BUNDLE_INTRA_DEP_REMOVED BUNDLE_MANIFEST_INSTANTIATION_REMOVED"
        " CONSUMER_REQUIRED_SYMBOL_REMOVED FUNC_DELETED FUNC_DELETED_DWARF"
        " FUNC_DELETED_ELF_FALLBACK FUNC_LIKELY_RENAMED FUNC_REMOVED"
        " FUNC_REMOVED_ELF_ONLY FUNC_VISIBILITY_CHANGED"
        " INTERNAL_SYMBOL_REQUIRED_BY_PUBLIC_API SYMBOL_REBOUND SYMBOL_RENAMED_BATCH VAR_REMOVED"
        " VAR_REMOVED_ELF_ONLY VAR_VISIBILITY_CHANGED",
    ),
    ("S1 D2", "SYMBOL_TYPE_CHANGED"),
    (
        "S2",
        "SYMBOL_MOVED_VERSION_NODE SYMBOL_VERSION_ALIAS_CHANGED"
        " SYMBOL_VERSION_DEFINED_REMOVED SYMBOL_VERSION_NODE_REMOVED",
    ),
    (
        "S3",
        "BUNDLE_LIBRARY_REMOVED BUNDLE_SONAME_SKEW IMPORTED_SYMBOL_UNPROVIDED"
        " NEEDED_REMOVED RUNTIME_NEEDED_UNRESOLVED SANITIZER_RUNTIME_REQUIRED"
        " SONAME_CHANGED SUPPORT_PROMISE_COMPONENT_RETIRED",
    ),
    ("S4 D1", "EXPORTED_OBJECT_ALIAS_CHANGED"),
    ("S4", "SYMBOL_BINDING_STRENGTHENED"),
    # Data, thread-local storage and the runtime
    (
        "D1",
        "SYMBOL_SIZE_CHANGED SYMBOL_SIZE_CHANGED_CONST_OBJECT"
        " SYMBOL_SIZE_CHANGED_INTERNAL VAR_ALIGNMENT_CHANGED VAR_TYPE_CHANGED",
    ),
    ("D1 D2", "TLS_VAR_SIZE_CHANGED"),
    ("D2", "STATIC_TLS_INTRODUCED TLS_MODEL_CHANGED"),
    ("D3", "RUNTIME_FLOOR_RAISED SYMBOL_VERSION_REQUIRED_ADDED"),
    ("D4 M1", "GLIBCXX_DUAL_ABI_CHANGED"),
    # Lifetime, type identity and exceptions
    ("R1", "POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR"),
    ("R3", "ARRAY_COOKIE_CHANGED"),
    ("R4", "TLS_CONSTANT_INITIALIZATION_LOST THREADSAFE_STATICS_MODE_CHANGED"),
    ("R4 S4", "SYMBOL_BINDING_BECAME_UNIQUE SYMBOL_BINDING_LOST_UNIQUE"),
    ("E1 S1", "TYPE_VISIBILITY_CHANGED"),
    ("E1 S4", "VTABLE_SYMBOL_IDENTITY_CHANGED"),
    ("E2 E3", "BASE_CLASS_ACCESS_NARROWED"),
    (
        "E4",
        "EXCEPTIONS_MODE_CHANGED FUNC_EXCEPTION_SPEC_CHANGED FUNC_NOEXCEPT_REMOVED",
    ),
    ("E2 E3 H1 H4", "RTTI_INHERITANCE_CHANGED"),
)

# Breaking kinds that report no rule of this profile, by reason. OTHER_PROFILE
# kinds belong to another platform or ecosystem. NO_RULE kinds are inside this
# profile, but the inventory has no rule for what they report.
OTHER_PROFILE = {
    "architecture": "ELF_ABI_FLAGS_CHANGED ELF_CLASS_CHANGED ELF_ENDIANNESS_CHANGED"
    " ELF_MACHINE_CHANGED",
    "platform": "COMPAT_VERSION_CHANGED KABI_CRC_CHANGED KABI_SYMBOL_NAMESPACE_CHANGED"
    " KABI_SYMBOL_REMOVED MACHO_CPU_TYPE_CHANGED MACHO_FILETYPE_CHANGED"
    " PE_FORWARDER_CHANGED PE_MACHINE_CHANGED PE_ORDINAL_RETARGETED",
    "python-wheel": "MUSLLINUX_GLIBC_DEPENDENCY_DETECTED NUMPY_ABI_MAJOR_INCOMPATIBLE"
    " WHEEL_CLOSURE_DEPENDENCY_VIOLATION WHEEL_TAG_ARCHITECTURE_MISMATCH",
    "sycl": "SYCL_DEVICE_EXPORT_REMOVED SYCL_DEVICE_FUNCTION_ABI_CHANGED"
    " SYCL_DEVICE_GLOBAL_SIZE_CHANGED SYCL_IMAGE_TARGET_REMOVED"
    " SYCL_IMPLEMENTATION_CHANGED SYCL_KERNEL_ASPECT_REQUIRED"
    " SYCL_KERNEL_LAUNCH_SIZE_REQUIRED SYCL_OVERLOAD_SET_REMOVED"
    " SYCL_PI_ENTRYPOINT_REMOVED SYCL_PI_VERSION_CHANGED SYCL_PLUGIN_REMOVED"
    " SYCL_SPEC_CONSTANT_SIZE_CHANGED",
}
NO_RULE = {
    "compiled-value": "ENUM_MEMBER_REMOVED ENUM_MEMBER_VALUE_CHANGED"
    " SERIALIZATION_TAG_CHANGED VAR_LOST_CONST",
    "storage-protection": "VAR_BECAME_CONST",
}


def _kind_rules() -> dict[str, tuple[str, ...]]:
    table: dict[str, tuple[str, ...]] = {}
    known = {rule for step in STEPS.values() for rule in step.rules}
    for rules, kinds in _RULE_ROWS:
        ids = tuple(rules.split())
        if unknown := set(ids) - known:
            raise ValueError(f"unknown ABI rule: {sorted(unknown)}")
        for kind in kinds.split():
            if kind in table:
                raise ValueError(f"{kind} has more than one rule row")
            table[kind] = ids
    return table


KIND_RULES = _kind_rules()


def _groups(table: dict[str, str]) -> dict[str, list[str]]:
    return {reason: sorted(kinds.split()) for reason, kinds in table.items()}


def breaking_kinds() -> frozenset[str]:
    return frozenset(k for k in kind_names() if default_verdict(k) == "BREAKING")


def conflicts() -> dict[str, dict[str, list[str]]]:
    """Breaking kinds whose rules and declared consumer steps disagree."""
    step_of = {rule: name for name, step in STEPS.items() for rule in step.rules}
    found = {}
    for kind in sorted(breaking_kinds() & KIND_RULES.keys()):
        by_rule = sorted({step_of[rule] for rule in KIND_RULES[kind]})
        declared = sorted(consumer_operations(kind))
        if by_rule != declared:
            found[kind] = {"by_rule": by_rule, "declared": declared}
    return found


# What the loader or a runtime says when it refuses to start the client.
_LOADER = re.compile(
    r"undefined symbol|version `[^']*' not found"
    r"|error while loading shared libraries|runtime does not come first"
)
_LOADER_STEPS = frozenset({"load-image", "bind-symbol"})
# Kinds whose symbol stays: the loader binds it without a word, to another
# definition, so the failed step shows only in what the client computes.
_BINDS_ANOTHER = frozenset({"SYMBOL_REBOUND"})


def unexplained_failures(kinds: Iterable[str], signals: Iterable[str]) -> list[str]:
    """Observed client failures at a step none of the reported *kinds* declares.

    *signals* come from the execution oracle, which knows no kind. It separates
    only the loader's own failures from those of a client that got past the
    loader, so this can refute a declared step but never confirm which of the
    later ones failed. A loader warning on an otherwise unchanged run is not a
    failed step. A report without breaking kinds declares nothing and is
    the verdict's business.
    """
    kinds = frozenset(kinds)
    steps = {step for kind in kinds for step in consumer_operations(kind)}
    if not steps:
        return []
    past_loader = steps if kinds & _BINDS_ANOTHER else steps - _LOADER_STEPS
    return [
        signal
        for signal in signals
        if signal.startswith("run ")
        and ": loader diagnostics" not in signal
        and not (steps & _LOADER_STEPS if _LOADER.search(signal) else past_loader)
    ]


def matrix() -> dict[str, dict[str, dict[str, list[str]]]]:
    """step -> rule -> the kinds that can report it, breaking ones apart."""
    catalog = set(kind_names())
    breaking = breaking_kinds()
    return {
        name: {
            rule: {
                "breaking": sorted(
                    k for k in catalog & breaking if rule in KIND_RULES.get(k, ())
                ),
                "other": sorted(
                    k for k in catalog - breaking if rule in KIND_RULES.get(k, ())
                ),
            }
            for rule in step.rules
        }
        for name, step in STEPS.items()
    }


def mapping() -> dict[str, object]:
    """Keep both sides of the join visible when the checker catalog changes."""
    catalog = set(kind_names())
    rows = matrix()
    placed = {
        k
        for table in (OTHER_PROFILE, NO_RULE)
        for v in table.values()
        for k in v.split()
    }
    return {
        "candidate_operations": {
            kind: names
            for kind in sorted(KIND_RULES.keys() & catalog)
            if (
                names := [
                    name
                    for name, op in OPERATIONS.items()
                    if set(op.linux_ids) & set(KIND_RULES[kind])
                ]
            )
        },
        "steps": rows,
        "rules_without_kind": sorted(
            rule
            for step in rows.values()
            for rule, kinds in step.items()
            if not kinds["breaking"] and not kinds["other"]
        ),
        "rules_without_breaking_kind": sorted(
            rule
            for step in rows.values()
            for rule, kinds in step.items()
            if not kinds["breaking"]
        ),
        "steps_without_rule": sorted(n for n, step in STEPS.items() if not step.rules),
        "breaking_kinds_without_rule": _groups(NO_RULE),
        "breaking_kinds_of_other_profiles": _groups(OTHER_PROFILE),
        "conflicts": conflicts(),
        "missing_kinds": sorted((KIND_RULES.keys() | placed) - catalog),
        "unclassified": sorted(catalog - KIND_RULES.keys() - placed),
    }
