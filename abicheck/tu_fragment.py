# Copyright 2026 Nikolay Petrov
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

"""ADR-050 D3/D4 (G32 Phase B/C) — the ``TuFragment``/``MergedTuFragments``
shapes and ``entity_key``, the cross-TU identity both the per-TU dump loop
(``dumper_manifest.py``) and the real compatible merge (``tu_merge.py``)
build on.

Lives in its own leaf module — importing only :mod:`abicheck.model` — so
``dumper_manifest.py`` and ``tu_merge.py`` can each depend on these shapes
without forming a ``dumper_manifest -> tu_merge -> dumper_manifest`` import
cycle: ``dumper_manifest.py`` calls into ``tu_merge.merge_fragments``, and
``tu_merge.py`` needs these same dataclasses, so neither of those two
modules can be the one that *defines* them without the other importing
back. ``dumper_manifest.py`` re-exports the names from here for backward
compatibility — existing ``from abicheck.extract.headers.manifest import
TuFragment`` call sites (tests included) keep working unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, TypeVar

from .model import EnumType, Function, RecordType, Variable
from .model.abi_fundamental import AbiFundamental
from .model.fact import Fact
from .model.identity import EntityId
from .model.inline_reach import InlineReach, merge_inline_reach
from .model.semantic_ir import SemanticIR
from .model.source_name_table import merge_disagreeing, merged_canonical_types
from .model.template_default_table import TemplateDefaults


@dataclass(frozen=True)
class TuFragment:
    """One translation unit's own header-AST parse, normalized to plain
    model entities (not raw AST) -- ADR-050 D3's "each producing a
    normalized ``TuFragment``".

    ``ast_producer``/``ast_toolchain``/``ast_fallback_reason``/
    ``ast_toolchain_supported``/``ast_toolchain_unsupported_reasons`` mirror
    the same per-parser provenance fields ``dumper._dump_elf``/``_dump_pe``/
    ``_dump_macho`` already stamp onto a single-TU ``AbiSnapshot`` -- kept
    per-fragment here (not just on the merged result) since a future
    heterogeneous-toolchain diagnostic (D4's ``HETEROGENEOUS_ABI_CONTEXT``)
    needs each TU's own value to compare, even though D3's own parse-time
    rule already forces one compiler/target per manifest today.
    """

    tu_name: str
    functions: tuple[Function, ...] = ()
    variables: tuple[Variable, ...] = ()
    types: tuple[RecordType, ...] = ()
    enums: tuple[EnumType, ...] = ()
    typedefs: dict[str, str] = field(default_factory=dict)
    # Qualified-name-keyed twin of ``typedefs`` (schema v25, G31 Phase C —
    # see ``AbiSnapshot.typedefs_qualified``). Carried per-fragment so
    # ``tu_merge.merge_fragments`` can fold it the same way it already
    # folds ``typedefs`` itself.
    typedefs_qualified: dict[str, str] = field(default_factory=dict)
    constants: dict[str, str] = field(default_factory=dict)
    # ``EntityId`` sidecars for the two dicts above (ADR-063 Phase 2, schema
    # v31 — see ``AbiSnapshot.typedef_entity_ids``), carried per-fragment for
    # the same reason ``typedefs_qualified`` is.
    typedef_entity_ids: dict[str, EntityId] = field(default_factory=dict)
    # Schema v69: each typedef's target ABI fact, carried like the sidecars above.
    typedef_abi_facts: dict[str, Fact[AbiFundamental]] = field(default_factory=dict)
    constant_entity_ids: dict[str, EntityId] = field(default_factory=dict)
    ast_producer: str = "castxml"
    ast_toolchain: dict[str, str] = field(default_factory=dict)
    ast_fallback_reason: str | None = None
    ast_toolchain_supported: bool | None = None
    ast_toolchain_unsupported_reasons: tuple[str, ...] = ()
    # ADR-050 D5, G32 Phase D: the resolved SYCL/DPC++ "host"/"device" kind,
    # None for an ordinary non-DPC++ TU parse. Mirrors the other AST
    # provenance fields above.
    frontend_context_kind: str | None = None
    semantic_ir: SemanticIR | None = None
    # {guard macro: function names} the parse's preprocessor configuration
    # excluded (extract/headers/preprocessor_branches.py); None = no scan.
    preprocessor_hidden: dict[str, tuple[str, ...]] | None = None
    # The clang parse's concept/template-constraint table
    # (extract/headers/clang/concept_constraints.py); None = not modelled.
    cxx_concept_constraints: dict[str, str] | None = None
    cxx_deduction_guides: dict[str, str] | None = None
    cxx_source_names: dict[str, str] | None = None
    class_template_min_args: dict[str, int] | None = field(default=None, kw_only=True)
    class_template_defined: dict[str, bool] | None = field(default=None, kw_only=True)
    pack_index_constant_values: dict[str, str] | None = field(
        default=None, kw_only=True
    )
    lambda_call_static: dict[str, bool] | None = field(default=None, kw_only=True)
    lambda_call_kinds: dict[str, str] | None = field(default=None, kw_only=True)
    cxx_witnessed_base_members: dict[str, tuple[str, ...]] | None = None
    cxx_inline_reach: InlineReach | None = None
    cxx_template_defaults: dict[str, TemplateDefaults] | None = None
    enum_using_bindings: dict[str, dict[str, str] | None] | None = None
    castxml_source_contracts: dict[str, str] | None = field(default=None, kw_only=True)
    public_macro_constants: dict[str, str] | None = field(default=None, kw_only=True)
    module_reexports: dict[str, tuple[str, ...] | None] | None = None
    public_record_reexports: dict[str, str] | None = None
    #: Declaration slot -> its type with every alias resolved.
    resolved_slot_types: dict[str, str] | None = field(default=None, kw_only=True)
    std_reexports: dict[str, str] | None = None
    extraction_provenance: dict[str, Any] | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class MergedTuFragments:
    """The merged result across every contributing TU's :class:`TuFragment`
    -- entity lists/dicts folded via :func:`abicheck.tu_merge.merge_fragments`
    (ADR-050 D4), plus one representative fragment's AST provenance (see
    that function's own docstring for why using any single contributing
    fragment's provenance is correct, not just convenient, under D3's own
    single-compiler-per-manifest rule).
    """

    functions: tuple[Function, ...]
    variables: tuple[Variable, ...]
    types: tuple[RecordType, ...]
    enums: tuple[EnumType, ...]
    typedefs: dict[str, str]
    typedefs_qualified: dict[str, str]
    constants: dict[str, str]
    typedef_entity_ids: dict[str, EntityId]
    typedef_abi_facts: dict[str, Fact[AbiFundamental]] = field(
        default_factory=dict, kw_only=True
    )
    constant_entity_ids: dict[str, EntityId]
    ast_producer: str
    ast_toolchain: dict[str, str]
    ast_fallback_reason: str | None
    ast_toolchain_supported: bool | None
    ast_toolchain_unsupported_reasons: tuple[str, ...]
    frontend_context_kind: str | None
    #: ADR-063 Phase 6 (multi-TU slice): built from the RAW, pre-merge
    #: fragments themselves, not from the flat fields above -- see
    #: ``dumper_manifest._manifest_semantic_ir``'s own docstring for why a
    #: real cross-TU declaration split (public forward declaration, private
    #: full definition) needs the per-fragment candidates
    #: ``merge_fragments`` itself has already folded away by the time it
    #: returns. ``None`` only for a caller that never sets it (there is
    #: currently none -- ``run_tu_loop`` always populates this).
    semantic_ir: SemanticIR | None = None
    #: Only the single-TU path carries it; a multi-TU merge leaves it None.
    preprocessor_hidden: dict[str, tuple[str, ...]] | None = None
    #: Public constraints observed in every contributing TU with no conflicts.
    cxx_concept_constraints: dict[str, str] | None = None
    cxx_deduction_guides: dict[str, str] | None = None
    cxx_source_names: dict[str, str] | None = None
    class_template_min_args: dict[str, int] | None = field(default=None, kw_only=True)
    class_template_defined: dict[str, bool] | None = field(default=None, kw_only=True)
    pack_index_constant_values: dict[str, str] | None = field(
        default=None, kw_only=True
    )
    lambda_call_static: dict[str, bool] | None = field(default=None, kw_only=True)
    lambda_call_kinds: dict[str, str] | None = field(default=None, kw_only=True)
    cxx_witnessed_base_members: dict[str, tuple[str, ...]] | None = None
    cxx_inline_reach: InlineReach | None = None
    cxx_template_defaults: dict[str, TemplateDefaults] | None = None
    enum_using_bindings: dict[str, dict[str, str] | None] | None = None
    castxml_source_contracts: dict[str, str] | None = field(default=None, kw_only=True)
    public_macro_constants: dict[str, str] | None = field(default=None, kw_only=True)
    module_reexports: dict[str, tuple[str, ...] | None] | None = None
    public_record_reexports: dict[str, str] | None = None
    resolved_slot_types: dict[str, str] | None = field(default=None, kw_only=True)
    #: Union of the TUs' tables (:func:`merged_std_reexports`): None when any TU
    #: is unmodelled or two TUs bind one name to different targets.
    std_reexports: dict[str, str] | None = None
    extraction_provenance: dict[str, Any] | None = field(default=None, kw_only=True)


def entity_key(kind: str, name: str) -> tuple[str, str]:
    """The cross-TU identity a duplicate is detected against.

    Deliberately just ``(kind, name)`` -- for a :class:`Function`/
    :class:`Variable`, *name* is its mangled linker symbol (already
    excludes return type for every C++ mangling scheme this repo targets,
    and equals the plain name for C, which has no mangling); for a
    :class:`RecordType`/:class:`EnumType`/a typedef/a constant, *name* is
    the model's own (already possibly namespace-qualified) ``name``/dict
    key. ADR-050 D4's own text is explicit that ``entity_key`` "deliberately
    excludes return type" for exactly this reason -- folding it in would
    turn a same-TU return-type edit into an unrelated add+remove pair
    instead of one detected change, so this helper never looks at
    ``return_type``/``type`` at all.
    """
    return (kind, name)


def merged_std_reexports(fragments: Iterable[TuFragment]) -> dict[str, str] | None:
    """The union of the TUs' ``using std::X;`` re-export tables.

    ``None`` (not established) when there is no TU, when any TU's table is
    ``None`` -- an unmodelled TU may hold a re-export the others lack, so the
    union would read that re-export as absent -- or when two TUs bind one
    declared name to different ``std::`` targets: the headers then disagree
    with themselves (ODR-violating configuration), and picking either target
    would assert a fact the input does not establish.
    """
    return merge_public_tables(fragment.std_reexports for fragment in fragments)


def merged_module_reexports(
    fragments: Iterable[TuFragment],
) -> dict[str, tuple[str, ...] | None] | None:
    """Compare only modules whose observed translation units agree."""
    merged: dict[str, tuple[str, ...] | None] = {}
    for fragment in fragments:
        for module, targets in (fragment.module_reexports or {}).items():
            if merged.setdefault(module, targets) != targets:
                merged[module] = None
    return merged or None


_Value = TypeVar("_Value", bound=str | int | tuple[str, ...])


def merge_public_tables(
    tables: Iterable[dict[str, _Value] | None],
    reconcile: Callable[[str, _Value, _Value], _Value | None] = lambda *_: None,
) -> dict[str, _Value] | None:
    """Union of per-TU facts when all tables were collected and agree on shared
    names, or *reconcile* gives the fact both sides support."""
    merged: dict[str, _Value] = {}
    seen = False
    for table in tables:
        if table is None:
            return None
        seen = True
        for declared, target in table.items():
            if (known := merged.setdefault(declared, target)) != target:
                if (agreed := reconcile(declared, known, target)) is None:
                    return None
                merged[declared] = agreed
    return dict(sorted(merged.items())) if seen else None


def merge_agreeing_rows(
    tables: Iterable[dict[str, str] | None],
) -> dict[str, str] | None:
    """The rows on which every table naming them agrees; ``None`` when a table
    was not collected. Each row stands alone, so one conflict costs one row."""
    merged: dict[str, str] = {}
    conflicts: set[str] = set()
    for table in tables:
        if table is None:
            return None
        for key, value in table.items():
            if merged.setdefault(key, value) != value:
                conflicts.add(key)
    return {key: merged[key] for key in sorted(merged) if key not in conflicts}


def carried_tables(source: object) -> dict[str, Any]:
    """The tables a header result takes from *source* unchanged."""
    return {
        name: getattr(source, name)
        for name in ("lambda_call_static", "lambda_call_kinds", "resolved_slot_types")
    }


def merged_header_tables(fragments: Sequence[TuFragment]) -> dict[str, Any]:
    """Merge per-TU public header evidence with each table's completeness rule."""
    return {
        "resolved_slot_types": merge_agreeing_rows(
            t.resolved_slot_types for t in fragments
        )
        if fragments
        else None,
        "cxx_concept_constraints": merge_public_tables(
            t.cxx_concept_constraints for t in fragments
        ),
        "cxx_deduction_guides": merge_public_tables(
            t.cxx_deduction_guides for t in fragments
        ),
        "cxx_source_names": merge_public_tables(
            merged_canonical_types(t.cxx_source_names for t in fragments),
            merge_disagreeing,
        ),
        "class_template_min_args": merge_public_tables(
            t.class_template_min_args for t in fragments
        ),
        "class_template_defined": merge_public_tables(
            t.class_template_defined for t in fragments
        ),
        "pack_index_constant_values": merge_public_tables(
            t.pack_index_constant_values for t in fragments
        ),
        "cxx_witnessed_base_members": merge_public_tables(
            t.cxx_witnessed_base_members or {} for t in fragments
        )
        or None,
        "cxx_inline_reach": merge_inline_reach(t.cxx_inline_reach for t in fragments),
    }


