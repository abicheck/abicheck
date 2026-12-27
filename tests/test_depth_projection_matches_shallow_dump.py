# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Projecting a snapshot to ``binary`` against dumping at ``binary``.

Bug class ``evidence.depth_projection_diverges_from_shallow_dump``: a
header-built snapshot projected to ``--depth binary`` gave different findings
from a binary-only dump (no ``-H``) of the same library. The projection
cleared the record/enum declarations, so a layout change reached only the raw
debug-layout fallback (``struct_size_changed``, ``struct_field_removed``)
instead of the type detectors a binary-only dump runs (``type_size_changed``,
``type_field_added_compatible``, ``type_field_removed``). It also kept header
attributes on functions (static, cv/ref qualifiers, virtuality, access,
deprecation, calling convention), so header-only findings reached a
``--depth binary`` run. On a binary-only dump the projection was not even the
identity: it dropped every hidden-but-defined function, so a symbol that
became hidden read as ``func_removed`` instead of ``func_visibility_changed``.

Two invariants, over every catalog case gcc can build. The oracle is always
an independent extraction (a dump with no headers), never the projection's
own bookkeeping:

1. Idempotence, exact: projecting two binary-only dumps to ``binary`` gives
   the findings (kind, symbol) of comparing them unprojected.
2. Parity: projecting two header dumps to ``binary`` gives the findings of
   the binary-only dumps, except where a header-built snapshot does not keep
   the evidence the binary-only extractor reads. Each such difference must
   match a rule below that names the missing evidence; anything else fails.
   ``docs/contribute/known-gaps.md`` records the same residuals.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from abicheck.checker import compare
from abicheck.policy.depth_projection import project_pair_to_depth
from tests.test_example_autodiscovery import (
    _ALL_CASES,
    BUILD_INFO_CASES,
    CURRENT_PLATFORM,
    PLATFORMS,
    REQUIRES_FEATURE,
    SOURCE_SMOKE_CASES,
    _build_libs_for_case,
    _find_sources,
    _header_list,
)

if TYPE_CHECKING:
    from abicheck.model.snapshot import AbiSnapshot

#: ``(kind, symbol)`` of one finding.
Finding = tuple[str, str]

_DEBUG_DECLARATIONS = (
    "a binary-only dump reads function/variable signatures, typedefs and "
    "template arguments from debug-info subprogram and variable records; a "
    "header-built snapshot does not persist those records, so its projection "
    "keeps only the export entry"
)
_RECORD_RELATIONS = (
    "the persisted debug layout (DwarfMetadata.structs) carries size, "
    "alignment and field offsets, not bases, vtable slots, access or field "
    "cv-qualifiers, which a binary-only dump reads from the record DIE"
)
_TYPE_SCOPE = (
    "the projection scopes debug layouts by the discarded header's public "
    "names; a binary-only dump scopes them by debug-info reachability from "
    "the exported subprograms, so the two keep different type sets and "
    "classify different exports as internal"
)

