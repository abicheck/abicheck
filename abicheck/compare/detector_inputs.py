# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The depth-projectable snapshot facts each detector and rule reads.

H2a guards against losing detector inputs during depth projection. For
example, dropping surface_graph at header depth suppressed the
TemplateInstanceAbsence rule and caused spurious removal reports.

Each detector or rule declares the facts that DEPTH_CLEARABLE_FACTS
allows a projection to clear.

* ``requires`` -- the fact is the detector's subject. When a projection
  cleared it (``AbiSnapshot.projection_unavailable``), the registry records
  the detector ``not_evaluated`` with ``"disabled: <fact> not available at
  depth <d>"`` instead of running it on emptied input.
* ``tolerates`` -- ``{fact: why its absence is safe}``: the detector reads it
  as optional enrichment and degrades without inventing a finding.

Facts no rung clears (``elf``, ``platform``, ``declarations.functions``, ...)
are deliberately not listed. ``tests/test_depth_detector_input_contract.py``
checks the table both ways: against every rung's clearable set, and against
an AST scan of the attribute reads each detector's code actually makes, so a
declaration cannot rot silently.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class DetectorInputs:
    """The depth-projectable facts one detector or rule reads."""

    requires: frozenset[str] = frozenset()
    tolerates: Mapping[str, str] = field(default_factory=dict)

    @property
    def reads(self) -> frozenset[str]:
        return self.requires | frozenset(self.tolerates)


_NONE = DetectorInputs()

_CANONICAL = (
    "optional canonical occurrences: None falls back to the declaration "
    "store, exactly as for any snapshot no normalizer ran on"
)
_RESOLVED_SLOTS = (
    "a slot no producer resolved is judged by its written spelling, as before"
)
_FROM_HEADERS = (
    "a provenance flag the binary projection sets to the projected view's "
    "own truth (no header evidence), not an emptied input"
)
_OWNERS = "whose header declares an alias; without it the presence finding stays"
_LOOKUP = (
    "auxiliary type/typedef lookups enriching symbol checks; where binary "
    "clears them it also erases the signatures they enrich (elf_only_mode), "
    "so nothing is compared against the emptied tables"
)
_OFFERED = (
    "only proves that a missing special member is still offered implicitly; "
    "the binary projection clears it together with the header declarations "
    "whose disappearance it explains"
)
_CONSTANTS = (
    "only says whether an unexported object is a constant each client defines, "
    "to join its two linkages; the binary projection clears it together with "
    "the header evidence that admits such an object to the comparison"
)
_REEXPORTS = (
    "names a scope re-exports, so a type that kept its old name is compared "
    "and not read as removed; at binary the types it would pair are cleared too"
)
_GRAPH = (
    "TemplateInstanceAbsence: the L2 declaration-node role survives below "
    "source as header_declaration_ids (H2a); the L5 instantiation origins "
    "(_graph_origins) are legitimately absent below source, and the rule "
    "then falls back to the castxml class-head reading"
)
_TEMPLATE_GRAPH = (
    "tells a specialization of a dependency's template the headers only name "
    "from an opaque one (graph_defined_templates); without the graph below "
    "source it stays opaque, as before the graph recorded definitions"
)
_TEMPLATE_DEFINED = (
    "tells a specialization the headers only name from an opaque one; it is "
    "cleared together with the records it qualifies"
)
_SOURCE_NAMES = (
    "the header source-name tables only add proof: that a template is still "
    "declared or keeps its instances, that an alias is a template, or that a "
    "namespace alias still names an unexported function; without "
    "them every removal stays reported"
)
_NAMES_AND_REEXPORTS = f"{_REEXPORTS}; {_SOURCE_NAMES}"
_ALL_NAMES = f"{_OFFERED}; {_NAMES_AND_REEXPORTS}"
_TEMPLATE_FACTS = {
    "class_template_defined": _TEMPLATE_DEFINED,
    "surface_graph": _TEMPLATE_GRAPH,
}
_ALL_TEMPLATE_FACTS = {"cxx_source_names": _ALL_NAMES, **_TEMPLATE_FACTS}
_BUILD_MODE = (
    "re-derived from the always-present mangled symbols when the recorded "
    "L3 build mode is absent (_effective_build_mode)"
)
_DWARF_SCOPE = (
    "only scopes the raw DWARF layout pool; the binary projection pre-scopes "
    "that pool to the joint public scope before clearing these "
    "(_public_dwarf_scope), so the fallback cannot widen it"
)

