# ADR-098: Witnessed Compatibility Knowledge — abiforge Results Ship to abicheck as Data

**Date:** 2026-12-10
**Status:** Proposed — slices 1 to 6 implemented, with cause attribution and producer-string predictions. Slice 1 added the pack shape, the
loader, catalog validation, toolchain scope and the exporter. Slice 2 added the witness
campaign, four witnessed rules, and ADR-095's layout switches read from the pack.
Slice 3 added report-only blind spots (`compare_report.knowledge`, schema 7.13).
Slice 4 added report-only predictions from recorded build-flag changes
(`knowledge.predictions`, schema 7.14). Slice 5 added the single-version
hazard lint under `compare --no-baseline` (`BUILD_CONFIG_LAYOUT_HAZARD`,
advisory). Cause attribution added `knowledge.probable_causes` (schema 7.15).
Verdicts and exit codes of two-sided comparisons are unchanged.

## Context

abiforge (`abiforge/`) builds every old/new pair in a stated space with real
compilers and settles each pair's ground truth twice: from the language and
platform ABI rules declared per operator, and from an execution oracle (frozen
consumers run against the new library). Over the compiler and configuration
campaigns (`abiforge/model/compiler_*.py`, `machine_abi_options.py`,
`compiler_option_interactions.py`, `compiler_enum_widths.py`, the fragment receipts
under `abiforge/receipts/`) this has produced knowledge of causes and effects that
abicheck does not use:

* **what causes a change:** a flag, toolchain or source edit
  (`-fabi-version=3→4`, `-mabi=sysv→ms`, `-fshort-enums`,
  `_GLIBCXX_USE_CXX11_ABI`), and under what conditions (compiler family and
  version, platform, constructs present in the surface);
* **what it shows:** the `ChangeKind`s it produces, and in which evidence
  configurations (`observable_at`, ADR-093);
* **what happens to consumers:** whether a frozen consumer actually fails, at
  link time, at load time or at run time;
* **how to fix it:** for example, `-fabi-compat-version=N` keeps the old
  mangled alias.

abicheck uses only the end of that chain: it observes a fact and emits a finding.
The rest lives in code in three places, each written by hand:

1. root-cause collapses written for one cause each
   (`compare/glibcxx_dual_abi.py`: one `GLIBCXX_DUAL_ABI_CHANGED` for a remangled
   family);
2. evidence-gap kinds written for one flag each
   (`LAYOUT_BUILD_CONFIG_UNVERIFIED`, ADR-095, for `-fpack-struct`/`-fshort-enums`);
3. the flag vocabulary that decides which flags are ABI-relevant
   (`buildsource/abi_flags.py`).

Each one is correct, but none of them is generated from the witnesses that prove
it, and nothing tells abicheck that a cause abiforge has witnessed has no
consumer in abicheck yet. The other checkers (abidiff, ABICC) carry their
knowledge of compilers as code with no witness behind it. A witnessed rule is
a real differentiator, but only if every rule stays tied to its witness.

## Decision

### D1 — Knowledge is a generated data pack, not hand-written heuristics

abiforge exports a **compatibility knowledge pack**: a versioned, schema-checked
data file (`abicheck/model/knowledge/pack.json`) that abicheck reads. Its schema
is the strict typed loader in `abicheck/model/knowledge/rules.py`. A published
JSON Schema waits for D6, when part of the pack first reaches a report. Code that consumes a rule reads the
pack. It does not restate the rule. abiforge (`abiforge/run/knowledge_export.py`,
new) generates the pack from receipts. Hand edits to it are rejected by a
freshness check, just as `kinds.pyi` is regenerated, never edited.

### D2 — No rule ships without a witness

Each rule carries `witnesses`: receipt ids and the toolchains they ran on. A rule
whose witnesses do not reproduce in the current receipts is dropped from the
pack, and the drop is reported. A cause that no abiforge model covers can be
written down as a candidate (`status: candidate`), but abicheck does not load
candidates. This is the property that separates the pack from heuristics.