_GROUPED_REMOVALS = (
    "a binary-only dump groups the removal of debug-declared functions that "
    "share an ISA suffix into one cpu_dispatch_isa_dropped finding; the "
    "projection keeps only their export entries, which the grouping does "
    "not read, so it reports each removal"
)
_TYPEDEF_ROOT = (
    "a binary-only dump reads the typedef behind a field from debug "
    "declarations and folds the field's type change into that typedef's "
    "retarget as its root cause (compare/finding_redundancy.py); the "
    "projection has no typedef to fold under and reports the field"
)
#: The kind that reports an alias naming another type.
_RETARGET = "typedef_base_changed"
_RETARGETED_ALIAS = (
    "both runs read the resolved type of the slot from the same DWARF; the "
    "binary-only dump reports the retargeted typedef behind it once, and the "
    "projection, which has no typedef to name, reports the function"
)
_ELF_ONLY_MODE = (
    "the projection runs in elf_only_mode (no surface is declared), where an "
    "export addition/removal is spelled without the _elf_only suffix; the "
    "binary-only dump has a debug-info surface to contrast an undeclared "
    "export with"
)
_DEMANGLED_PAIRING = (
    "export-only declarations are paired with their replacement by demangled "
    "name; a binary-only dump confirms both declarations from debug info and "
    "reports a removal plus an addition"
)
_ORACLE_EXPORT_NAMES = (
    "the projection keeps only exports the export table confirms, and it "
    "declares this symbol on both sides, yet the binary-only dump reports it "
    "added or removed: a debug-backed dump records a ctor/dtor under the "
    "variant its debug entry names and folds the export's other variants "
    "into that family (extract/dwarf_export_gaps.py), so a C1 that aliases "
    "C2 on one side and has its own entry on the other reads as added"
)
_ELF_ONLY_INVENTORY = (
    "the projection, like a symbol-only dump, declares every export; a "
    "debug-backed binary-only dump declares only debug-confirmed functions "
    "and judges the other exports through the undeclared-exports detector, "
    "which credits special members and C++ ABI artifacts to their class"
)
_LAYOUT_PRESENCE = (
    "debug info lists the types the compiled code uses, not the types a "
    "library declares, so the projection compares only layouts present on "
    "both sides; the binary-only dump reports a type whose layout one side "
    "lacks as removed or added (absent is not removed)"
)
_SURFACE_SCOPE = (
    "the other run recorded the finding out of the public surface: debug "
    "info gives it the declaring header and owning type the projection's "
    "layout records lack, so one run scopes the finding out and the other "
    "reports it"
)

#: ``(binary-only-dump kind, projected kind) -> reason``: the same change on
#: the same symbol, spelled differently from the evidence each side keeps.
SPELLING_PAIRS: dict[tuple[str, str], str] = {
    ("func_removed", "func_removed_elf_only"): _DEBUG_DECLARATIONS,
    # A member that became pure loses its export but keeps its debug
    # declaration, so the binary-only dump spells the loss as a visibility
    # change of a still-declared function.
    ("func_visibility_changed", "func_removed_elf_only"): _DEBUG_DECLARATIONS,
    ("var_removed", "var_removed_elf_only"): _DEBUG_DECLARATIONS,
    ("func_added_elf_only", "func_added"): _ELF_ONLY_MODE,
    ("var_removed_elf_only", "var_removed"): _ELF_ONLY_MODE,
    ("var_added_elf_only", "var_added"): _ELF_ONLY_MODE,
    ("type_field_added", "type_field_added_compatible"): _RECORD_RELATIONS,
}

#: Symbol add/remove kinds, excused only by what the other run declares:
#: a projected one when the binary-only dump declares the symbol on neither
#: side (:data:`_ELF_ONLY_INVENTORY`), a binary-only-dump one when the
#: projection declares it on both (:data:`_ORACLE_EXPORT_NAMES`).
SYMBOL_PRESENCE_KINDS: frozenset[str] = frozenset(
    {
        "func_added",
        "func_added_elf_only",
        "func_removed",
        "func_removed_elf_only",
        "var_added",
        "var_added_elf_only",
        "var_removed",
        "var_removed_elf_only",
    }
)

#: Projected kinds that pair a removed export with its replacement; each
#: accounts for the binary-only dump's removal of the same symbol and one
#: addition (:data:`_DEMANGLED_PAIRING`).
REPLACEMENT_KINDS: frozenset[str] = frozenset(
    {"func_params_changed", "func_likely_renamed"}
)

#: Projected readings of an export-only removal paired by demangled name
#: (a template instance whose default argument or instantiation changed):
#: excused when the binary-only dump reports that symbol's removal, which it
#: reads from a debug declaration instead (:data:`_DEMANGLED_PAIRING`).
PAIRED_REMOVAL_READINGS: frozenset[str] = frozenset(
    {"default_template_arg_changed", "instantiation_missing_from_binary"}
)

#: Binary-only-dump kinds that group the removal of debug-declared functions
#: into one finding; each accounts for the projection's export-only removals
#: of the symbols it groups (:data:`_GROUPED_REMOVALS`).
GROUPING_KINDS: frozenset[str] = frozenset({"cpu_dispatch_isa_dropped"})