#: Registry name -> the depth-projectable facts that detector reads. Every
#: registered detector has an entry, ``_NONE`` when it reads none.
DETECTOR_INPUTS: dict[str, DetectorInputs] = {
    "abi_tag": _NONE,
    "atomic_qualifier": DetectorInputs(
        tolerates={
            "declarations.types": _LOOKUP,
        },
    ),
    "bit_int_width": DetectorInputs(
        tolerates={
            "declarations.types": _LOOKUP,
        },
    ),
    "header_char_signedness": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
        },
    ),
    "char8t_migration": DetectorInputs(
        tolerates={
            "declarations.types": _LOOKUP,
        },
    ),
    "integer_model": _NONE,
    "elf_layout": DetectorInputs(
        tolerates={
            "from_headers": _FROM_HEADERS,
            "cxx_source_names": _OFFERED,
            "declarations.types": "only lowers the grade of a virtual table growth of a class that is final; without the records the growth keeps its break",
        }
    ),
    "elf_vtt_entries": _NONE,
    "fingerprint_renames": _NONE,
    "functions": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "cxx_template_defaults": "a constructor template only withdraws an aggregate-initialization finding",
            "class_template_defined": _TEMPLATE_DEFINED,
            "canonical_ir": _CANONICAL,
            "declarations.enums": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
            "surface_graph": _GRAPH,
        },
    ),
    "ctor_overload_ambiguity": DetectorInputs(
        tolerates={
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
        },
    ),
    "variables": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "cxx_source_names": _SOURCE_NAMES,
            "class_template_defined": _TEMPLATE_DEFINED,
            "declarations.typedefs": _LOOKUP,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "surface_graph": _GRAPH,
        },
    ),
    "param_defaults": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "param_renames": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "pointer_levels": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.types": _LOOKUP,
        },
    ),
    "access_levels": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
        },
    ),
    "anon_fields": DetectorInputs(
        requires=frozenset(["declarations.types"]),
    ),
    "symbol_renames": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.enums": _LOOKUP,
            **_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "param_restrict": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "param_pointee_qualifier": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "func_return_pointee_qualifier": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "func_deprecated": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
        },
    ),
    "func_override_specifier": DetectorInputs(
        tolerates={
            **_ALL_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "layout_build_config": DetectorInputs(
        tolerates={
            "from_headers": "the detector is silent without header-derived layout "
            "on both sides, so a cleared flag yields no finding",
            "declarations.types": "cleared only with from_headers, which already "
            "silences the detector",
            "declarations.enums": "cleared only with from_headers, which already "
            "silences the detector",
            "declarations.typedefs": _LOOKUP,
            "resolved_slot_types": _RESOLVED_SLOTS,
        },
    ),
    "func_final_specifier": DetectorInputs(
        tolerates={
            **_ALL_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
        },
    ),
    "replaced_declarations": DetectorInputs(
        tolerates={
            "cxx_source_names": "names the inline namespaces a caller does not "
            "write; without them a function that moved into one is not paired",
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "var_deprecated": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "declarations.typedefs": _LOOKUP,
            "canonical_ir": _CANONICAL,
        },
    ),
    "param_va_list": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "canonical_ir": _CANONICAL,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "constants": DetectorInputs(
        requires=frozenset(["declarations.constants"]),
        tolerates={
            "canonical_ir": _CANONICAL,
            "declarations.constant_entity_ids": _LOOKUP,
            "declarations.enums": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "var_access": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "declarations.typedefs": _LOOKUP,
            "canonical_ir": _CANONICAL,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "kabi": _NONE,
    "layout_descriptor": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "from_headers": _FROM_HEADERS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "surface_graph": _TEMPLATE_GRAPH,
            "cxx_source_names": _LOOKUP,
            "class_template_defined": _TEMPLATE_DEFINED,
        },
    ),
    "dwarf_layout_coherence": _NONE,
    "long_double": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
        },
    ),
    "template_inner_types": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            **_ALL_TEMPLATE_FACTS,
        },
    ),
    "visibility_leak": _NONE,
    "elf": DetectorInputs(
        tolerates={
            "from_headers": _FROM_HEADERS,
        },
    ),
    # Class facts enable covariant slot checks. Exports and imports stand alone.
    "pe": DetectorInputs(tolerates={"declarations.types": _LOOKUP}),
    "macho": DetectorInputs(tolerates={"declarations.types": _LOOKUP}),
    "tls_checks": _NONE,
    "protected_visibility": _NONE,
    "symbol_version_alias": _NONE,
    "glibcxx_dual_abi": _NONE,
    "runtime_needed_unresolved": _NONE,
    "runtime_requirements": _NONE,
    "imported_symbols_unprovided": _NONE,
    "glibcxx_dual_abi_selection": DetectorInputs(
        tolerates={
            "contract": (
                "one source of a side's dual-ABI selection (the header "
                "parse's macro_ops); cleared, the side falls back to its "
                "producer flag or mangled-name inference, or has no "
                "selection, and no flip is claimed for it"
            ),
            "build_mode": (
                "the DW_AT_producer -D selection source; cleared, the side "
                "falls back to what its names spell, or has no selection, and "
                "no flip is claimed for it"
            ),
            "declarations.types": (
                "debug-info record names are one selection source and public "
                "records holding a changed type enrich a known flip; cleared, "
                "the selection falls back to the exported names and only "
                "re-mangled exports prove the break"
            ),
        },
    ),
    "inline_namespace": DetectorInputs(
        tolerates={
            "cxx_source_names": "names the inline namespaces; without it two "
            "versioned symbols have to agree",
        },
    ),
    "vtable_identity": _NONE,
    "abi_surface": _NONE,
    "dwarf": DetectorInputs(
        tolerates={
            "class_template_defined": _DWARF_SCOPE,
            "declarations.enums": _DWARF_SCOPE,
            "declarations.typedefs": _DWARF_SCOPE,
            "declarations.typedefs_qualified": _DWARF_SCOPE,
            "declarations.types": _DWARF_SCOPE,
            "from_headers": _FROM_HEADERS,
            "resolved_slot_types": _RESOLVED_SLOTS,
        },
    ),
    "elf_deleted_fallback": _NONE,
    "python_ext": _NONE,
    "python_api": DetectorInputs(
        requires=frozenset(["python_api"]),
    ),
    "stdlib_impl": DetectorInputs(
        tolerates={
            "build_mode": _BUILD_MODE,
            "declarations.typedefs": _LOOKUP,
            "declarations.types": _LOOKUP,
        },
    ),
    "standalone_spirv": _NONE,
    "llvm_bitcode": _NONE,
    "fortran_module": _NONE,
    "sycl": _NONE,
    "time64_abi": DetectorInputs(
        tolerates={
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
        },
    ),
    "var_values": DetectorInputs(
        tolerates={
            "declarations.constants": _CONSTANTS,
            "from_headers": _FROM_HEADERS,
        }
    ),
    "type_kind_changes": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "reserved_fields": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "const_overloads": _NONE,
    "enum_renames": DetectorInputs(
        requires=frozenset(["declarations.enums"]),
    ),
    "field_qualifiers": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "field_default_initializer": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "field_deprecated": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "type_deprecated": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "enum_deprecated": DetectorInputs(
        requires=frozenset(["declarations.enums"]),
    ),
    "field_renames": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
        },
    ),
    "types": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "class_template_defined": _TEMPLATE_DEFINED,
            "class_template_min_args": _TEMPLATE_DEFINED,
            "castxml_source_contracts": "template pattern inventories are compared only when both XML dialects report definitions",
            "canonical_ir": _CANONICAL,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "surface_graph": _GRAPH,
            "resolved_slot_types": _RESOLVED_SLOTS,
        },
    ),
    "overload_additions": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "cxx_template_defaults": "only reads a template argument equal to its default as left out",
            "declarations.enums": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
        },
    ),
    "enums": DetectorInputs(
        requires=frozenset(["declarations.enums"]),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            "declarations.typedefs_qualified": _LOOKUP,
            "build_source": "optional graph evidence for public inline enum arguments",
            "canonical_ir": _CANONICAL,
            "declarations.typedefs": _LOOKUP,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "resolved_slot_types": _OWNERS,
        },
    ),
    "method_qualifiers": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            **_ALL_TEMPLATE_FACTS,
        },
    ),
    "unions": DetectorInputs(
        requires=frozenset(["declarations.types"]),
        tolerates={
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "resolved_slot_types": _RESOLVED_SLOTS,
        },
    ),
    "typedefs": DetectorInputs(
        requires=frozenset(["declarations.typedefs"]),
        tolerates={
            "canonical_ir": _CANONICAL,
            "declarations.enums": _LOOKUP,
            "declarations.typedef_entity_ids": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "resolved_slot_types": _OWNERS,
        },
    ),
    "unnamed_types": _NONE,
    "vtable_layout": DetectorInputs(
        requires=frozenset(["declarations.types"]),
    ),
    "advanced_dwarf": _NONE,
    "undeclared_exports": DetectorInputs(
        tolerates={
            "cxx_source_names": _SOURCE_NAMES,
            "declarations.types": _LOOKUP,
        },
    ),
    "overload_ambiguity": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.types": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    # The ISA target is read from the producer string only: a rung that clears
    # build_mode leaves no target to compare, so the detector must report that
    # as disabled rather than read the absence as "same target".
    "target_isa": DetectorInputs(requires=frozenset({"build_mode"})),
    # The clang header backend's concept table is the detector's subject.
    "public_header_files": DetectorInputs(
        requires=frozenset({"public_macro_constants"}),
    ),
    "public_macro_constants": DetectorInputs(
        requires=frozenset({"public_macro_constants"}),
    ),
    "public_macro_enumerators": DetectorInputs(
        requires=frozenset({"public_macro_constants"}),
        tolerates={
            "declarations.enums": "names the enumerator a macro replaces; the "
            "macro inventory is required on its own",
        },
    ),
    "public_macro_declarations": DetectorInputs(
        requires=frozenset({"public_macro_constants"}),
        tolerates={
            f"declarations.{part}": "names what a client writes like a macro; the "
            "macro inventory is required on its own"
            for part in ("constants", "enums", "typedefs", "types")
        },
    ),
    "castxml_source_contracts": DetectorInputs(
        requires=frozenset({"castxml_source_contracts"}),
        tolerates={
            "cxx_source_names": _REEXPORTS,
            **_TEMPLATE_FACTS,
            "cxx_concept_constraints": "written constraints cover subjects missing a structural observation",
            "declarations.types": _LOOKUP,
        },
    ),
    "value_passing": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _ALL_NAMES,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            **_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
        },
    ),
    "type_identities": DetectorInputs(
        tolerates={
            "cxx_source_names": _ALL_NAMES,
            "declarations.constants": _CONSTANTS,
            **_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedef_entity_ids": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "from_headers": _FROM_HEADERS,
            "resolved_slot_types": _RESOLVED_SLOTS,
            "cxx_template_defaults": (
                "without both tables a template-id keeps the text its declaration "
                "has, as before a changed default was written out"
            ),
        },
    ),
    "result_const": DetectorInputs(
        tolerates={
            "declarations.enums": _LOOKUP,
            "cxx_source_names": _REEXPORTS,
            **_TEMPLATE_FACTS,
            "declarations.types": _LOOKUP,
            "declarations.typedefs": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "from_headers": _FROM_HEADERS,
        },
    ),
    "concept_constraints": DetectorInputs(
        requires=frozenset({"cxx_concept_constraints"})
    ),
    "deduction_guides": DetectorInputs(requires=frozenset({"cxx_deduction_guides"})),
    "array_cookie": DetectorInputs(requires=frozenset({"declarations.types"})),
    "source_scopes": DetectorInputs(
        requires=frozenset({"cxx_source_names"}),
        tolerates={
            "cxx_concept_constraints": _LOOKUP,
            "declarations.constants": _LOOKUP,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
            "resolved_slot_types": _RESOLVED_SLOTS,
            "cxx_template_defaults": _LOOKUP,
        },
    ),
    "debug_declarations": DetectorInputs(
        requires=frozenset({"resolved_slot_types"}),
        tolerates={"from_headers": _FROM_HEADERS},
    ),
    "source_names": DetectorInputs(
        requires=frozenset({"cxx_source_names"}),
        tolerates={
            "cxx_template_defaults": "without it an overload that gained a parameter or a pack keeps its API break, and an argument equal to its default stays spelled",
            "castxml_source_contracts": "only suppresses a variable-template row the native contracts already report",
            "cxx_concept_constraints": _LOOKUP,
            "declarations.constants": _LOOKUP,
            "resolved_slot_types": _LOOKUP,
            "declarations.enums": _LOOKUP,
            "declarations.typedefs_qualified": _LOOKUP,
            "declarations.types": _LOOKUP,
            "std_reexports": "only leaves the names std_reexport_removed reports to it",
        },
    ),
    "module_reexports": DetectorInputs(
        tolerates={
            "module_reexports": "only compare interfaces with observations on both sides"
        },
    ),
    "linkage_names": _NONE,
    "function_presence": _NONE,
    # The ELF export table decides; a declared record only vetoes (lost vtable).
    "type_visibility": DetectorInputs(
        tolerates={"declarations.types": _LOOKUP},
    ),
    # A lost slot is read off both sides' record vtables.
    "virtual_slot_removal": DetectorInputs(
        requires=frozenset(["declarations.types"]),
    ),
}

