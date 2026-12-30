# SPDX-License-Identifier: Apache-2.0
"""Fixed diagnostic obligations for the Linux x86-64 B+H audit.

The inventory stays independent of run order and host capabilities. Each
entry requires a specific finding on the named subject, in addition to the
operator's independent expectation and consumer reconciliation.
"""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.checkers.kind_catalog import default_verdict, observable_at
from abiforge.coverage import in_scope, scope_buckets
from abiforge.model.config import Config
from abiforge.model.exact import Bytes, ExactRow, FindingAssertion, FindingScope
from abiforge.model.expect import kind_observable
from abiforge.model.finding import Finding


@dataclass(frozen=True)
class Target:
    seed: str
    edit: str
    symbol: str


# One witness per obligation. A witness may discharge several obligations.
REGISTRY = {
    "ARRAY_COOKIE_CHANGED": Target("cxx_names", "array_delete_takes_size", "NmCk"),
    "ABI_TAG_CHANGED": Target("cxx_more", "abi_tag_added", "_Z4tagfi"),
    "ATOMIC_QUALIFIER_CHANGED": Target("c_elf", "field_became_atomic", "flags"),
    "BASE_CLASS_OFFSET_CHANGED": Target("cxx_more", "bases_reordered", "MI"),
    "BASE_CLASS_POSITION_CHANGED": Target("cxx_more", "bases_reordered", "MI"),
    "BASE_CLASS_VIRTUAL_CHANGED": Target("cxx_more", "base_became_virtual", "VD"),
    "BIT_INT_WIDTH_CHANGED": Target("c_elf", "field_became_bit_int", "flags"),
    "CALLING_CONVENTION_CHANGED": Target("c_elf", "func_became_ms_abi", "msf"),
    "CHAR8T_MIGRATION": Target("cxx_alt", "char_param_became_char8", "count_chars"),
    "CPO_KIND_CHANGED": Target(
        "cxx_more", "function_became_customization_object", "kc::kc_swap"
    ),
    "OPAQUE_INVARIANT_BROKEN": Target("cxx_more", "opaque_record_defined", "KOC"),
    "DEFAULT_TEMPLATE_ARG_CHANGED": Target(
        "cxx_more", "exported_instantiation_default_changed", "_Z4kdtaIiiET0_T_"
    ),
    "ENUM_MEMBER_REMOVED": Target(
        "c_core", "enum_replace_member_with_aliases", "color::BLUE"
    ),
    "ENUM_UNDERLYING_SIGNEDNESS_CHANGED": Target(
        "cxx_names", "scoped_enum_became_unsigned", "NmSg"
    ),
    "ENUM_MEMBER_VALUE_CHANGED": Target("c_core", "enum_change_value", "color::BLUE"),
    "FIELD_BITFIELD_CHANGED": Target("c_elf", "field_became_bitfield", "flags"),
    "FUNC_CV_CHANGED": Target("cxx_classes", "method_const_drop", "_ZNK5Shape4areaEv"),
    "FUNC_DELETED": Target("cxx_more", "method_deleted", "_ZN4Calc1nEi"),
    "FUNC_DELETED_ELF_FALLBACK": Target(
        "cxx_more", "declared_function_export_became_c_namesake", "_Z8kdl_gonei"
    ),
    "FUNC_LANGUAGE_LINKAGE_CHANGED": Target(
        "cxx_more", "extern_c_linkage_removed", "cfun"
    ),
    "FUNC_PARAMS_CHANGED": Target("c_core", "func_param_type_change", "add_ints"),
    "FUNC_PURE_VIRTUAL_ADDED": Target(
        "cxx_more", "method_became_pure_virtual", "_ZN5Plain3getEv"
    ),
    "FUNC_REF_QUAL_CHANGED": Target("cxx_more", "method_ref_qualified", "_ZN4Calc1rEv"),
    "FUNC_REMOVED": Target("c_core", "func_remove", "get_count"),
    "FUNC_RETURN_CHANGED": Target("c_core", "func_return_type_change", "get_count"),
    "FUNC_STATIC_CHANGED": Target("cxx_more", "method_became_static", "_ZN4Calc1mEi"),
    "FUNC_VARIADIC_ADDED": Target("c_elf", "func_became_variadic", "vsum"),
    "FUNC_VARIADIC_REMOVED": Target("c_elf", "func_lost_variadic", "vfmt"),
    "FUNC_VIRTUAL_ADDED": Target("cxx_more", "vptr_introduced", "_ZN5Plain3getEv"),
    "FUNC_VIRTUAL_BECAME_PURE": Target(
        "cxx_classes", "virtual_become_pure", "_ZNK5Shape4kindEv"
    ),
    "FUNC_VIRTUAL_REMOVED": Target(
        "cxx_classes", "virtual_remove", "_ZNK5Shape4kindEv"
    ),
    "FUNC_VISIBILITY_CHANGED": Target(
        "cxx_more", "declared_function_lost_definition", "_Z8kdl_gonei"
    ),
    "GLIBCXX_DUAL_ABI_CHANGED": Target(
        "cxx_stdlib", "rebuild_cxx11_abi_off", "<glibcxx-dual-abi>"
    ),
    "HANDLE_TYPE_CHANGED": Target("cxx_more", "handle_typedef_retargeted", "khandle"),
    "IMPORTED_SYMBOL_UNPROVIDED": Target(
        "c_elf", "import_left_unprovided", "kdep_missing"
    ),
    "INLINE_BODY_REFERENCES_RENAMED_MEMBER": Target(
        "cxx_more", "pimpl_member_renamed_under_inline_body", "KW"
    ),
    "INLINE_NAMESPACE_MOVED": Target(
        "cxx_more", "inline_namespace_bumped", "__inline_namespace_move"
    ),
    "INLINE_NAMESPACE_VERSION_BUMPED": Target(
        "cxx_more", "inline_namespace_version_bumped", "kv::v2::kv_f(int)"
    ),
    "INSTANTIATION_MISSING_FROM_BINARY": Target(
        "cxx_more", "explicit_instantiation_dropped", "_Z6ktwiceIdET_S0_"
    ),
    "INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API": Target(
        "cxx_alt", "internal_template_instance_dropped", "float lib::__detail::walk"
    ),
    "INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API": Target(
        "cxx_alt", "internal_type_grew", "Impl"
    ),
    "PARAM_POINTER_LEVEL_CHANGED": Target(
        "c_elf", "param_pointer_level_changed", "pread_int"
    ),
    "RETURN_POINTER_LEVEL_CHANGED": Target(
        "c_elf", "return_pointer_level_changed", "pref"
    ),
    "RTTI_INHERITANCE_CHANGED": Target("cxx_more", "base_became_virtual", "_ZTI2VD"),
    "SECONDARY_VTABLE_GROUP_CHANGED": Target(
        "cxx_more", "secondary_base_became_polymorphic", "KSD"
    ),
    "SERIALIZATION_TAG_CHANGED": Target(
        "c_elf", "serialization_tag_swapped", "widget_tag_id::WIDGET_A"
    ),
    "STRUCT_PACKING_CHANGED": Target("c_elf", "record_became_packed", "ctx"),
    "STRUCT_RETURN_CONVENTION_CHANGED": Target(
        "c_elf_alt", "returned_struct_grew_past_registers", "pair2"
    ),
    "SYMBOL_MOVED_VERSION_NODE": Target("c_elf", "symbol_moved_version_node", "wget"),
    "SYMBOL_REBOUND": Target("c_common", "c_asm_labels_swapped", "cm_c_asm_labels_one"),
    "SYMBOL_RENAMED_BATCH": Target(
        "c_elf", "symbols_prefixed_batch", "batch_rename:mylib_*"
    ),
    "SYMBOL_SIZE_CHANGED": Target("c_elf", "object_array_grew", "g_tab"),
    "SYMBOL_SIZE_CHANGED_CONST_OBJECT": Target(
        "c_elf", "const_string_object_grew", "banner"
    ),
    "SYMBOL_SIZE_CHANGED_INTERNAL": Target(
        "c_elf", "internal_table_grown", "_lib_table"
    ),
    "SYMBOL_TYPE_CHANGED": Target("c_elf", "object_became_tls", "g_obj"),
    "SYMBOL_VERSION_DEFINED_REMOVED": Target(
        "c_elf_alt", "empty_version_node_dropped", "LIBEDIT_1.1"
    ),
    "SYMBOL_VERSION_NODE_REMOVED": Target(
        "c_elf", "version_script_dropped", "LIBEDIT_1.0"
    ),
    "TEMPLATE_PARAM_TYPE_CHANGED": Target(
        "cxx_more", "template_param_argument_changed", "kpb_take"
    ),
    "TEMPLATE_RETURN_TYPE_CHANGED": Target(
        "cxx_more", "template_return_argument_changed", "_Z7kbx_getv"
    ),
    "TLS_CONSTANT_INITIALIZATION_LOST": Target(
        "cxx_names", "constinit_lost_for_dynamic_initializer", "nm_tls"
    ),
    "TLS_VAR_SIZE_CHANGED": Target("c_elf", "tls_object_grew", "t_slot"),
    "TRIVIALLY_COPYABLE_LOST": Target(
        "cxx_more", "record_lost_trivially_copyable", "LTC"
    ),
    "TYPEDEF_BASE_CHANGED": Target("c_core", "typedef_retarget", "handle_t"),
    "TYPE_ALIGNMENT_CHANGED": Target(
        "c_layout", "union_member_raises_alignment", "Envelope_ualign_add"
    ),
    "TYPE_BASE_CHANGED": Target("cxx_classes", "base_class_add", "Shape"),
    "TYPE_FIELD_ADDED": Target("cxx_more", "polymorphic_record_gained_storage", "KSA"),
    "TYPE_FIELD_OFFSET_CHANGED": Target(
        "cxx_linux_map", "pressure_payload_reordered", "Reals"
    ),
    "TYPE_FIELD_REMOVED": Target("c_core", "struct_remove_trailing_field", "rec"),
    "TYPE_FIELD_TYPE_CHANGED": Target("c_core", "struct_field_widen", "point"),
    "TYPE_KIND_CHANGED": Target("c_elf", "struct_became_union", "ctx"),
    "TYPE_SIZE_CHANGED": Target("cxx_linux_map", "array_element_stride_grew", "Item"),
    "TYPE_VISIBILITY_CHANGED": Target("cxx_more", "class_visibility_hidden", "KTV"),
    "TYPE_VTABLE_CHANGED": Target("cxx_classes", "virtual_reorder", "Shape"),
    "UNION_FIELD_REMOVED": Target("c_elf", "union_member_removed", "num"),
    "UNION_FIELD_TYPE_CHANGED": Target("c_elf", "union_member_retyped", "num"),
    "VALUE_ABI_TRAIT_CHANGED": Target(
        "cxx_alt", "by_value_struct_became_nontrivial", "_Z6tv_get2Tv"
    ),
    "VAR_ALIGNMENT_CHANGED": Target("c_elf", "var_alignment_raised", "g_al"),
    "VAR_BECAME_CONST": Target("c_elf", "object_became_const", "g_obj"),
    "VAR_LOST_CONST": Target("c_elf", "object_lost_const", "g_k"),
    "VAR_REMOVED": Target("c_elf", "object_removed", "g_k"),
    "VAR_TYPE_CHANGED": Target("c_core", "var_type_change", "g_counter"),
    "VIRTUAL_BASE_OFFSET_CHANGED": Target("cxx_more", "virtual_bases_reordered", "KVD"),
    "VPTR_INTRODUCED": Target("cxx_more", "vptr_introduced", "Plain"),
    "VTABLE_SLOT_COUNT_CHANGED": Target("cxx_more", "pure_virtual_added", "_ZTV4Base"),
    "VTABLE_THUNK_OFFSET_CHANGED": Target(
        "cxx_more", "primary_base_grew", "_ZN2MI2f2Ev"
    ),
    "VTABLE_THUNK_SET_CHANGED": Target("cxx_more", "base_became_virtual", "_ZN2VDD0Ev"),
    "VTT_ENTRY_TARGET_CHANGED": Target(
        "cxx_more", "diamond_construction_tables_reordered", "_ZTT9KVDiamond"
    ),
    "VTT_SLOT_COUNT_CHANGED": Target("cxx_more", "vtt_grew", "_ZTT3VB2"),
}