#: Kinds a binary-only dump pairs through a debug subprogram's name; each
#: accounts for the projection's removal/addition of exports carrying that
#: name (:data:`_DEBUG_DECLARATIONS`).
DEBUG_NAME_PAIRING_KINDS: frozenset[str] = frozenset({"func_language_linkage_changed"})

#: Kinds whose symbol is a type (or a member of one): excused only when the
#: two runs disagree on whether that type is in scope on some side
#: (:data:`_TYPE_SCOPE`).
TYPE_SCOPED_KINDS: frozenset[str] = frozenset(
    {
        "inline_namespace_version_bumped",
        "serialization_tag_changed",
        "type_field_offset_changed",
        "type_size_changed",
        "used_reserved_field",
    }
)

#: Kinds a binary-only dump derives from a type's layout being present on one
#: side only; excused when it is (:data:`_LAYOUT_PRESENCE`).
LAYOUT_PRESENCE_KINDS: frozenset[str] = frozenset(
    {"type_added", "type_removed", "tag_type_renamed"}
)

#: ``kind -> reason`` a binary-only dump reports and the projection cannot.
ONLY_BINARY_DUMP: dict[str, str] = {
    "func_params_changed": _DEBUG_DECLARATIONS,
    "func_return_changed": _DEBUG_DECLARATIONS,
    "param_pointer_level_changed": _DEBUG_DECLARATIONS,
    "return_pointer_level_changed": _DEBUG_DECLARATIONS,
    "var_type_changed": _DEBUG_DECLARATIONS,
    # Since extractor generation 51 a binary-only dump reads a variable's
    # alignment from its debug record and the placement address bounds it
    # (#1982); a header-built snapshot's projection keeps only the export.
    "var_alignment_changed": _DEBUG_DECLARATIONS,
    "var_became_const": _DEBUG_DECLARATIONS,
    "var_lost_const": _DEBUG_DECLARATIONS,
    "typedef_base_changed": _DEBUG_DECLARATIONS,
    "typedef_added": _DEBUG_DECLARATIONS,
    "typedef_removed": _DEBUG_DECLARATIONS,
    "integer_model_changed": _DEBUG_DECLARATIONS,
    # Since extractor generation 45 a binary-only dump records C++ member
    # functions and namespace-scope functions from their debug-info
    # declarations: their cv/ref qualifiers, static-ness, virtuality, access,
    # deprecation and declaring scope are what these kinds read.
    "func_cv_changed": _DEBUG_DECLARATIONS,
    "func_ref_qual_changed": _DEBUG_DECLARATIONS,
    "func_static_changed": _DEBUG_DECLARATIONS,
    "func_virtual_added": _DEBUG_DECLARATIONS,
    "func_virtual_removed": _DEBUG_DECLARATIONS,
    # A binary-only dump reads purity from the member's debug declaration
    # and, where the producer omits DW_AT_virtuality pure (gcc), from the
    # class vtable slot bound to __cxa_pure_virtual
    # (extract/elf_pure_virtual_slots.py); abstractness follows from it. A
    # header-built snapshot persists neither, so its projection keeps only
    # the export entry.
    "func_virtual_became_pure": _DEBUG_DECLARATIONS,
    "type_became_abstract": _DEBUG_DECLARATIONS,
    "virtual_method_added": _DEBUG_DECLARATIONS,
    "method_access_changed": _DEBUG_DECLARATIONS,
    "method_access_widened": _DEBUG_DECLARATIONS,
    "experimental_graduated": _DEBUG_DECLARATIONS,
    "experimental_removed_without_replacement": _DEBUG_DECLARATIONS,
    "inline_namespace_version_bumped": _DEBUG_DECLARATIONS,
    "overload_set_rerouted": _DEBUG_DECLARATIONS,
    "default_template_arg_changed": _DEBUG_DECLARATIONS,
    "cpu_dispatch_isa_dropped": _DEBUG_DECLARATIONS,
    # Mach-O (dSYM): a variable's kind read from its debug record.
    "cpo_kind_changed": _DEBUG_DECLARATIONS,
    "base_class_offset_changed": _RECORD_RELATIONS,
    "base_class_virtual_changed": _RECORD_RELATIONS,
    "field_access_changed": _RECORD_RELATIONS,
    "field_access_widened": _RECORD_RELATIONS,
    "field_became_const": _RECORD_RELATIONS,
    "field_became_volatile": _RECORD_RELATIONS,
    "secondary_vtable_group_changed": _RECORD_RELATIONS,
    # Standard layout is derived from the record DIE (bases, virtuality, access),
    # which the projection's persisted layout does not keep (see _RECORD_RELATIONS).
    "standard_layout_lost": _RECORD_RELATIONS,
    "type_base_changed": _RECORD_RELATIONS,
    "type_vtable_changed": _RECORD_RELATIONS,
    "vptr_introduced": _RECORD_RELATIONS,
    "internal_type_leaks_via_public_api": _RECORD_RELATIONS,
    # Mach-O: which exports read as internal follows the type scope.
    "visibility_leak": _TYPE_SCOPE,
}