### D3 — Rule shape

```yaml
id: <family>.<cause>.<effect>            # stable; findings cite it
trigger:                                  # exactly one of:
  flag_delta: {flag: "-fabi-version", from: "3", to: ">=4"}
  # toolchain_delta: {family: gcc, from: "<12", to: ">=12"}
  # finding_signature: {kinds: [...], shape: <named matcher>}
  # surface: {}   # single operand: no delta, no prior finding; fires on conditions.surface_has alone
conditions:                               # all must hold on the compared pair
  compiler: [{family: gcc, min: "12", max: "14"}]   # declared range; min/max optional
  platform: [elf]
  arch: [x86_64]
  surface_has: [vector_types]             # a named surface predicate
predicts: [FUNC_REMOVED, FUNC_ADDED]      # ChangeKind names; checked against the catalog
observable_at: ["{B,H}", "{B,D}"]         # ADR-093 configurations over atoms B, D, H, BD, S, G
oracle:
  consumer_outcome: link_failure          # none | link_failure | load_failure | runtime_divergence
  witnesses:                              # written by the exporter, never by hand
    - {receipt: knowledge, family: gcc, version: "13.3.0", probe: fshort-enums}
remedy: "<text>"                          # optional
```

This is the shape of a rule in the generated `pack.json`, which the loader
accepts. The source rule in `abiforge/knowledge/rules.json` names each witness
as `{receipt, toolchain, probe}`; the exporter resolves `toolchain` to `family`
and `version` from the receipt's own banner and refuses the rule if the probe
did not observe a change on that toolchain.

`predicts` and `observable_at` must agree with each kind's own `ChangeKindMeta`.
A rule may only narrow the kind's `observable_at`, never widen it: every
configuration the rule lists must contain some alternative the kind's
`ChangeKindMeta` declares, for each predicted kind. Configurations are written
in evidence atoms (`B`, `D`, `H`, `BD`, `S`, `G`), never in level aliases such
as `L3`. The pack validator enforces this.

The `surface` trigger is the only single-operand form. It reads one snapshot
(`compare --no-baseline`) and fires when every `conditions` entry, including
`surface_has`, holds on that snapshot. Its `predicts` names what a later
release would show if the hazard were realised. It may feed only the hazard
lint consumer, never `predictions` or `probable_causes`, which need a pair.

### D4 — Knowledge explains and qualifies; it never makes facts

The rules follow "Policy decides acceptance, not facts" and "Record before
disposing" from `AGENTS.md`.

* A rule never creates or deletes an observed change, and never changes a
  `ChangeKind`'s `default_verdict`.
* A rule may add: **(a)** a *probable cause*, linking observed findings to a
  rule id; **(b)** a *prediction* together with its outcome; **(c)** a
  *blind spot*; **(d)** a *remedy*.
* A rule may also feed one or more `RISK_KINDS` findings through the normal
  ChangeKind path (step 6 of "Adding a new ChangeKind"). It may do so only when
  the trigger is itself observed evidence, such as a flag delta read from build
  data. Such a finding cites its rule id.
* A rule that would dispose of a finding (reclassify or suppress it) is out of
  scope for this ADR. It needs its own ADR-067 disposition record.

### D5 — Four consumers, each owned by the existing layer

| Consumer | Trigger | Output | Owner |
|---|---|---|---|
| Cause attribution | `finding_signature` | `probable_causes[]`: rule id, the finding ids it explains, remedy | `compare/` (generalises `glibcxx_dual_abi`) |
| Prediction check | `flag_delta` / `toolchain_delta` from build data (`BD`), `.comment`, `DW_AT_producer` | `predictions[]`: rule id, each predicted kind with outcome `confirmed` / `not_observed` / `unobservable_here` | `policy/` |
| Blind spots | `observable_at` vs the run's evidence configuration | `blind_spots[]`: kind family, the evidence that would observe it | `policy/` |
| Single-version hazard lint | `surface` (with `conditions.surface_has`), under `compare --no-baseline` | `RISK_KINDS` findings citing rule ids | `policy/` |