# Standalone pairs supplement the operators. In particular, ELF-only
# attribution is exercised with *both* public headers still present.
NATIVE = {
    "ELF_CLASS_CHANGED": Target("elf", "x32", "ELF_HEADER"),
    "ELF_MACHINE_CHANGED": Target("elf", "i386", "ELF_HEADER"),
    "EXPORTED_OBJECT_ALIAS_CHANGED": Target("elf", "alias", "mirror"),
    "FUNC_REMOVED_ELF_ONLY": Target("elf", "unlisted", "unseen"),
    "VAR_REMOVED_ELF_ONLY": Target("elf", "unlisted", "storage"),
    "LONG_DOUBLE_ABI_CHANGED": Target("elf", "precision", "_Z4halfe"),
    "SANITIZER_RUNTIME_REQUIRED": Target("elf", "asan", "DT_NEEDED"),
    "SYSV_RETURN_STATE_VIOLATED": Target("elf", "return-state", "api"),
}


@dataclass(frozen=True)
class Alternative:
    """A related observable fact. Never credit this to the requested kind."""

    target: Target
    kind: str
    reason: str


# Keep the original denominator even when the active detector uses a different
# vocabulary. The requirements below apply to these witnesses only.
_ALTERNATIVES = {
    "VIRTUAL_METHOD_ADDED": Alternative(
        Target("elf", "slot", "Widget"),
        "TYPE_VTABLE_CHANGED",
        "The virtual addition fallback defers to an evidenced vtable transition.",
    ),
    **{
        "STRUCT_" + suffix: Alternative(
            REGISTRY[
                "TYPE_FIELD_REMOVED"
                if suffix == "FIELD_REMOVED"
                else "TYPE_FIELD_TYPE_CHANGED"
            ],
            "TYPE_" + suffix,
            "The STRUCT detector consumes debug layouts. These field edits use header layouts.",
        )
        for suffix in (
            "FIELD_REMOVED",
            "FIELD_OFFSET_CHANGED",
            "ALIGNMENT_CHANGED",
            "SIZE_CHANGED",
            "FIELD_TYPE_CHANGED",
        )
    },
}