#: ``kind -> reason`` the projection reports and a binary-only dump does not.
ONLY_PROJECTED: dict[str, str] = {
    "visibility_leak": _TYPE_SCOPE,
}


def _declared(snap: AbiSnapshot) -> frozenset[str]:
    return frozenset(
        d.mangled for d in (*snap.declarations.functions, *snap.declarations.variables)
    )


def _type_names(snap: AbiSnapshot) -> frozenset[str]:
    return frozenset(
        t.name for t in (*snap.declarations.types, *snap.declarations.enums)
    )


#: Per side (old, new), the type names each run keeps in scope.
TypeScopes = tuple[frozenset[str], frozenset[str]]


def _scope_differs(symbol: str, projected: TypeScopes, oracle: TypeScopes) -> bool:
    """The runs disagree on whether *symbol* (a type, or ``Type::member``)
    is in scope on some side."""
    names = {symbol, symbol.rpartition("::")[0]}
    return any(
        bool(names & p_side) != bool(names & o_side)
        for p_side, o_side in zip(projected, oracle, strict=True)
    )


def _one_sided(symbol: str, types: TypeScopes) -> bool:
    """*symbol* names a type on exactly one side."""
    return (symbol in types[0]) != (symbol in types[1])


def _pair_off(
    only_b: set[Finding], only_p: set[Finding], b_kind: str, p_kind: str
) -> None:
    for kind, sym in sorted(only_b):
        if kind == b_kind and (p_kind, sym) in only_p:
            only_b.discard((kind, sym))
            only_p.discard((p_kind, sym))


@dataclass(frozen=True)
class Run:
    """One comparison's findings and the per-side (old, new) facts the
    residual rules check against."""

    findings: set[Finding]
    out_of_surface: set[Finding]
    declared: tuple[frozenset[str], frozenset[str]]
    types: TypeScopes
    #: Each symbol a grouping finding (:data:`GROUPING_KINDS`) names.
    grouped: frozenset[str] = frozenset()
    #: Each finding folded into a root type's change, with that root.
    folded: tuple[tuple[Finding, str], ...] = ()
    #: Functions whose slot kept its spelling and names another type through an
    #: alias the run reports as retargeted.
    behind_alias: frozenset[str] = frozenset()
    #: The full change behind each finding, so a failure names the values.
    details: dict[Finding, str] = field(default_factory=dict)

    @classmethod
    def of(cls, old: AbiSnapshot, new: AbiSnapshot) -> Run:
        result = compare(old, new)
        return cls(
            {(c.kind.value, c.symbol) for c in result.changes},
            {(c.kind.value, c.symbol) for c in result.out_of_surface_changes},
            (_declared(old), _declared(new)),
            (_type_names(old), _type_names(new)),
            frozenset(
                s
                for c in result.changes
                if c.kind.value in GROUPING_KINDS
                for s in c.affected_symbols or ()
            ),
            tuple(
                ((c.kind.value, c.symbol), c.caused_by_type)
                for c in result.redundant_changes
                if c.caused_by_type
            ),
            _behind_alias(
                old,
                new,
                {c.symbol for c in result.changes if c.kind.value == _RETARGET},
            ),
            {
                (c.kind.value, c.symbol): (
                    f"{c.description!r} old={c.old_value!r} new={c.new_value!r} "
                    f"field={c.field_name!r} caused_by={c.caused_by_type!r} "
                    f"provenance={c.evidence_provenance!r}"
                )
                for c in result.changes
            },
        )

    def folded_under_typedef(self, finding: Finding) -> bool:
        """The run folded *finding* into a typedef retarget it reports."""
        return any(
            folded == finding and ("typedef_base_changed", root) in self.findings
            for folded, root in self.folded
        )

    def declares_nowhere(self, symbol: str) -> bool:
        return all(symbol not in side for side in self.declared)

    def declares_on_both_sides(self, symbol: str) -> bool:
        return all(symbol in side for side in self.declared)