`unobservable_here` is the prediction-side form of "Weaker evidence narrows
conclusions". The checker reports that it expected a break it cannot see. It
never reports that the break is absent.

*Amendment (slice 4).* The middle outcome is `not_observed`, not `refuted`.
A layout flag changes only the types it affects (records with padding, enums
without a fixed underlying type), so a comparison that could see the kind and
recorded none has found no affected type; it has not shown the rule wrong. A
rule is refuted only by its witness failing to reproduce in abiforge (D2).

### D6 — Report surface

`compare_report` gains an optional `knowledge` object holding `pack_version`,
`probable_causes`, `predictions` and `blind_spots`. This is a minor report schema
bump. Renderers show it as a separate "Probable causes / Predictions vs
observations / Blind spots" section. Verdict and exit code are unchanged by
D5's first three consumers. The fourth consumer emits normal risk findings and
follows normal gating.

### D7 — Migration of the existing hand-written knowledge

**ADR-095's layout switches (done, slice 2).**
`compare/layout_build_config.py`'s `LAYOUT_SWITCHES` is now built from two
parts. The first is every spelling of a `flag_delta` rule in the pack that
predicts a layout kind (`TYPE_SIZE_CHANGED`, `ENUM_UNDERLYING_SIZE_CHANGED`).
The second is an explicit, commented residue of switches that no witness
backs yet: `-malign-double` and its negation, which have no effect on x86-64.

The witnesses come from `abiforge/run/knowledge_witness.py`, which builds a
probe with and without each option on real compilers. Its receipt is
`abiforge/receipts/knowledge/receipt.json`. The exporter accepts a witness
only when the named probe recorded `changed: true` on that toolchain.

The derived set equals the pre-migration list exactly, so every finding and
golden stays byte-identical. A test pins this.

ADR-095's detector itself stays outside the rule mechanism. It fires on a
pair where both sides lack build-flag evidence, which is an evidence gap with
no flag delta, so no trigger form covers it.

**`GLIBCXX_DUAL_ABI_CHANGED` (witnessed rule, slice 2; detector unchanged).**
The rule `cxx.glibcxx-dual-abi.remangle` carries the witness
(`_GLIBCXX_USE_CXX11_ABI=0` remangles `std::string` parameters on gcc and
clang), the consumer outcome (`link_failure`) and the remedy. Its trigger is
`finding_signature: {shape: glibcxx_dual_abi}`. The shape is a named matcher:
detecting a remangled export family is code in `compare/glibcxx_dual_abi.py`
and stays there, because a data table cannot express it. The rule gains a
consumer in a later slice, through `probable_causes`.

**`buildsource/abi_flags.py` (later).** Generating its ABI-relevant prefix
list from the pack waits until the pack's flag rules cover that list's
families. Until then each uncovered flag would be residue.

### D8 — Compiler versions are an axis, and a rule's reach is what was witnessed

Compiler behaviour changes between releases: GCC's `-fabi-version` defaults,
Clang's `-fclang-abi-compat`, `_GLIBCXX_USE_CXX11_ABI` defaults, and how
empty and packed records are passed. A rule therefore carries two separate
things:

* `conditions.compiler`: a list of `{family, min?, max?}` entries, the range
  the rule is *declared* for;
* `oracle.witnesses[]`: `{receipt, family, version}` entries, which the
  exporter reads from the receipt's own `toolchains` map, never by hand.

`toolchain_scope(rule, family, version)` returns one of:

* `witnessed`: inside the span of witnessed versions;
* `extrapolated`: inside the declared range, outside the witnessed span;
* `out_of_scope`: anywhere else;
* `unknown`: the run did not establish its toolchain.