def alternatives(backend: str) -> dict[str, Alternative]:
    if backend not in {"castxml", "clang"}:
        raise ValueError(f"unsupported header backend: {backend}")
    # This audit runs with Clang available for the CastXML semantics join.
    # A missing export alone cannot satisfy an explicit deletion witness.
    return dict(_ALTERNATIVES)


def targets() -> dict[str, Target]:
    return {
        **REGISTRY,
        **NATIVE,
        **{k: v.target for k, v in _ALTERNATIVES.items()},
        # Require the actual pair here. The general operator also runs on
        # other platforms and profiles where names alone may be all we have.
        "FUNC_LIKELY_RENAMED": Target("c_elf", "symbols_prefixed_batch", "r_run"),
    }


def audited_kinds() -> frozenset[str]:
    """The kinds this audit accounts for: the corpus scope without SYCL, plus
    the alternatives' own kinds, whose witnesses stay in the denominator even
    where a sibling kind is the one reported."""
    sycl = frozenset(scope_buckets()["sycl"])
    return (in_scope() - sycl) | _ALTERNATIVES.keys()


#: Not a break by default, kept for the client whose rebuild picks another
#: overload once the type is complete (``client_controls.OPAQUE``).
_CLIENT_WITNESSES = frozenset({"OPAQUE_INVARIANT_BROKEN"})