def _behind_alias(
    old: AbiSnapshot, new: AbiSnapshot, retargeted: set[str]
) -> frozenset[str]:
    """Each function with a slot spelled through one of the *retargeted* aliases
    on both sides, whose resolved type differs."""
    before, after = old.resolved_slot_types or {}, new.resolved_slot_types or {}
    peers = {f.mangled: f for f in new.declarations.functions}
    found = set()
    for function in old.declarations.functions:
        peer = peers.get(function.mangled)
        if peer is None:
            continue
        spelled = {"return": (function.return_type, peer.return_type)}
        for i, (p, q) in enumerate(zip(function.params, peer.params)):
            spelled[f"param{i}"] = (p.type, q.type)
        for slot, (was, now) in spelled.items():
            key = f"{slot}\t{function.mangled}"
            if (
                was == now
                and retargeted & set(re.findall(r"\w+", was))
                and key in before
                and key in after
                and before[key] != after[key]
            ):
                found.add(function.mangled)
    return frozenset(found)


def _unexplained(projected_run: Run, oracle_run: Run) -> dict[str, list[Finding]]:
    """The divergences no rule in this module accounts for."""
    projected, oracle = projected_run.findings, oracle_run.findings
    only_p, only_b = projected - oracle, oracle - projected
    for b_kind, p_kind in SPELLING_PAIRS:
        _pair_off(only_b, only_p, b_kind, p_kind)
    replacements = 0
    for p_kind in REPLACEMENT_KINDS:
        for b_kind in ("func_removed", "func_removed_elf_only"):
            before = len(only_b)
            _pair_off(only_b, only_p, b_kind, p_kind)
            replacements += before - len(only_b)
    for kind, sym in sorted(only_b):
        if replacements and kind in {"func_added", "func_added_elf_only"}:
            only_b.discard((kind, sym))
            replacements -= 1
    for kind, name in sorted(only_b):
        if kind in DEBUG_NAME_PAIRING_KINDS:
            only_b.discard((kind, name))
            only_p -= {
                (p_kind, sym)
                for p_kind, sym in only_p
                if p_kind in SYMBOL_PRESENCE_KINDS
                and (sym == name or f"{len(name)}{name}" in sym)
            }
    return {
        "only_binary_dump": sorted(
            f
            for f in only_b
            if _binary_only_reason(f, projected_run, oracle_run) is None
        ),
        "only_projected": sorted(
            f
            for f in only_p
            if _projected_only_reason(f, projected_run, oracle_run) is None
        ),
    }


def _record_field_subject(symbol: str, oracle: Run) -> bool:
    """Whether *symbol* names a record (or ``Record::field``) in the binary-only run.

    A func/var/typedef subject is a mangled export or a typedef name, never a
    record's name, so this separates a record-field finding from the others.
    """
    owner = symbol.rpartition("::")[0]
    return any(symbol in side or owner in side for side in oracle.types)