A rule with no compiler condition is toolchain-independent. The consumers in
D5 must show `extrapolated` as such and must never present it as witnessed.
Both consumers built so far do. The hazard lint reads the compiler the
candidate's binary records (DWARF producer or `.comment`), drops rules that
are `out_of_scope` (an MSVC build gets no gcc/clang rule), and says an
`extrapolated` or `unknown` scope in the finding. Predictions carry
`toolchain_scope` on each entry, and so do probable causes. Both read the
compiler the NEW side's binary records: that is the build consumers run
against. `workflows/analysis_assurance_attach.attach_build_toolchain` stamps it
onto the compare result on every route that computes assurance; a new side that
records no compiler gives `unknown`.

Widening a rule's reach is therefore a campaign question, not an editing
question. The same abiforge operators are re-run under a matrix of compiler
versions (for example GCC 9–15 and Clang 14–19 in pinned containers), and
each run adds a receipt. The exporter widens the witnessed span on its own.
A behaviour that differs between versions shows up as two rules with
disjoint ranges, or as a refuted witness that drops a rule (D2). A refuted
witness never silently changes a rule. The version-matrix campaign is
slice 6.

## Worked rules from existing abiforge models

These examples show the rule shape against existing abiforge models. They are
proposals, not pack entries: the `-fabi-version` and `-mabi` rules have no
witness probe yet, so `knowledge_export` would refuse them (D2), and their
`oracle.witnesses` stay empty until a probe is added to
`abiforge/run/knowledge_witness.py`. The `-fshort-enums` cause is already in
the pack as `layout.fshort-enums.enum-width`, witnessed as shown in its entry.

```yaml
- id: gcc.fabi-version.vector-mangling
  # abiforge/model/compiler_option_interactions.py — VECTOR_SYMBOLS, minimum_cover()
  trigger: {flag_delta: {flag: "-fabi-version", from: "3", to: ">=4",
                          unless: "-fabi-compat-version=3"}}
  conditions: {compiler: [{family: gcc}], platform: [elf], surface_has: [exported_vector_type_param]}
  predicts: [FUNC_REMOVED, FUNC_ADDED]          # _Z5probeU8__vectori -> _Z5probeDv4_i
  observable_at: ["{B,H}", "{B,D}"]              # FUNC_REMOVED's ELF floor
  oracle: {consumer_outcome: link_failure}
  remedy: "-fabi-compat-version=3 keeps the old mangled name as a strong alias (ELF)."

- id: gcc.fabi-version.vector-mangling-with-alias
  # same model, Profile(4, 3): the alias keeps the old export, the new name is added
  trigger: {flag_delta: {flag: "-fabi-version", from: "3", to: ">=4",
                          with: "-fabi-compat-version=3"}}
  conditions: {compiler: [{family: gcc}], platform: [elf], surface_has: [exported_vector_type_param]}
  predicts: [FUNC_ADDED]
  observable_at: ["{B}"]
  oracle: {consumer_outcome: none}

- id: gcc.mabi.sysv-to-ms
  # abiforge/model/machine_abi_options.py — register_result() 1234 vs 4356
  trigger: {flag_delta: {flag: "-mabi", from: "sysv", to: "ms"}}
  conditions: {compiler: [{family: gcc}], arch: [x86_64]}
  predicts: [CALLING_CONVENTION_CHANGED]
  observable_at: ["{B,D}", "{B,H,BD}"]          # {B,H} alone cannot see the flip; build data can
  oracle: {consumer_outcome: runtime_divergence}
  # -maccumulate-outgoing-args is witnessed as not ABI-affecting: it is recorded
  # as a negative rule (predicts: []), so the prediction check stays quiet on it.

- id: gcc.fshort-enums.enum-width
  # abiforge/model/compiler_enum_widths.py; today's hand-written ADR-095 path
  trigger: {flag_delta: {flag: "-fshort-enums"}}
  conditions: {surface_has: [unfixed_enum_in_layout]}
  predicts: [ENUM_UNDERLYING_SIZE_CHANGED, TYPE_SIZE_CHANGED]
  observable_at: ["{B,D}"]                       # ENUM_UNDERLYING_SIZE_CHANGED needs D
  oracle:
    consumer_outcome: runtime_divergence
    witnesses:                                   # as exported into pack.json
      - {receipt: knowledge, family: gcc, version: "13.3.0", probe: fshort-enums}
      - {receipt: knowledge, family: clang, version: "18.1.3", probe: fshort-enums}
  remedy: "Give the enum a fixed underlying type, or keep the flag identical across releases."
```