def check_inventory(c: Config, cxx: Config) -> None:
    """Reject taxonomy drift in either direction, including a renamed kind."""
    live = {
        kind
        for kind in audited_kinds()
        if (default_verdict(kind) == "BREAKING" or kind in _CLIENT_WITNESSES)
        and observable_at(kind)
        and (kind_observable(kind, c) or kind_observable(kind, cxx))
    }
    planned = targets().keys()
    if live != planned:
        raise ValueError(
            f"L2 checklist drift: missing {sorted(live - planned)}, stale {sorted(planned - live)}"
        )


@dataclass(frozen=True)
class Observation:
    verdict: str
    findings: tuple[Finding, ...]

    @property
    def identities(self) -> frozenset[tuple[str, str]]:
        return frozenset((f.kind, f.symbol) for f in self.findings)


def _proofs(backend: str) -> dict[str, ExactRow]:
    """Expected public facts for the original eight residual obligations.

    Use the source edit and x86-64 ABI as oracle. Bytes converts the expected
    public layout to the bit counts supplied by the header detectors.
    """
    wide = "long long int" if backend == "castxml" else "long long"
    return {
        "STRUCT_SIZE_CHANGED": ExactRow(
            "TYPE_SIZE_CHANGED", "point", old=Bytes(8), new=Bytes(16)
        ),
        "STRUCT_ALIGNMENT_CHANGED": ExactRow(
            "TYPE_ALIGNMENT_CHANGED", "point", old=Bytes(4), new=Bytes(8)
        ),
        "STRUCT_FIELD_OFFSET_CHANGED": ExactRow(
            "TYPE_FIELD_OFFSET_CHANGED", "point", "y", Bytes(4), Bytes(8)
        ),
        "STRUCT_FIELD_TYPE_CHANGED": ExactRow(
            "TYPE_FIELD_TYPE_CHANGED", "point", "x", "int", wide
        ),
        "STRUCT_FIELD_REMOVED": ExactRow("TYPE_FIELD_REMOVED", "rec", "tag"),
        "VIRTUAL_METHOD_ADDED": ExactRow(
            "TYPE_VTABLE_CHANGED",
            "Widget",
            old="_ZN6Widget4readEv",
            new="_ZN6Widget4moreEv, _ZN6Widget4readEv",
        ),
        "FUNC_LIKELY_RENAMED": ExactRow(
            "FUNC_LIKELY_RENAMED", "r_run", old="r_run", new="mylib_r_run"
        ),
    }