def _binary_only_reason(finding: Finding, projected: Run, oracle: Run) -> str | None:
    """Why the projection may lack *finding*, or ``None``."""
    kind, sym = finding
    if kind in ONLY_BINARY_DUMP:
        return ONLY_BINARY_DUMP[kind]
    # The re-kinded form of a func/var/typedef retype (ABI-equal, schema v69): same DWARF-declaration evidence; a record field must agree.
    if kind == "abi_equivalent_type_changed" and not _record_field_subject(sym, oracle):
        return _DEBUG_DECLARATIONS
    if finding in projected.out_of_surface:
        return _SURFACE_SCOPE
    if kind in LAYOUT_PRESENCE_KINDS and _one_sided(sym, oracle.types):
        return _LAYOUT_PRESENCE
    if kind in SYMBOL_PRESENCE_KINDS and projected.declares_on_both_sides(sym):
        return _ORACLE_EXPORT_NAMES
    if kind in TYPE_SCOPED_KINDS and _scope_differs(sym, projected.types, oracle.types):
        return _TYPE_SCOPE
    return None


def _projected_only_reason(finding: Finding, projected: Run, oracle: Run) -> str | None:
    """Why the binary-only dump may lack *finding*, or ``None``."""
    kind, sym = finding
    if kind in ONLY_PROJECTED:
        return ONLY_PROJECTED[kind]
    if finding in oracle.out_of_surface:
        return _SURFACE_SCOPE
    if kind == "struct_field_type_changed" and oracle.folded_under_typedef(finding):
        return _TYPEDEF_ROOT
    if kind in {"func_return_changed", "func_params_changed"} and (
        sym in oracle.behind_alias
    ):
        return _RETARGETED_ALIAS
    if kind in PAIRED_REMOVAL_READINGS and any(
        (removal, sym) in oracle.findings
        for removal in ("func_removed", "func_removed_elf_only")
    ):
        return _DEMANGLED_PAIRING
    if kind in {"func_removed", "func_removed_elf_only"} and sym in oracle.grouped:
        return _GROUPED_REMOVALS
    if kind in SYMBOL_PRESENCE_KINDS and oracle.declares_nowhere(sym):
        return _ELF_ONLY_INVENTORY
    if kind in TYPE_SCOPED_KINDS and _scope_differs(sym, projected.types, oracle.types):
        return _TYPE_SCOPE
    return None


def _built_case(
    case_name: str, tmp_path: Path, shared_cmake_build_dir: Path | None
) -> tuple[Path, Path, Path | None, Path | None]:
    if CURRENT_PLATFORM not in PLATFORMS.get(case_name, [CURRENT_PLATFORM]):
        pytest.skip(f"{case_name}: not on {CURRENT_PLATFORM}")
    if case_name in BUILD_INFO_CASES or case_name in SOURCE_SMOKE_CASES:
        pytest.skip(f"{case_name}: needs the CLI build/source path")
    if not shutil.which("castxml"):
        pytest.skip("castxml not found in PATH")
    feature = REQUIRES_FEATURE.get(case_name)
    if feature is not None:
        from tests.feature_probe import compiler_supports

        if not compiler_supports(feature):
            pytest.skip(f"{case_name}: compiler lacks {feature!r}")

    import example_catalog  # on sys.path via test_example_autodiscovery

    case_dir = example_catalog.case_dir(case_name)
    v1_src, v2_src, v1_hdr, v2_hdr = _find_sources(case_dir)
    v1_lib, v2_lib = _build_libs_for_case(
        case_name, case_dir, tmp_path, shared_cmake_build_dir, v1_src, v2_src
    )
    return v1_lib, v2_lib, v1_hdr, v2_hdr