The `-mabi` rule shows the value of `unobservable_here`. A `{B,H}` run whose
build data shows the flag flip reports a predicted calling-convention break it
cannot confirm. Today the same run reads clean.

The predicted kinds and configurations above were checked against the current
catalog (`ChangeKindMeta.observable_at`). D3's validator turns any later drift
into a build failure, not a silent no-op.

## Consequences

* abicheck gains causes, predictions, blind spots and remedies that no other
  checker can back with witnesses, and verdict semantics do not change.
* abiforge gains a consumer that turns campaigns into shipped product value. A
  campaign's receipt now feeds the pack as well as the coverage ledger.
* A new artefact to keep fresh: CI fails when the pack and the receipts
  disagree. Regeneration needs the abiforge toolchains, so it runs in the
  nightly or weekly tier, and PR CI only validates the committed pack.
* Risk: rules generalise beyond their witnessed toolchains. The witnesses'
  `family`/`version` plus `conditions.compiler` keep each rule scoped. A rule outside its witnessed
  range reports with `confidence: extrapolated`, never as witnessed.

## Alternatives considered

* **Hand-written heuristics in detectors**, today's pattern. Rejected as the
  general mechanism: no witnesses, no freshness check, and every new cause is a
  code change.
* **A learned model (ML) over campaign data.** Rejected: the rules are discrete,
  deterministic and few, and an opaque score cannot cite a witness or meet
  "Record before disposing".
* **Shipping the abiforge receipts themselves.** Rejected: too large, and tied
  to campaign layout. The pack is the stable projection.

## Implementation slices

1. Pack schema, validator (D3 checks against the catalog and ADR-093), and an
   empty committed pack, plus the `knowledge_export` skeleton.
2. Migrate dual-ABI and ADR-095 (D7). Byte-identical goldens. *Done; see D7 for
   what moved and what stays code.*
3. Blind spots (report-only). *Done:* `policy/knowledge_blind_spots.py`
   derives the run's evidence atoms from `evidence_tiers` and the collected
   `layer_coverage` rows (union over both sides, so the list is a lower
   bound), filters rules by platform, and reports each rule none of whose
   configurations fits, with the smallest missing set. A run with no binary
   on either side gets no section: binary causes are outside an API-level
   comparison's scope, not blind spots of it. The decision reaches the
   report through `report/policy_facts.py`, like every other policy fact. `knowledge` carries
   `pack_digest` (not a separate pack version: the digest identifies the
   rules). The arch condition is stated on the entry, not checked, because
   the report does not yet carry the binaries' machine.