def _check_proof(
    kind: str, expected: ExactRow, positive: Observation, control: Observation
) -> str:
    scope = FindingScope(frozenset({expected.kind}), frozenset({expected.entity}))
    result = FindingAssertion(scope, (expected,)).judge(positive.findings)
    if result.status != "pass":
        return ", ".join(result.problems) or result.why
    if any(f.impact != "BREAKING" for f in positive.findings if scope.covers(f)):
        return f"{expected.kind} itself must be BREAKING"
    if kind != expected.kind and any(f.kind == kind for f in positive.findings):
        return f"unexpected second diagnosis {kind}"
    if kind == "FUNC_LIKELY_RENAMED":
        required = {("FUNC_REMOVED", "r_run"), ("FUNC_ADDED", "mylib_r_run")}
        if not required <= positive.identities or required & control.identities:
            return "rename requires withdrawal and replacement of the named export"
    if kind == "VIRTUAL_METHOD_ADDED":
        slot = ExactRow("VTABLE_SLOT_COUNT_CHANGED", "_ZTV6Widget", old="24", new="32")
        extent = FindingScope(frozenset({slot.kind}), frozenset({slot.entity}))
        if FindingAssertion(extent, (slot,)).judge(positive.findings).status != "pass":
            return "missing 24 to 32 byte vtable transition"
        added = ("FUNC_ADDED", "_ZN6Widget4moreEv")
        if added not in positive.identities or added in control.identities:
            return "missing or spurious Widget::more export"
    return ""


#: Kinds with a BREAKING default whose witness breaks no compiled client.
_MILDER: dict[str, set[str]] = {
    # A version definition with no user.
    "SYMBOL_VERSION_DEFINED_REMOVED": {"COMPATIBLE_WITH_RISK", "COMPATIBLE"},
    # The handle stays one pointer; only a rebuild sees the other type.
    "HANDLE_TYPE_CHANGED": {"API_BREAK"},
    # The definition is shown for the first time, so no client laid it out.
    "OPAQUE_INVARIANT_BROKEN": {"COMPATIBLE_WITH_RISK"},
}


def assess(
    kind: str, backend: str, positive: Observation, control: Observation
) -> tuple[str, str]:
    """Credit only the designated subject, with a clean compatible control."""
    target = targets()[kind]
    other = alternatives(backend).get(kind)
    if control.verdict not in {
        "NO_CHANGE",
        "COMPATIBLE",
        "COMPATIBLE_WITH_RISK",
    } or any(
        k == kind or (other and k == other.kind) or default_verdict(k) == "BREAKING"
        for k, _ in control.identities
    ):
        return "failed", "compatible control raised a blocking or targeted finding"
    verdicts = _MILDER.get(kind, {"BREAKING"})
    if positive.verdict not in verdicts:
        return "failed", f"unexpected verdict {positive.verdict}"
    expected = _proofs(backend).get(kind)
    if expected:
        problem = _check_proof(kind, expected, positive, control)
        if problem:
            return "failed", problem
    if (kind, target.symbol) in positive.identities:
        if kind == "IMPORTED_SYMBOL_UNPROVIDED":
            return (
                "dependency-closure",
                "Also requires the complete DT_NEEDED closure (--follow-deps).",
            )
        return "matched", ""
    if other and (other.kind, target.symbol) in positive.identities:
        return "alternative", other.reason
    return "failed", f"missing {kind} on {target.symbol}"
