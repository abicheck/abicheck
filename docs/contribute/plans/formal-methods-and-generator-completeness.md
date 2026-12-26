---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Formal methods: a provably complete edit-corpus space, and where Lean and TLA+ fit

**Status:** Experiments run. E0–E10 are done; results are in
`formal/EXPERIMENTS.md` (repository root). Headline results:

- one representative per layout edit class is **unsound** (E4);
- generator completeness is proved only for one explicitly stated fragment
  (E10, `formal/FRAGMENT.md`): 6368 cases, bijective generator, every case
  compiled with gcc and clang and checked with abicheck, 32 proved
  equivalence classes. E3's table alone is not a completeness result;
- abicheck is exact on the bounded layout fragment (E5);
- the generator now covers append-, insert- and remove-into-padding
  (`field_added_in_tail_padding`, `field_inserted_in_padding`,
  `field_removed_without_shrink`), checked against the Lean layout table (E2
  gap closed); since 2026-11-13 every record- and base-layout class of
  `abiforge/model/edit_model.py` has an operator
  (`abiforge/operators/layout.py`), so `edit_classes_without_operator`
  is empty;
- the disposition count trigger has a sufficient precondition, and no step
  breaks it on the corpus (E7);
- a FAILED release member exited 0 under `warn` (E8), against ADR-065 D8;
  every FAILED member is now an operational error (exit 4), superseding the
  earlier decision that kept stored degraded markers on the scope axis.

## Problem

We want two claims, and today we can state neither precisely:

1. **The generator is complete.** The generated ABI edit corpus
   (`abiforge/`, formerly `tests/_edit_corpus_*`; space model in `abiforge/model/space.py`)
   covers its space without gaps, and every generated case has a correct
   expected outcome.
2. **abicheck detects that space.** Every case in it gets the expected
   finding and verdict.

"Complete" only means something relative to a formally defined space.
"Every ABI change in C/C++" is not a mathematical object, so the target
claim is:

> abicheck detects every class in space **P**. The generator covers **P**
> without gaps, and **P** is complete with respect to model **M**, whose
> boundaries are listed explicitly.

## What can and cannot be proved

```text
[1] Abstract change space M, P           <- Lean: defined and proved
      | totality, surjectivity, oracle soundness, class reduction
[2] Generator operators (abstract)       <- Lean: proved on the model
      | NOT provable: C/C++ text realizes the abstract edit
[3] Real C/C++ + compiler                <- execution oracle, layout probes (tests)
      |
[4] abicheck finds every class           <- exhaustive run over P (tests)
```

Levels 1–2 are mathematics. Levels 3–4 are tests: exhaustive over a finite
space, but tests. Reports must never call a conformance test a proof of the
implementation.

## Decision: not one formal model per ChangeKind

Formalizing all 428 kinds one by one is rejected:

- Most detectors compare records. A per-rule proof there is near-tautological.
- Defects concentrate at the seams instead: extraction, unknown vs. empty,
  disposition (family F1). E0 confirmed this: the rule was sound, the
  extractor was not.
- Hundreds of models drift from the code faster than anyone can maintain them.

Formal work goes only where semantics is shared by many rules, or where the
claim is universal ("for all", "no gaps") and enumeration cannot establish it.

## Tool roles

| Tool | Use for | Do not use for |
|---|---|---|
| **Lean 4** (core, no Mathlib unless arithmetic demands it) | the space definition; totality and surjectivity of operators; soundness of expected outcomes (breaking ⇒ ∃ violated consumer; compatible ⇒ none); **class-reduction theorems** ("one representative per class is enough"); t-wise coverage claims | runtime dependency; C++ semantics in full; per-detector models |
| **TLA+ / TLC** | the pipeline as a state machine: record-before-disposing (ADR-067); scope completeness states (ADR-065); storage generations and migrations; release history (ADR-066); concurrency in multi-artifact runs | ABI semantics; the generator (it enumerates, it is not a process) |
| **Alloy or SMT (z3)** | fast, bounded search for gaps or contradictions in coverage and expectation tables; cheap CI scripts | "for all" claims, which stay in Lean |

Use a bounded checker (Alloy/SMT) to find holes quickly. Prove in Lean only
what must hold universally.

## Experiments

Each one has a yes/no outcome. Stop the line if an experiment says the cost
does not pay.