4. Prediction check from build-data (`BD`) flag deltas. *Done:*
   `policy/knowledge_predictions.py`. A `flag_delta` rule lists
   `build_options`, the keys under which build data records its flag
   (`struct_packing` for `-fpack-struct`); a unit test checks them against the
   build-data adapter itself. The trigger is a build-option finding the
   comparison already recorded, under any disposition, so a suppressed flag
   change still triggers and the build-data diff's own default handling
   (an omitted flag means the compiler default) applies unchanged. A predicted
   kind is `confirmed` when a finding of that kind was recorded in the kept,
   suppressed, redundant or out-of-surface lists; findings reconciled away as
   header-parse artifacts do not confirm. `toolchain_delta` and the
   `.comment`/`DW_AT_producer` triggers are not built: no witnessed rule uses
   them yet, and slice 6 is what would produce one.

   *Pack expansion (with slice 4).* `knowledge_witness` gained C++ size
   probes, shared-library export probes, and records a compiler that rejects
   an option with its error and `changed: false`. Five rules joined the pack,
   each witnessed on gcc 13.3 and clang 18.1 unless noted (widened to gcc
   10–14 and clang 14–19 by slice 6):

   | Rule | Witness | Predicts |
   |---|---|---|
   | `layout.fshort-wchar.wchar-size` | `sizeof(wchar_t)` 4 → 2 | `TYPE_SIZE_CHANGED` |
   | `layout.mlong-double-64.long-double-size` (x86_64) | `sizeof(long double)` 16 → 8 | `LONG_DOUBLE_ABI_CHANGED`, `TYPE_SIZE_CHANGED` |
   | `cxx.glibcxx-debug.container-layout` (ELF) | `sizeof(std::vector<int>)` 24 → 56 | `TYPE_SIZE_CHANGED` |
   | `symbols.fvisibility-hidden.exports` (ELF) | `probe_api` leaves the dynamic symbol table | `FUNC_REMOVED` |
   | `cxx.fabi-version.vector-mangle` (ELF, gcc only) | `-fabi-version=2` adds `_Z5probeU8__vectori`; clang rejects the option | `FUNC_ADDED`, `FUNC_REMOVED` |

   The three layout rules extend ADR-095's `LAYOUT_SWITCHES` by derivation
   (`-fshort-wchar`, `-mlong-double-*`, `-D_GLIBCXX_DEBUG`): a header parse
   that received one does not assume the default layout, so it is no longer
   reported as layout-unverified. This is the intended effect of reading the
   list from witnessed data.
5. Single-version hazard lint under `--no-baseline`. *Done:*
   `policy/knowledge_hazards.py`, folded into the audit's candidate-side
   changes in `workflows/no_baseline_compare.py` before classification, like
   the env-matrix and `--abi3-floor` audits. Three `surface` rules, each
   witnessed on gcc 13.3 and clang 18.1: `wchar_in_layout`
   (`-fshort-wchar`), `long_double_in_layout` (`-mlong-double-64`, x86_64,
   checked against the ELF machine) and `libstdcxx_debug_container_in_layout`
   (`-D_GLIBCXX_DEBUG`, ELF). The witness campaign probed every libstdc++
   container: eleven node and sequence containers plus `vector` change size;
   `std::string` and `std::array` do not and are not reported. The container
   predicate is a registered name heuristic (`ROUTE_TO_REVIEW`). One
   `BUILD_CONFIG_LAYOUT_HAZARD` (`COMPATIBLE_WITH_RISK`,
   `candidate_side_enrichment`) per record and rule, `new_value` the rule id;
   advisory like every other audit finding, so the audit's exit code is
   unchanged unless the audit gate is opted into. Surface rules are excluded
   from blind spots. Not linted: the `-fshort-enums` hazard, because a
   snapshot does not record whether an enum's underlying type was written;
   members reached through a typedef or a nested record; exported functions
   that pass these types by value. A member is matched by its spelling and,
   when the slot records which record it names (castxml's
   `type_identities_fact`), by that record's qualified name, since castxml
   writes the bare leaf (`vector<int>`). From DWARF alone a container member
   is not matched: DWARF spells it `vector<int, std::allocator<int> >` with
   no scope and no slot identity, and the resolver does not guess a template
   from its leaf. `wchar_t` and `long double` members match from DWARF. A real
   g++-built library pins both cells (`test_knowledge_hazards_integration.py`).