@pytest.mark.integration
@pytest.mark.parametrize("case_name", [c for c, _ in _ALL_CASES])
@pytest.mark.sparse_matrix(sample=5, offset=2)
def test_binary_projection_matches_binary_only_dump(
    case_name: str, tmp_path: Path, shared_cmake_build_dir: Path | None
) -> None:
    from abicheck.dumper import dump

    v1_lib, v2_lib, v1_hdr, v2_hdr = _built_case(
        case_name, tmp_path, shared_cmake_build_dir
    )
    bin_old = dump(v1_lib, headers=[], version="v1")
    bin_new = dump(v2_lib, headers=[], version="v2")
    oracle_run = Run.of(bin_old, bin_new)
    identity_run = Run.of(*project_pair_to_depth(bin_old, bin_new, "binary"))
    assert identity_run.findings == oracle_run.findings, {
        "only_projected": sorted(identity_run.findings - oracle_run.findings),
        "only_unprojected": sorted(oracle_run.findings - identity_run.findings),
    }

    rich_old = dump(v1_lib, headers=_header_list(v1_hdr), version="v1")
    rich_new = dump(v2_lib, headers=_header_list(v2_hdr), version="v2")
    projected_run = Run.of(*project_pair_to_depth(rich_old, rich_new, "binary"))
    unexplained = _unexplained(projected_run, oracle_run)
    if unexplained != {"only_binary_dump": [], "only_projected": []}:
        detail = {
            key: projected_run.details.get(key) or oracle_run.details.get(key)
            for key in unexplained["only_projected"] + unexplained["only_binary_dump"]
        }
        raise AssertionError(f"{unexplained}\nfull changes: {detail}")


# ── the residual rules excuse only the finding their evidence names ─────────


def _run(
    findings: set[Finding],
    *,
    grouped: frozenset[str] = frozenset(),
    folded: tuple[tuple[Finding, str], ...] = (),
) -> Run:
    empty = frozenset[str]()
    return Run(findings, set(), (empty, empty), (empty, empty), grouped, folded)


_FIELD: Finding = ("struct_field_type_changed", "S")
_RETARGET_T: Finding = ("typedef_base_changed", "T")


@pytest.mark.parametrize(
    ("oracle", "excused"),
    [
        pytest.param(
            _run({_RETARGET_T}, folded=((_FIELD, "T"),)), True, id="folded_under_T"
        ),
        # T retargets, but the oracle folded a different field under it.
        pytest.param(
            _run({_RETARGET_T}, folded=((("struct_field_type_changed", "U"), "T"),)),
            False,
            id="unrelated_field_folded",
        ),
        # The field was folded under U, whose retarget the oracle does not report.
        pytest.param(
            _run({_RETARGET_T}, folded=((_FIELD, "U"),)), False, id="unreported_root"
        ),
        pytest.param(_run({_RETARGET_T}), False, id="unrelated_typedef_only"),
    ],
)
def test_a_typedef_retarget_excuses_only_the_field_it_folded(
    oracle: Run, excused: bool
) -> None:
    reason = _projected_only_reason(_FIELD, _run(set()), oracle)
    assert (reason == _TYPEDEF_ROOT) is excused


@pytest.mark.parametrize(
    ("grouped", "excused"),
    [
        pytest.param(frozenset({"_Z3fooAVX"}), True, id="in_the_group"),
        pytest.param(frozenset({"_Z3barAVX"}), False, id="outside_the_group"),
        pytest.param(frozenset(), False, id="no_group"),
    ],
)
def test_a_dispatch_group_excuses_only_its_own_removals(
    grouped: frozenset[str], excused: bool
) -> None:
    oracle = _run({("cpu_dispatch_isa_dropped", "<isa:avx>")}, grouped=grouped)
    reason = _projected_only_reason(("func_removed", "_Z3fooAVX"), _run(set()), oracle)
    assert (reason == _GROUPED_REMOVALS) is excused


@pytest.mark.parametrize(
    ("behind", "excused"),
    [(frozenset({"f"}), True), (frozenset({"g"}), False), (frozenset(), False)],
    ids=["behind_the_alias", "another_function", "no_alias"],
)
def test_a_retargeted_alias_excuses_only_the_functions_behind_it(
    behind: frozenset[str], excused: bool
) -> None:
    oracle = replace(_run({_RETARGET_T}), behind_alias=behind)
    for kind in ("func_return_changed", "func_params_changed"):
        reason = _projected_only_reason((kind, "f"), _run(set()), oracle)
        assert (reason == _RETARGETED_ALIAS) is excused
