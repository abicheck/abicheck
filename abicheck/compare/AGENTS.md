# AGENTS.md — `abicheck/compare/`

## Purpose

This package owns matching old and new entities across two snapshots and
identifying a raw change, per ADR-061 D1. It answers "are these two
declarations the same entity" and "what changed between them" — never
"does that change matter" (that is `policy/`) and never "how is it
reported" (that is `report/`).

Most of that behavior still lives in the flat `diff_*` modules that
`architecture/modules.yaml` lists as this layer's `legacy_paths`. Those
stay where they are until a behavior-preserving vertical slice moves
them; `architecture/debt.yaml` holds each one at `no_growth`, so a change
that needs new lines in one of them belongs here instead.

## Permitted imports

Per ADR-061 D1, `compare/` may depend only on `model`, plus the public
root surfaces. It may not import extraction, policy, workflow, report, or
frontend modules — a comparison module that consults a verdict, a
severity, or a CLI flag is in the wrong layer.
`scripts/check_architecture.py` enforces this.

## Modules

- `surface_delta.py` — `surface_differences()` (ADR-096 D1/D4, slice S1):
  the checker-independent structural diff of two serialized snapshots,
  records matched by identity, noise dropped only by the reasoned
  `NOISE_FIELDS`/`CODE_SYMBOL_NOISE_FIELDS` tables. Takes plain mappings, so
  it imports nothing from `storage`. Report-free: only
  `scripts/measure_surface_residual.py` calls it until ADR-096 is accepted.
- `surface_coverage.py` — `classify_coverage()` (ADR-096 D2, slice S2):
  which rule (`named`, `owner`, `kind_field`) explains each
  `surface_delta` difference, or `None` for the residual. Owners come only
  from `model`'s structural parsers; `KIND_FIELD_COVERAGE` is the declared
  kind-to-field table until it moves onto `ChangeKindMeta`. Report-free.
- `dedup_key.py` — `hashable_value()`, the shared rule for turning an
  arbitrary finding value into something a `set` can hold. A leaf: it
  imports nothing, so any layer may depend on it.
- `finding_identity/` — tiered finding identity (ADR-049 Phase 2). The
  package `__init__` is the interface (`resolve_*_identity`,
  `SymbolIdentityIndex`, `report_finding_id`/`report_canonical_finding_id`);
  import a submodule only for a private table a test pins.
- `finding_redundancy.py` / `finding_dedup.py` — root-type redundancy
  (`split_redundant`) and exact/enum/DWARF-vs-AST/cross-detector dedup,
  moved out of the legacy `diff_filtering.py`.