5a. Cause attribution (D5's first consumer). *Done:*
   `compare/knowledge_causes.py` holds the named shape matchers
   (`SHAPES`); `policy/knowledge_causes.py` turns each match of an applicable,
   in-scope `finding_signature` rule into a `knowledge.probable_causes` entry:
   the rule, the findings it explains (`kind`, `symbol`, anchor first, any
   disposition), the witnessed consumer outcome, the remedy and
   `toolchain_scope`. The first shape, `glibcxx_dual_abi`, takes each
   `GLIBCXX_DUAL_ABI_CHANGED` finding and links the findings on the exports,
   variables and records it lists, the added twins of re-mangled exports
   (matched by their normalized demangled spelling), the churn heuristic's
   `GLIBCXX_DUAL_ABI_FLIP_DETECTED` and every `ABI_TAG_CHANGED` that gains or
   loses `cxx11`. A test checks every signature rule names a known shape; the
   loader cannot, since `model` may not import `compare`. Entries are
   `kind`+`symbol`, not `finding_id`: the id is a report-layer function.
   Report-only, like predictions. The Markdown report adds a "Probable
   causes" section listing at most five findings per cause.
5b. Producer-string predictions and a second cause shape. *Done:* a
   `flag_delta` prediction also fires on the switches the binaries' DWARF
   producer strings record (`TOOLCHAIN_FLAG_DRIFT`, `WCHAR_MODEL_CHANGED`),
   matched by the rule's `spellings` (`-fpack-struct` also matches
   `-fpack-struct=1`); the `build_changes` entry names `DW_AT_producer`. gcc
   writes those switches by default with `-g`, so a binary-plus-DWARF run
   with no build data gets predictions. A predicted kind is confirmed by a
   recorded kind whose catalog relations name it (ADR-093 D4:
   `STRUCT_SIZE_CHANGED` confirms `TYPE_SIZE_CHANGED`). The second shape,
   `default_visibility_hidden`, groups the `FUNC_VISIBILITY_CHANGED` and
   `VAR_VISIBILITY_CHANGED` findings when at least two declared symbols lose
   their export in one comparison, with the `PUBLIC_NOT_EXPORTED` and
   `*_REMOVED_ELF_ONLY` findings on those symbols; rule
   `symbols.default-visibility-hidden.unexported` cites the
   `fvisibility-hidden` witness. A real gcc pair pins both, with headers and
   with DWARF alone (`tests/test_knowledge_compare_integration.py`); one
   deliberately hidden function is not attributed.