#: Sentinel written into a merged manifest's ``ast_toolchain["resolved_lang_mode"]``
#: (never a real ``"c"``/``"c++"`` tag) when the contributing TUs genuinely
#: disagree on it -- an ordinary mixed-language manifest, not an error.
#: ``dumper_toolchain._resolve_standard_provenance`` recognizes this exact
#: value and returns ``None`` outright rather than falling back to a static
#: re-derivation that can be confidently *wrong* (not just unknown) for a TU
#: whose language mode came from something invisible to the manifest's
#: combined public headers (Codex review, fresh evidence). See
#: ``merge_ast_toolchain`` for the merge.
_HETEROGENEOUS_LANG_MODE = "heterogeneous"


def merge_ast_toolchain(ordered: Sequence[TuFragment]) -> dict[str, str]:
    """Return shared toolchain provenance for a non-empty sequence of TUs."""
    representative = ordered[0]
    # A shared toolchain can resolve language mode separately for C and C++
    # TUs. A representative TU would mislabel the rest of a mixed manifest.
    #
    # Merely *dropping* the key when it's not unanimous (an earlier version
    # of this fix) is not safe either: dropping it makes
    # ``_resolve_standard_provenance`` fall back to its static
    # re-derivation (``_resolve_force_cpp`` over the manifest's combined,
    # *public/declared* headers alone) -- which can be confidently *wrong*,
    # not merely uninformed, for a TU whose C++-ness comes only from a
    # private forced include invisible to those public headers (Codex
    # review, fresh evidence). A merged manifest genuinely known to mix
    # language modes must not let that static re-derivation guess at all.
    # ``_HETEROGENEOUS_LANG_MODE`` is a sentinel value (never a real
    # ``"c"``/``"c++"`` tag) that ``_resolve_standard_provenance`` (see its
    # own docstring) recognizes and treats as "cannot determine this at
    # all" -- skipping *both* the forced-``gnu11``-literal path and the
    # probe-fallback path, returning ``None`` outright, the same honest
    # "unknown" this field didn't exist to improve on before this PR, not
    # a new failure mode and not a wrong guess either.
    lang_modes = {
        f.ast_toolchain["resolved_lang_mode"]
        for f in ordered
        if "resolved_lang_mode" in f.ast_toolchain
    }
    merged_ast_toolchain = representative.ast_toolchain
    if len(lang_modes) > 1:
        merged_ast_toolchain = {
            **representative.ast_toolchain,
            "resolved_lang_mode": _HETEROGENEOUS_LANG_MODE,
        }
    return merged_ast_toolchain


def merge_instantiated_base_patterns(
    records: tuple[RecordType, ...], fragments: Iterable[TuFragment]
) -> tuple[RecordType, ...]:
    """Keep the base-pattern witnesses from every contributing translation unit."""
    selected: dict[str, set[str]] = {}
    for fragment in fragments:
        for record in fragment.types:
            if record.instantiated_base_patterns:
                key = record.qualified_name or record.name
                selected.setdefault(key, set()).update(
                    record.instantiated_base_patterns
                )
    if not selected:
        return records
    return tuple(
        replace(record, instantiated_base_patterns=tuple(sorted(targets)))
        if (targets := selected.get(record.qualified_name or record.name))
        else record
        for record in records
    )