- `fact_comparison.py` — `compare_facts()`/`FactComparison`/
  `FactComparability` (ADR-063 Phase 5B): decides whether an
  `(old_fact, new_fact)` pair of `model.Fact[T]`s may be compared at all,
  and what it means when it can't. Moved here from `model/fact.py` where
  the primitive first landed (Codex review, PR #1033) — deciding "does this
  differ" is exactly what `model/AGENTS.md`'s own scoped contract reserves
  for this package, not `model/`.
- `canonical_slot_types.py` — drops the type change of a slot that is only
  written in another way, when both sides have an equal `canonical-type` row
  (`model/source_name_table.py`). It runs before every other refinement.
- `typedef_type_identity.py` — parses a C type spelling, resolves its typedefs
  on its own side and proves two spellings name one type (or gives no proof).
  `abi_equivalent_retype.py` is its one caller.
- `layout_visibility.py` — `layout_proven_invisible()` (ADR-061 decision 2A,
  moved here from `policy/`): whether consumers provably cannot see a type's
  layout. A model-only proof, and the confirming fact of the
  `internal_namespace` heuristic that `compare/internal_leak.py` consults.
- `internal_leak.py` / `internal_leak_paths.py` / `internal_leak_graph.py` /
  `internal_leak_names.py` — the internal-namespace leak rule (moved from the
  root `internal_leak.py`, no re-export). `internal_leak.py` holds the
  detectors (`detect_internal_leaks`, `detect_call_graph_leaks`,
  `detect_leak_findings`); `internal_leak_paths.py` the layout and type-graph
  walk; `internal_leak_graph.py` the call-graph walk; `internal_leak_names.py`
  subject classification and the two name heuristics;
  the walk resolves each type spelling to the record it names through
  `model/type_spelling_resolve.py` (castxml slot identities, then C++ name
  lookup from the writing scope, then a unique bare leaf), so it answers alike
  for every header frontend's spelling.
- `call_graph_walk.py` — `TraversalPolicy`/`CALL_GRAPH_TRAVERSAL_POLICY`,
  `consumer_compiled_reachability()` and `reconstruct_path()` (ADR-046 D5): the
  restricted BFS over a `SourceGraphSummary` that the call-graph leak overlay,
  the consumer graph and the use-case explain share. Model-only inputs.
- `base_class_diff.py` — `diff_bases()` (ADR-063 Phase 5B): the
  `FactStatus`-aware `bases`/`virtual_bases` raw-change identification
  moved out of the legacy `diff_types.py` (Codex review, PR #1033) — new
  behavior in a `no_growth`-tracked legacy `compare` module belongs here
  per this file's own Purpose note, not as growth in the legacy file.
  `diff_types._diff_type_bases` is now a delegation-only facade.
- `va_list_diff.py` — `diff_va_list_params()` (ADR-063 Phase 5B): the
  `FactStatus`-aware `Param.is_va_list` per-parameter raw-change loop moved
  out of `diff_param_qualifiers.param_va_list_changes` the same way
  (Codex review, PR #1033) — that function's own evidence-reliability gate
  (a snapshot-level question, not a raw change) stays in
  `diff_param_qualifiers.py` as a thin facade.
- `qualified_name_normalization.py` (ADR-061 gap B): the diffing-decision
  half of the flat `qualified_name_segments` facade — `segments`/
  `version_strip_segments`/`strip_inline_abi_namespaces`/`raw_segments`,
  used by `diff_namespaces.py`/`diff_helpers.py` to recognize two
  differently-spelled qualified names as one declaration. The snapshot-
  normalization half moved to `storage/closure_identity.py` instead.

- `uninstantiated_records.py` — a class-template specialization one side's
  headers only name: it lists no bases, fields or members, so no detector may
  read it as an empty class, unless its template is only declared. The
  template's definition is proven by the public table or by the header graph
  (`buildsource/template_class_origin.py`).

- `template_instance_absence.py` — `TemplateInstanceAbsence` (the header-depth
  removal decision for a template instance the new header no longer
  enumerates): when the primary template is still declared once in the new
  header graph, the outcome is `func_visibility_changed` or nothing, never a
  declaration removal. Called from `diff_symbols._match_old_function`, the
  last step before `_check_removed_function`. The same owner decides a
  class-template specialization the new header stops instantiating
  (`specialization_vanished`, read by `diff_types._diff_types` instead of
  `type_removed`) and its members (implicit special members, methods, and,
  through `diff_symbols_variables.removed_variable`, static data members).
  Limits and rejected variants:
  `docs/contribute/known-gaps/class-template-specialization-members-a-new-header-stops-enumerating.md`.
- `glibcxx_dual_abi.py` — the libstdc++ dual-ABI root cause (ADR-050
  amendment 2026-11-09): each side's selection, `pair_remangled_exports()`
  (an export and its other-ABI twin, keyed by `normalize_dual_abi_spelling`)
  and `GLIBCXX_DUAL_ABI_CHANGED`. The churn diagnostic
  `glibcxx_dual_abi_flip_detected` stays in `diff_platform.py`.
- `exported_by_mangled.py` — a snapshot's confirmed exports by mangled name,
  memoized per comparison; the mangling detectors share it.

## Conventions

- Every module starts with `from __future__ import annotations`.
- The 800-line production cap applies (`scripts/check_architecture.py`).
- A reusable matching, dedup, or grouping primitive added here gets its
  own standalone property-test class stating its contract as invariants,
  not only example tests written through one caller — see the root
  `AGENTS.md`'s "Primitive-level property tests" section for why that
  rule exists and what it has already caught.

## Product invariant (local consequence)

Comparison **finds every change in the selected scope and stops there**: it
emits the complete observed change set with evidence, and leaves relevance,
suppression, classification, and gating to `policy/`. A pairing algorithm
reports *unmatched* with a reason; whether unmatched means *removed*
requires inventory or selection evidence the workflow supplies. Root
`AGENTS.md` "Product decisions and change routing" states the rule.