6. Compiler-version matrix campaign in abiforge (D8). *Done:*
   `knowledge_witness --matrix` runs every versioned driver pair installed
   (`gcc-N`/`g++-N`, `clang-N`/`clang++-N`) and keys each toolchain by family
   and major version. A source witness may name a compiler `family` with a
   `probe` instead of one toolchain; the exporter expands it into every
   version of that family the receipt ran where the probe changed something.
   The span is the rule's, across every probe witnessing it for a family: a
   version where any of its probes changed nothing, inside that span,
   refutes the rule, which is dropped and reported; one outside it only
   bounds the span. Discovered drivers are kept as absolute paths. The toolchain
   version is the banner number whose major matches the key, so a
   distribution suffix (`~24.04.2`) is not read as the version. The committed
   receipt covers gcc 10.5, 11.5, 12.4, 13.3, 14.2 and clang 14.0, 15.0, 16.0,
   17.0, 18.1, 19.1 on x86-64 Ubuntu packages: every probe's effect, and its
   size, is the same on all eleven; clang rejects `-fabi-version`, so that rule
   stays gcc-only. Every rule's witnessed span is now exactly gcc
   10.5.0–14.2.0 and clang 14.0.6–19.1.1 (`-fabi-version`: gcc only); a run
   built by a version of those families outside it reads `extrapolated`. The
   integration test re-runs the probes on every installed compiler the receipt
   names. CI re-runs the whole matrix in a pinned environment:
   `abiforge/receipts/knowledge/toolchains.lock.json` pins the container
   image by digest, an Ubuntu apt snapshot, and every toolchain's exact
   package versions (each the version its receipt banner names), and the
   `knowledge-witness` workflow installs each locked toolchain in that image
   and runs `python3 -m abiforge.run.knowledge_reproduce verify <toolchain>`.
   A toolchain whose banner differs from the receipt, or whose probe outcome
   differs from the committed observation, fails it. It runs on changes to
   the probes, the receipt or the lock, and weekly.

   *Plain `char` signedness (after slice 6).* `knowledge_witness` gained a
   value probe, which prints an integer expression at run time, for effects
   that keep every size. Rule `abi.funsigned-char.char-sign` cites probe
   `funsigned-char`: `(char)-1 < 0` is 1 by default and 0 under
   `-funsigned-char` on all eleven compilers. It predicts
   `CHAR_SIGNEDNESS_CHANGED` from build data (`char_signedness`) or from the
   `<char>` producer finding, whose label names the flag. When only the
   plain-`char` DWARF encodings differ and neither side spells the flag, the
   finding stands but no prediction is made.

   *RTTI exports (after slice 6).* Export probes can be compiled as C++.
   Rule `cxx.fno-rtti.typeinfo-exports` (ELF) cites probe `fno-rtti`: a
   polymorphic class's `_ZTI5Shape` leaves the dynamic symbol table under
   `-fno-rtti` on all eleven compilers. It predicts `VAR_REMOVED_ELF_ONLY`
   from build data (`rtti:CXX`); consumers that use `typeid`,
   `dynamic_cast` or `catch` on such a class fail to load. DWARF producer
   extraction does not record `-fno-rtti`, so a binary-plus-DWARF run makes
   no prediction for it.

   *Third cause shape: `rtti_dropped`.* Rule
   `cxx.rtti-dropped.typeinfo-exports` (ELF) cites the same `fno-rtti`
   witness and needs no flag evidence: it groups the removed `_ZTI`/`_ZTS`
   exports of classes whose `_ZTV` export was not removed (still polymorphic
   and exported, but without typeinfo), anchored on a `_ZTI`. Special names are
   classified by `model/cxx_artifact_symbols`. A class whose vtable left too is a removed or
   hidden class, not an RTTI loss, and is not counted. A real g++ pair with
   neither headers nor build data pins it.

   *Intel icx on the ABI-level cause rules.* The three cause rules
   (`glibcxx_dual_abi`, `default_visibility_hidden`, `rtti_dropped`) also
   declare `icx` (Intel oneAPI, clang-based, same Itanium ABI and ELF export
   model). No icx witness exists, so an icx build reads `extrapolated`, never
   `witnessed`. Found on real oneDAL 2025.0 → 2026.1 (icpx-built): both
   shapes matched (674 and 664 findings) but the rules were `out_of_scope`,
   so the report named no cause.

   *Fourth cause shape: `undeclared_exports_removed`, and the first consumer
   witness.* Rule `symbols.undeclared-exports.removed` (ELF, `{B,H}` only)
   groups the `FUNC_REMOVED_ELF_ONLY`/`VAR_REMOVED_ELF_ONLY` findings of a run
   that had the public headers: exports no header declares. Its witness is a
   `ConsumerProbe` (`hide-undeclared-exports`): abiforge builds a consumer
   against the default library from the header alone, rebuilds the library
   with `-fvisibility=hidden` (the undeclared helper leaves the export table)
   and runs the old consumer against it. It ran on all eleven compilers, so
   `consumer_outcome` is `none`; the exporter refuses a consumer witness whose
   recorded run disagrees with the rule's outcome. Causes are now gated on
   evidence like predictions: a cause rule none of whose `observable_at`
   configurations the run covers is not attributed (without headers every
   removal is `*_ELF_ONLY`, so "undeclared" would be unfounded) and stays a
   blind spot. Compiler-emitted class artifacts (vtables, typeinfo, VTT,
   thunks, constructors, destructors) are never counted: no header spells
   them, yet a `typeid` or `dynamic_cast` consumer of a declared class binds
   them. On oneDAL 2025.0 → 2026.1 it explains 54,112 removed exports; with
   the other causes, 62% of 89,628 findings carry a cause.

Each slice follows "Finish the workflow": it is wired through `compare` and the
rendered report, with stored-snapshot operands, before it is claimed.