#: Non-detector rules consulted during compare, keyed ``module:qualname``.
#: Their reads are also folded into each consulting detector's entry above
#: (the AST scan follows the call); listed here so the rule's own contract is
#: stated where a new consumer would look for it.
RULE_INPUTS: dict[str, DetectorInputs] = {
    "abicheck.compare.template_instance_absence:TemplateInstanceAbsence": (
        DetectorInputs(
            tolerates={
                "cxx_source_names": _SOURCE_NAMES,
                "from_headers": _FROM_HEADERS,
                "class_template_defined": _TEMPLATE_DEFINED,
                "surface_graph": _GRAPH,
                "declarations.types": (
                    "specialization enumeration only; at binary the type "
                    "removals it would excuse are not reported either"
                ),
            }
        )
    ),
}


def unavailable_required_facts(
    name: str, *snapshots: object
) -> tuple[str, tuple[str, ...]] | None:
    """``(depth, missing facts)`` when a depth projection cleared a fact
    detector *name* requires on any of *snapshots*, else ``None``."""
    inputs = DETECTOR_INPUTS.get(name)
    if inputs is None or not inputs.requires:
        return None
    for snap in snapshots:
        record = getattr(snap, "projection_unavailable", None)
        if record is None:
            continue
        depth, gone = record
        missing = tuple(sorted(inputs.requires & gone))
        if missing:
            return str(depth), missing
    return None


def depth_gap_reason(depth: str, missing: tuple[str, ...]) -> str:
    """The one spelling of a depth-projection ``coverage_gap``."""
    return f"{', '.join(missing)} not available at depth {depth}"