| Id | Experiment | Question it answers | Exit criterion |
|---|---|---|---|
| **E0** ✅ | Lean model of `TYPE_FIELD_OFFSET_CHANGED` + fixtures (`formal/`) | Does a rule-level model find anything real? | Yes: the castxml unknown-offset-as-0 defect (fixed in #2013) |
| **E1** ✅ | Write the space **M/P** for record layout as a document: axes, values, explicit exclusions (union, bit-fields, templates, inline, LTO, …) | Can the space be stated so that "gap" is decidable? | Every existing layout operator maps to a point; every axis value is named |
| **E2** ✅ | SMT/Alloy check of the current layout `expect(config)` tables against E1 | Do the hand-written tables have holes or contradictions? | A list of uncovered or contradictory cells (possibly empty) |
| **E3** ✅ (computed table only) | Lean pilot on the layout fragment: operators in the model, export the class table. Done: offsets and sizeof are computed by Lean for 1248 cases and checked against `expect` and gcc. **Not done by E3**: totality, surjectivity and oracle soundness — the table was not tied to an independently stated space or to the generator; see E10 | Can expectations be *computed* and proved instead of hand-written? | Exported table matches `expect` for 3–4 operators; mismatches triaged |
| **E4** ✅ | The first **class-reduction theorem**: one representative per class gives the same verdict as the whole class | Is the "complete" claim of a reduced corpus provable? | Theorem proved for one layout class, or a counterexample showing the class split is wrong |
| **E5** ✅ | Close level 4: run abicheck over every exported class; triage misses via `reconcile` / `known-gaps.md` | Does abicheck detect all of P? | Zero unexplained misses for the layout fragment |
| **E6** ✅ | Close the extraction assumption: in the corpus, compare extracted `offset_bits`/sizes with compiler layout probes for each cell | How sound is extraction (Lean's `EvSound`) in practice? | Disagreement rate per backend (castxml, clang, DWARF) |
| **E7** ✅ | TLA+ spec of the disposition pipeline (suppression, reclassification, acknowledgment, dedup, scope exclusion) | Can a finding vanish without a recorded rule and reason on some path? | TLC passes for small bounds, or a trace shows the vanishing path |
| **E8** ✅ | TLA+ spec of scope completeness (unselected / expected-not-produced / failed / retired; zero comparisons) | Can any path report a clean pass after zero comparisons, or a removal without inventory? | Same as E7. Result: I1 and I2 hold on the real code; **I3 is violated** under `warn` by degraded members (`formal/EXPERIMENTS.md` § E8) |
| **E9** ✅ | Generalize E0's "unknown never creates a finding" into a Lean property over the tri-state `Fact` layer (ADR-063), with a Python conformance sweep over detectors | Does the property hold across detectors, not just one? | Sweep lists violating detectors (expect a few; F1 history) |
| **E10** ✅ | Close one fragment end to end: insert one scalar field (size = alignment ∈ {1,2,4,8}) into a 1–4 field scalar struct, LP64 SysV (`formal/FRAGMENT.md`) | Is "the generator is complete" provable for an explicitly given space, at what cost? | Yes: enumeration = space and generator bijection **proved**; oracle per case; gcc + clang + abicheck agree on all 6368 cases; same observable ⇔ same key **proved**; reduced set of 32 covers every class (tested). The reduction's transfer to the implementation is an assumption, stated there |
| **E11** ✅ | TLA+ trace validation: record every real disposition-pipeline run of abiforge's corpus and check it against `DispositionPipeline.tla` (Python and TLC) | Are real runs, not only a transcription of the spec, accepted by it? | The recorded corpus runs (358 of 360 default cells) are, after modelling in-step ledger records (`formal/EXPERIMENTS.md` § E11); CI job `trace-validation` |
| **E12** ✅ | Close the enum fragment end to end: one insert/remove/re-initialization of a 1–4 enumerator C11 enum (`formal/ENUM_FRAGMENT.md`) | Does the E10 recipe carry to a second fragment? | Yes: 11372 cases, bijection and interval/equivalence theorems proved, gcc + clang + abicheck agree on every case |
| **E13** ✅ | Close a function-signature fragment, with an execution oracle for the x86-64 SysV call interface (`formal/FUNC_FRAGMENT.md`) | Does abicheck's verdict on parameter edits match what old binaries experience? | Report contract met on all 2160 cases; 240 call-compatible, source-breaking edits gate as ABI breaks (known gap) |
| **E14** ✅ | Close a return-type fragment, with an execution oracle for the x86-64 SysV return and hidden-pointer (sret) convention (`formal/RET_FRAGMENT.md`) | Does abicheck's verdict on return-type changes match what old binaries experience? | Report contract met on all 1176 cases; 168 call-compatible changes gate as ABI breaks (same known gap as E13) |

**Order:** E1 → E2 → E3 → E4 → E5 is the main line toward a complete
generator. E6 runs alongside, from E1 on. E7–E8 are independent of it and
can start any time. E9 comes after E3, once the shared model core exists.

**Expansion after the layout fragment**, in decreasing risk: function
signatures and parameters, enums, ELF symbols and versioning, C++ (bases,
vptr, templates). Each fragment is one Lean module on a shared core
(consumer, contract, unknown evidence).

## General edit rules

Status, 2026-12-25. These are rules many findings share, stated for all inputs
of a model rather than for a finite fragment. Theorem names, tables and the
list of what is not modelled are in `formal/VERIFICATION_COVERAGE.md`
(repository root), section "General edit rules".

| Rule | Status |
|---|---|
| Equal types after alias resolution are one type, and equal last names are not | Proved in both directions through the C++ symbol. No table: no finite set of spellings stands for the rest |
| Reserved space put into use | Offsets, size and alignment: exact condition proved. Passing class: a sufficient condition proved, and each premise shown to be needed except fit, which has its own exact theorem. Table checked by layout, execution and abicheck |
| Unnamed struct around consecutive fields | Exact condition for the fields proved, sufficient condition for the next field. Table checked by layout |
| Reach by value | Proved exact: some edit of the record shows if and only if the type contains it. One given edit may cancel out for one field, with a proved example. No table |
| Pointee types and `const` behind a pointer | Layout, C++ symbol and source acceptance proved separately. Acceptance is exact in C++; in C it is proved for a change to `void *`, with a counterexample for the change back. Table checked by two compilers |
| `T[]` against `T[n]` | Equal object size proved necessary and sufficient for a copied variable. The element address was already proved. `T[0]` against `T[]` as a last field is dropped: both have size zero in the model, so it would restate the definition |
| Alignment of an alias | Proved exact over all embedding structs. Table checked by two compilers |
| Retained symbol binding | Exact condition proved for any versioned library, and for the usual edit that adds a default version. Swapped labels show that equal sets of names prove nothing. Table checked by running old programs |

Open: libraries without symbol versions, base classes with reused tail padding,
unions and bit-fields in reserved space, and passing classes beyond INTEGER and
SSE. A new rule goes here only if it holds for many findings.

## Common library edits

The edits maintainers make most often are inventoried in
`abiforge/COMMON_EDITS.md` (repository root). For each pattern the table gives
the edits that generate it, the nearest sibling with the opposite outcome, the
oracle, the Lean rule where one exists, why earlier checker errors passed the
corpus, and what stays uncovered. The table is generated from
`abiforge/model/common_patterns.py`; `tests/test_abiforge_common_patterns.py`
fails when it is stale.

Most of those errors passed because of context, not because the edit was
missing: a member edit ran on tagged records and not inside an unnamed union, a
typedef was retargeted but no slot changed its own spelling, constants changed
value but none had to stay equal. The new edits are therefore products (record
edit with context, slot with spelling, template head with kind of template), and
every edit that breaks nothing stands beside its nearest breaking sibling.

## Next steps after the experiments

1. ✅ **Generator:** split the layout operators by the proved conditions, and add
   the two missing padding-absorbed operators: insert without moving later
   fields, and remove without shrinking sizeof. Append-into-padding already
   exists (`field_added_in_tail_padding`, #1999). Take their expectations from
   `formal/lean/layout_table.json`, not from the class.
2. ✅ **Generator space:** add an *edit* axis to `abiforge/model/space.py`,
   so coverage can say which edit sub-classes ran, not only which constructs.
3. **Disposition:** decide on E7's proposal (a structural precondition for the
   count trigger), and widen
   `test_a_pipeline_step_can_never_drop_a_finding_unrecorded` beyond five
   `FUNC_REMOVED` inputs.
4. ✅ (offset; `byte_size` narrowed in known-gaps) **DWARF layout channel:** make `FieldInfo.byte_offset` optional (schema
   change), and audit `byte_size == 0` as "unknown" (E9).
5. ✅ **E8**, then the next fragments in the stated order: function signatures
   (✅ E13, return types ✅ E14), enums (✅ E12), ELF versioning, C++ layout.

6. **Outside the proved fragments:** the evidence-level model (`observable_at`),
   the stripped binary + headers cell, configuration-space coverage and
   abiforge self-testing are owned by
   [abicheck/abiforge completeness](abicheck-abiforge-completeness.md). That plan
   consumes this plan's fragments; new fragments stay here.

## Integration rules

- Lean and TLA+ stay **development tools**. They are never an abicheck
  dependency or a runtime component.
- Every exported table (like `formal/lean/fires_truth_table.json`) is
  checked in CI against the generator's own data, so model drift turns the
  build red instead of making the proofs fiction. CI job: optional at
  first, required once E3 lands. The job exists: `.github/workflows/formal-lean.yml`
  (`lake build`, no `sorry`/`admit`/`axiom`, regenerate both JSON tables and
  `git diff --exit-code` them, run `formal/tla/check_disposition.py`); it is
  not yet a required status check.
- Each report states what is proved, what is tested and what is assumed,
  using `formal/README.md` § Boundaries as the template.

## Risks

- **Completeness is relative to M.** An axis missing from M (visibility,
  LTO, toolchain flags) is silently uncovered. Mitigation: E1's explicit
  exclusion list, reviewed like an ADR.
- **Abstract → C realization is unproved.** Mitigation: the execution
  oracle and E6's layout probes.
- **Maintenance skill.** Someone must read and maintain Lean/TLA+.
  Mitigation: the drift check above, and small, fragment-scoped modules.
- **Cost.** Each experiment has a stop criterion. If E3 does not produce a
  computed table that is cheaper than the hand-written one, stop the Lean
  line and keep E2-style SMT checks.

## Out of scope

- Proving the Python implementation correct.
- Proving compilers or platform ABIs correct.
- Formal models for individual detectors beyond E0.
