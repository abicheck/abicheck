---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Formal methods and generator completeness

The [Linux proof expansion](#proof-expansion-for-linux-x86-64) tracks
the path from real artifacts and source inputs to compatibility verdicts.
The earlier generator experiments answer a separate question about
coverage of declared edit spaces. Their results are in
`formal/EXPERIMENTS.md` in the repository.

## Results from the initial experiments

- One representative per layout edit class can hide a failure (E4).
- The E10 layout fragment has a bijective generator and a proved
  equivalence partition. GCC, Clang and abicheck replays exercise the
  bounded space. Later experiments address enums, functions, return
  types and ordered record edits under their own assumptions.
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

Two different claims require explicit domains and separate evidence.

1. **The generator is complete.** The generated ABI edit corpus
   (`abiforge/`, formerly `tests/_edit_corpus_*`; space model in `abiforge/model/space.py`)
   covers its space without gaps, and every generated case has a correct
   expected outcome.
2. **abicheck detects that space.** Every case in it gets the expected
   finding and verdict.

A completeness claim names the space of legal inputs, the allowed
observations, the fault model and any platform assumptions. An exact
oracle on generated model inputs can coexist with incomplete coverage
of source programs or real deployments.

## What can and cannot be proved

| Question | Evidence needed |
| --- | --- |
| Does a generator cover its domain? | A definition independent of the generator, coverage in both directions and a proof of any reduction by equivalence |
| Does text or an ELF file realize the model? | A verified translation or an artifact certificate, with the remaining correspondence assumptions stated |
| Did the native toolchain behave as expected? | Compiler, loader and execution receipts on the named inputs |
| Does the checker implement the rule? | A refinement of the implementation, or an explicitly scoped conformance campaign for empirical claims |

## Decision: not one formal model per ChangeKind

The proof units are shared mechanisms and their composition.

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

## Proof expansion for Linux x86-64

**Status.** The research profile covers a restricted SysV LP64 executable
and versioned shared objects, including eager calls between libraries.
The frozen client passes a pointer to a record at two call sites.
The byte reader, the abstract loader and the instruction model agree
on binding failure, ordered results and infinite tail transfers within
the admitted grammar. A finite path into a nonempty cycle establishes
divergence there. A timeout alone cannot establish it.

The proof applies to a subset of ELF inputs. The [P0 inventory](abiforge-abi-inventory.md)
defines the broader binary target. The [language workstream](abiforge-formal-language-scenarios.md)
tracks old and rebuilt clients. The [compatibility basis](abiforge-compatibility-basis.md)
owns the reduction criterion for representatives. In a checkout,
`formal/VERIFICATION_COVERAGE.md` maps each claim to its theorems and
open premises. `formal/RELAY_GRAPH.md` specifies the current executable
profile and replay. These are development artifacts. The product has
no runtime Lean dependency.

### What qualifies as a complete profile

The general theorems in `formal/COVERAGE_BOUNDARY.md` are now checked
in Lean. For a fixed extractor and model, `CoverageMaximum.maximal_iff`
characterizes the exact domain for faithful translation and finite
explanations of each missing behavior. `outside_iff` gives the remaining
obligations. Apply these criteria to each proposed profile before
counting it as closed.

| Work | Acceptance evidence |
| --- | --- |
| Independent domain | State the language version, build, environment, namespace, allowed faults and concurrency. Cover all inputs including parser failures, and prove coverage of overlaps between profiles. |
| Artifact and source translation | Cover every input and show both observation inclusions for every reached intermediate artifact. Use `CoverageTransfer.compose` to join theorems. If a collision mixes a pass and a loss, separate it with a measurement justified by `CoverageEvidence.repair_iff`. |
| Progress and nondeterminism | Include refusals, finite events followed by silence, and infinite visible paths. Prove closure relative to the required traces or exhibit the missing limit. Finite branching counts after any hidden steps and requires an argument about admitted infinite paths. |
| Local causes | For every observable loss, derive an ELF, machine or source-language cause under an independent semantics. Prove the converse. A first lost observation alone does not discharge this obligation. |
| Testability | Establish an explicit distinguishing suite or a proof-based decision procedure with support and termination. `CoverageLimit.no_adaptive` rules out an unrestricted black-box strategy even for a family of total programs. |

The two-reader profile now has the binary and frozen-result instances.
The [direct-read profile](https://github.com/abicheck/abicheck/blob/main/formal/HEADER_SOURCE.md) now starts
with bytes for both headers and the client. Lean derives the environments
and proves a complete finite suite per baseline for source acceptance and
rebuilt integer results. The 26 native pairs do not change the registry
denominator. The whole-library audit includes `Lean.ofReduceBool`. The
17 new source modules use only `propext`, `Classical.choice` and `Quot.sound`.

### Joining source and frozen binary observations

The [caller-owned record proof](https://github.com/abicheck/abicheck/blob/main/formal/RECORD_REPLACEMENT.md)
now derives all four observations for a particular source and ELF profile.
It checks every declared type against the LP64 object-size bound and
proves that layout agrees with initialized bytes and the selected field.
Two matched releases give the outcome of running the old executable with
the new library. A reorder can break a frozen read despite preserving the
rebuilt result. Changing only the initializer demonstrates the converse.

The [DSO-owned object proof](https://github.com/abicheck/abicheck/blob/main/formal/EXPORTED_OBJECT.md)
now covers a versioned STT_OBJECT definition and a single GLOB_DAT import.
The kernel checks the GNU files and the direct reader at its old offset.
All six diagnoses have witnesses. A compatible bind and equal exit values
can conceal an out-of-bounds load. Identical old executables and identical
DSO pairs can produce different rebuilt results. An exact rebuilt verdict
therefore needs more evidence on such inputs.

1. Prove selection among multiple preemptible definitions. Carry the
   defining object, size and version through each lookup. Compare an
   earlier definition, a version miss and a different selected provider
   on the same reader. Require both lookup directions and an explicit
   unsupported case for unmodeled namespaces.
2. Add executable copy relocations. Derive the destination, copy length
   and redirection of provider references. Separate reads of copied
   storage from GOT aliases. Include a smaller and a larger replacement
   plus a write through a second reference. For mixed widths require
   alignment, tail padding and per-field bounds without observing padding
   as source data.
3. Replace the current byte-template correspondence by semantics for
   the adapter translation units. Pin header search, predefined macros,
   nesting limits and flags. Separate resource failure, expression
   rejection and a successful compilation with a different binding.
   Require a checked relation from the selected source to each emitted
   reader and initializer.
4. Extend the grammar one construct at a time. Start with arrays and
   designated initializers in C, then C++ bases and overload selection.
   Require an independent membership judgment, a witness for each new
   failure mechanism, and a proof or counterexample for finite testing.
   Track uncovered loader behavior independently of source coverage.

### Registry work in parallel

See the [record matrix](https://github.com/abicheck/abicheck/blob/main/research/standard-space/sysv-record-access.md) for the three newly generated classes and the distinction between source use and binary transport.

The [special member and instantiation study](https://github.com/abicheck/abicheck/blob/main/research/standard-space/sysv-special-members.md)
describes the [schedule reconciliation](https://github.com/abicheck/abicheck/blob/main/research/standard-space/sysv-special-members.md#reconciliation-after-the-first-instantiation-measurement).
All 38 affected classes retain their 43 operand types. The language
rules now exclude all 639 identified conflicts before factor selection.
The [direct base measurement](https://github.com/abicheck/abicheck/blob/main/research/standard-space/sysv-base-order.md)
checks an exact diagnostic independently of this count.

The conditional totals below assume every row in a stage obtains a
passing receipt and all earlier results still hold.

| Stage | Additional rows | Cumulative recorded passes | Classes with all variants passing |
| --- | ---: | ---: | ---: |
| Current receipts | 0 | 20,092 | 341 |
| Cover template selection and integration | 430 | 20,522 | 351 |
| Cover data members and standard layout | 344 | 20,866 | 359 |
| Cover callback tables and conventions | 301 | 21,167 | 366 |
| Finish remaining operand schemas | 1,270 | 22,437 | 405 |

Reproduce any new disagreements independently before changing a verdict.
For any denominator change publish the old and new counts and the mapping.
In parallel, investigate 8,938
modeled pairs without a paired pass and 22,474 pairs with no model.
Preserve the 4,663 existing pair passes. Require the joint result and
both independent component results. Separate the P0 work on 40 ABI
families and 12 interactions from source-language inventory and from
registry counts. A passing row does not close an entire family.

### Contract and completion test

Fix a client, build and runtime profile, legal inputs, deployment choices
and permitted observations **before** choosing a classifier. Establish
that the old release satisfies the contract. Separate three questions.

* **Source.** Does the unchanged source still translate and link under
  the selected dialect and configuration? Record changed lookup or
  overload selection separately from rejection.
* **Binary.** Can the unchanged executable load, bind, exchange values,
  access its objects and resume under the declared ABI guarantees?
* **Behavior.** Does every new permitted execution satisfy the promised
  result or trace relation? State whether failures, divergence and loss of
  old alternatives matter. Name the fairness assumptions if there are any.

For each row below, keep an executable recognizer and an independent
semantic predicate for admissibility. Prove both directions. Start from
real input bytes or tokens. Prove initialization, each visible step,
preservation across hidden steps, and terminal outcomes. A hidden path
must make progress or be accounted for as a possible infinite execution.
For nondeterminism compare sets of complete correlated runs, in both
directions when claiming equality. Exhibit at least one execution where
the contract requires existence.

For an admitted upgrade prove loss **iff** a witness in the stated
catalog exists. Constrain the information in the witness independently
of the verdict. If claiming a first category is unique, specify the
order and prove uniqueness. If claiming a finite set of representatives,
also prove that all allowed contexts with the same key preserve the
observation under composition. Count unsupported inputs explicitly.
A recognizer that accepts no cases must fail the positive controls.

### Ordered work and exit criteria

The rows are cumulative. A proof for a component can precede its
integration. The integration claim stays open until its dependencies and
the cross-component cases have been checked.

| Order and scope | Existing evidence | Next proof and discriminating replay |
| --- | --- | --- |
| 1. Discovery and scope | Ordered first-hit search, full glibc diagnostics and file operations for two directories. Each DSO mapping agrees with its ELF segment bytes. | Bind each descriptor to its immutable file contents. Cover loaded-object reuse, aliases, namespaces, cache hits and search errors. Compare a second path to one loaded image with two separate images. |
| 2. Symbol and version resolution | Strong versioned imports and a first eligible definition per symbol. An earlier leaf can supply missing names. A missing required version still stops the load. | Extend to multiple earlier objects, GNU hash traversal, default versions, weak and hidden definitions. Prove agreement with independent lookup rules and check a transcript where the winning object changes on just one request. |
| 3. Relocations and data | Adjustments to PT_DYNAMIC, cache choices, eager binding, snapshots and ordered RELRO events. All ten address-free startup sequences are realized. | Derive store intervals and cache visits from an independent loader semantics. Extend the two-mapping proof to BSS, multiple RELRO pages and independent changes to page access. Extend separately to overlapping stores, COPY, TLS, IFUNC, lazy binding and constructors. |
| 4. Calls and storage | Pointer argument, word reads and tail transfers. Separate SysV classifiers model registers, stack and aggregate results. | Connect actual call and return instructions to argument allocation, spills, hidden result buffers, callee saves, nested stack frames and lifetime. Compare register exhaustion with a successful control. Separate an invalid access from a changed value. |
| 5. Itanium C++ ABI | Bounded models of virtual dispatch, member pointers, construction and exception handling | Recover the relevant object, table, adjustment and lifetime events from emitted artifacts. Compose a secondary-base thunk with a changed layout and an exception crossing a DSO. Observe handler, cleanup and return independently. |
| 6. C and C++ source | Direct field paths in an elaborated environment and separate edit models | Prove translation from a preprocessed C fragment with bindings and compatible types first. Then cover C++ lookup, ADL, ranking, templates and implicit conversions. Keep preprocessing, dialect and flags explicit. Check rejection, a successful rebuild with changed selection, and a preserving sibling. |
| 7. Composition and outcomes | First-contact theorem, finite relay cycles, whole-deployment alternatives | Compose the relations across the stages above. Include cuts where a changed intermediate value is masked later, an early refusal, and an infinite silent path. Preserve correlations across calls. Specify scheduling and fairness before adding concurrent clients. |
| 8. Checker and evidence | Independent measurements and conformance campaigns | Prove which diagnostic is determined by a given evidence profile. When two deployments have identical evidence but different answers, expose the missing premise or return unknown. Relate the extracted facts and policy to that proposition separately. |

**First data milestone checked in Lean.** The data replacement experiment
keeps the executable and two function providers fixed. `DataAgreement`
characterizes accepted files. `DataRun` relates graph lookup, the explicit
RELA addend and all four writes to two returns and exit at every allowed
placement. `DataContract` proves necessity and sufficiency separately for
binding and preservation of the pair. `DataRealized` shows that all seven
local causes occur on one host. `DataSharp` proves the minimum number of
representatives for the same host, 2³² + 3 for full outcomes and 19 when
success reveals only the exit byte. The GCC and Clang replays distinguish the
on-disk pointer from its addend, and a changed pointer from a changed
value. See `formal/DATA_RELOCATION.md` in the repository for the input
grammar, pinned certificates, commands and trust boundary.

**Page access checked in Lean.** The extension in
`formal/PAGE_ACCESS.md` admits an unaligned word crossing into a fourth
page, including a zero-filled tail. `PageCertificate` connects loader
refusal, the first denied byte of a reached instruction and a successful
return to independently placed runs. `PageExecution.no_divergence`
rules out an infinite live execution for an installed reader in this
profile. A prior success has 17 possible local causes of pair loss and
14 of exit loss. `PageAlternatives` compares possible outcomes even when
each run chooses its own permissions. `PageMinimum` counts installations
separately from individual runs. Keeping the relative fault address
distinguishes two libraries with the same address-free observations.
Sharpness of the address-sensitive bound remains open.

**Two imports checked in Lean.** In `formal/SHARED_READS.md` the client
and two readers are fixed. One provider owns both versioned pointer
slots. `AliasCertificate` covers refusals in binding order and memory
accesses in call order. `AliasReach` proves the shared-byte condition
necessary on all supported images and sufficient with an editable seed.
`AliasSharp` instantiates every overlap width. Each additional shared
byte cuts the number of possible return pairs by a factor of 256.
`AliasProbes` reconstructs the full event for each of nine modes from
two controlled observations. `AliasRealized` proves that a single mode
can miss a change even for a known reference. The tests exercise a
single changed byte seen twice, independent words, an earlier fault
hiding a later difference, and exit-preserving changes to both returns.

**Competing definitions checked in Lean.** In `formal/OWNER_SELECTION.md`
the fixed client and both readers use one required library and at most
one earlier data provider. `OwnerCertificate` checks input coverage and
unique observations for the admitted files. `OwnerJoint` characterizes
attainable pairs given editable operands. `OwnerLoss` and `OwnerMinimum`
prove that the same 30 pair and 23 exit diagnoses suffice and remain
necessary. `OwnerRealized.no_detector` shows that identical events under
all nine policies can hide a change in address sharing. Record both
providers and offsets when the contract requires this distinction.
The Linux replays check 96 deployments across two compilers and two
languages. The C++ readers use C linkage. These checks give evidence
about the binary profile only.

**Repeated reads checked in Lean.** In `formal/LIVE_RELOCATION.md`
the loader reads PT_DYNAMIC and the tables it names from current memory.
`LiveExact` checks preservation of the full byte windows for any prefix
of a permutation of the resolved writes at a given placement. The
placement-independent inspector adds a conservative range check to
the earlier domain. Its acceptance is verified for the pinned files.
Whether the old grammar implies this extra check in general remains
open. `LiveTrace` gives a unique write sequence and report for each
fixed order, and `LiveMinimum` recovers all 30 and 23 witnesses.
The native order puts both readers before the optional earlier
provider. Missing the second import leaves three committed writes even
when the first import was supplied by that provider. The adjacent case
checks an ELF whose RELA table ends exactly at its first destination.

**Initialization and capture checked in Lean.** The profile in
`formal/LOADER_PHASES.md` accounts for the executable's debugger value
and five kinds of dynamic pointer updates per DSO. Its last-writer
test identifies the first differing scheduled read down to a byte.
The inspector and the traced machine agree for every admitted order
and cache policy. This preserves both earlier loss catalogs.
The capture verifier checks the raw stream against all file-backed
ranges at the measured addresses. It passed on the 60 linked cases
with glibc 2.41. The observer cannot run before a pre-entry refusal.
The formal profile also constructs a complete modeled stream for each
returning execution. Erasing initialization preserves the ordered
relocation trace and the stop, including a partial failure prefix.

**Uncertainty across deployments.** `PhaseChoices` distinguishes the
loss of a guaranteed pair from the loss of a possible pair on nonempty
sets of admitted deployments of the same client. One failing alternative
suffices for the first. Every new alternative must rule out the old
return for the second. A finite catalog alone cannot discharge the
universal obligation over an infinite choice set. Extend this distinction
to execution sets with divergence, then state which membership and
fairness conditions can be verified independently.

**Ordered startup checked in Lean.** The profile in
`formal/STARTUP_EVENTS.md` checks version diagnostics, binding winners,
the read-only range from the actual program headers and its position
in the diagnostic stream. It includes the 40 early refusals for which
no constructor produced a snapshot. The 100 traces cover the same
configurations as the previous series. The ten possible sequences of
marks have an independent proof of coverage and attainment on raw ELF
files. The seven labels for the first difference apply only if the
ordered marks are part of the contract. Equal marks allow all 2⁶⁴
return pairs, and different marks can leave the report unchanged.

**Discovery and mapping checked in Lean.** The profile in
`formal/DISCOVERY.md` checks the complete diagnostic stream, successful
and unsuccessful opens, link maps, mapping calls, closes and the order
of protection operations. The proof connects every DSO load byte to
the relocation machine, conditional on descriptor contents and the
modeled Linux mapping semantics. There are 26 possible views when
preload presence and directory index are retained. All occurred in
each native build. The seven first-change diagnoses use a fixed
observation order. Their correctness is independent of the 148 replays.

**What must be measured.** One accepted trace can match both (7,11)
and (6,27). A byte at offset 8188 distinguishes these files. For the
whole family of two-word edits, recovery from a trace ending in
`exit(123)` requires 32 further bits. With only status 123 checked,
56 bits are necessary. Both bounds are attained by reading the file.
For specified reads, fixed mappings and common writes the exact
source offsets are also proved. Changing ELF metadata can invalidate
these premises. Recompute the required offsets if a replacement
changes the selected definitions, stores or subsequent control flow.

**Atomic replacement.** The immutable handle model follows the
opened image through publication at the same path, subsequent mapping,
close and reuse of the descriptor number. Both the old and the new
image can pass the same trace check with different answers. The Linux
mapping experiment reproduces the file lifetime in isolation.

**Measured DSOs in a controlled launch.** The stage in
`formal/ORIGIN.md` retains sealed memfds across execution. Lean checks
the same key across open, both mappings and close despite descriptor
reuse. Of the 26 discovery views, the two complete misses have no
provider to retain. All 24 others are realizable in the model and
appear in each of four Linux builds. Holding the host and preload
fixed, the annotated log determines the winning key and one trusted
measurement at that key determines the report. If an observer can
change both the claimed bytes and the candidate, a fixed accepted
example still admits 2³² different pairs. This result separates
consistency of a record from authentication of its source.
For two accepted receipts and a successful baseline, `OriginLoss`
proves necessity, sufficiency and uniqueness for the word and status
contracts. The 11 and 4 diagnoses were all observed in each build.
When widening the mapping and fault model, rederive the reachable
diagnoses before reusing either list.

**Time of a measurement.** `formal/LIFETIME.md` now models ordinary
files, aliases, descriptor reuse, private pages, remapping and partial
unmap. For fixed file lengths the Lean checker proves exactly which
input bytes determine a complete serialized observation log. All four
builds exercised the five effective changes of one address. Immutable
origin evidence supplies each DSO's initial bytes for a separate
counterfactual after the established stores. Two endpoint snapshots
leave a sharp 32-bit gap for a transient word. The next-probe theorem
covers arbitrary families of infinite serialized schedules. Silence
cannot in general be certified by a finite prefix of actions.

**A complete suite for one client contract.** In `formal/TIMED.md` the
same client opens two local readers of an ordinary provider. The model
allows arbitrary finite sequences of publications, paired writes,
opens, reads and closes. Eleven probes suffice for preservation of every
successful finite history. Seven apply to the archived files and occur
in the Linux logs. The same criterion handles all successful paths of
adaptive clients, including silent infinite internal steps. Calls still
complete atomically. Four builds independently reproduce the counterexample
to the ten cold probes. At the relocation level a separate theorem
recomputes the next step after backing edits and distinguishes a changed
store, a changed stop and leaving the decoder's domain.

**Next loader milestone.** Relate actual cache fill and each subsequent
glibc metadata fetch to the private memory at that instant. Preserve the
identity of each open description through the final access. Include
changes before lookup and during binding. Exhibit an observed changed
plan or a justified unsupported case. Show which earlier stores survive
a failed open, when a new group can observe them and whether rollback
preserves the old provider. Connect a single instruction trace of both
readers and the calling client to that history. Prove progress through
silent steps independently of successful capture. Recheck the finite
suite after adding any new observation or possible state.
Treat executable mappings, truncation, SIGBUS, partial last pages, BSS,
protection failures and failed cache lookups as distinct obligations.

**Loader progress.** Model internal steps using a fixed loader build. Check
the order of the debugger update, actual cache reads and individual
RELATIVE, GLOB_DAT and JUMP_SLOT stores around protection operations.
The present protocol assumes when hidden stores can occur. Derive
those intervals or produce a counterexample. Prove progress through
silent steps as well as preservation of the visible events. Retain
the ordinary, split-provider, adjacent and partial-refusal cases.

**Order and lifetime.** `PageOrder.stable_iff` already checks whether a
backed read is invariant under all permutations of eight-byte writes.
The loader profile still requires disjoint writes. Specify which
overlapping writes are legal and which orders Linux permits before
using the general swap witness. Extend the single-page transition to
multiple regions and constructor writes. Then compose a read with
a forwarding cycle and compare a refusal, a fault, a return and an
infinite path in one execution relation. Reprove input coverage,
observation equivalence and irredundancy at each extension.

### Coverage and limits

Use `formal/lean/CoverageCheck.lean` to separate the goal for an
independently defined domain from the recall of a finite corpus.
For each profile, give the membership rule and cite the theorem
covering it. The union must include every in-scope deployment,
including combinations that change more than one mechanism. Try to
construct two deployments in different classes with the same evidence
and opposite verdicts. Such a pair rules out a common exact verdict
from that evidence. For an independent test corpus, keep unknown
reference results and report the resulting interval alongside false
positives and the unsupported fraction.

Track the following backlogs independently.

* Reconcile the C variant schedule with the language applicability rules
  before choosing new representatives. Recompute factor coverage after
  rescheduling. Keep every measured row with its key or document its
  replacement. Triage observed disagreements separately.
* Keep the [interaction plan](abiforge-compatibility-basis.md) explicit.
  A successful single edit gives no automatic result for a second edit
  in the same declaration. A context that hides a break is a required
  counterexample to a proposed reduction.
* For each extension record the exact theorem, its quantifiers, trusted
  correspondence steps, supported and excluded inputs, paired native
  controls, and the check command. Recompute the inventory with
  `python -m formal.experiments.proof_coverage --check`. Report model
  evaluations separately from measured checker outcomes and theorem scope.

A finite set of cause labels alone proves no coverage. A projection is
inadequate if equal summaries admit opposite verdicts. For an unbounded
program language, `ReturnLimits.no_exact_certificates` proves that every
verifier expressible in that language misses a divergence or accepts an
invalid witness if asked to characterize all losses of eventual return.
Applying the obstruction elsewhere requires a regression-preserving
translation and a verifier expressibility proof. For a finite closed
deterministic machine, an exhaustive state inventory instead permits a
decision by recurrence. Neither result establishes the required semantics
of arbitrary C/C++ programs on Linux.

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
5. The E8, enum, function and return experiments are recorded above.
   Versioned ELF and C++ layout now have separate restricted results.
   Their integration follows the [proof expansion](#proof-expansion-for-linux-x86-64).

6. **Outside the proved fragments:** the evidence-level model (`observable_at`),
   the stripped binary + headers cell, configuration-space coverage and
   abiforge self-testing are owned by
   [abicheck/abiforge completeness](abicheck-abiforge-completeness.md). That plan
   consumes this plan's fragments; new fragments stay here.

## Integration rules

- Lean and TLA+ stay **development tools**. They are never an abicheck
  dependency or a runtime component.
- Keep exported tables under drift checks in `.github/workflows/formal-lean.yml`.
  Audit the transitive axiom dependencies of new proofs and run literal
  certificates through the Lean kernel. Record which native campaigns
  check fresh compiler outputs and which jobs verify pinned files.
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
- **Cost.** Use general proofs for shared mechanisms and selected executable
  witnesses for translation checks. Record any sampling in the results.

## Out of scope

The current results provide no general correctness theorem for the Python
implementation, the compiler, glibc or the processor. Verifying a single
detector in isolation leaves the extraction and composition obligations
open.
