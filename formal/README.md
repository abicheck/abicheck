# Formal model: `TYPE_FIELD_OFFSET_CHANGED` (Lean 4 experiment)

A small, core-only Lean 4 project that states **exactly when** abicheck's
field-offset rule may conclude BREAKING, proves that statement, and ties the
model to the implementation through fixtures and conformance tests.

This is an experiment, not a verified analyzer. What is proved, what is
tested, and what is assumed are kept separate in [§ Boundaries](#boundaries).

## Layout

| Path | What |
|---|---|
| `CLAIM_VERIFICATION.md` | [Reports checked against independent measurements](CLAIM_VERIFICATION.md), the phase campaign and the bounded domains |
| `VERIFICATION_COVERAGE.md` | [What the campaigns cover, before and after, and what they leave out](VERIFICATION_COVERAGE.md) |
| `CACHE_EQUIVALENCE.md` | [One question asked cold, warm, damaged, stored and in parallel](CACHE_EQUIVALENCE.md) |
| `GENERATED_EDITS.md` | [Generated libraries and edits, confusable names, and promotion of failures](GENERATED_EDITS.md) |
| `lean/AbiLean/BoundedDomains.lean`, `lean/BoundedDomainsExport.lean` | Argument slots and small records, enumerated in full and exported to `fixtures/bounded_{calls,records}.csv` |
| `lean/AbiLean/{TypeSpelling,ByValueReach,ReservedSpace,UnnamedRecords,DataObjects,PointerConversion,SymbolBinding}.lean`, `lean/EditRulesExport.lean` | [General rules behind common library edits](VERIFICATION_COVERAGE.md#general-edit-rules), five of their decision tables exported to `fixtures/` and checked by `../tests/test_formal_edit_rules.py` |
| `lean/AbiLean/NestedUpgrades.lean` | [Minimum ordered upgrade schedules with distinct-build controls](NESTED_UPGRADES.md) |
| `lean/AbiLean/SyclHostSlots.lean` | SYCL types in a host interface: [which spellings name one type, and what a changed type does in each slot](../docs/contribute/plans/abiforge-sycl-coverage.md#goal-the-whole-sycl-surface) |
| `lean/AbiLean/SyclWiderFamilies.lean` | The layouts of 15 further type families, such as ownership wrappers, errors and command groups: the whole space has 40,990 cells, and a respelling shares its layout and ABI tag |
| `lean/AbiLean/SyclLaunch.lean` | SYCL kernel requirements: which launches the old kernel accepts and the new one rejects |
| `lean/AbiLean/SyclDeviceInterface.lean` | SYCL kernels, constants, device globals, device functions and images: [which old client an edit breaks, and what the image itself records](../docs/contribute/plans/abiforge-sycl-coverage.md#goal-the-device-interface) |
| `lean/AbiLean/SyclEvolution.lean`, `lean/SyclEvolutionExport.lean` | [Edits of a queue-based function's declaration](../docs/contribute/plans/abiforge-sycl-coverage.md#goal-every-edit-of-a-queue-based-function): which built clients still run and which sources still compile, exported to `fixtures/sycl_evolution.csv` |
| `lean/AbiLean/DetectorTransfer.lean` | [Offset and signedness](../docs/contribute/plans/abiforge-compatibility-basis.md) and the key that retains the modeled multi-edit fault |
| `lean/AbiLean/LanguageScenarios.lean`, `lean/LanguageScenarioExport.lean` | 87 witnesses cover the keys of all 694 bounded C and C++ scenarios. The reduced native replay reads the Lean export directly. |
| `lean/AbiLean/ClangDriverInventory.lean`, `lean/ClangDriverInventoryExport.lean` | Fixed Linux Clang L2 inventory with 91 distinct spellings, including 85 linked observations, five driver limitations and one link limitation |
| `lean/AbiLean/ClangLayoutOptions.lean`, `lean/ClangLayoutOptionsExport.lean`, `lean/ClangLayoutDiagnosticsExport.lean` | 71 artifact keys and 130 diagnostic-preserving representatives for the Linux Clang L2 packing and width matrix, with transfer and lower-bound premises checked against the native reference |
| `lean/AbiLean/ConfigurationBasis.lean`, `lean/ConfigurationBasisExport.lean` | [Six-factor schedules and lower bounds](../docs/contribute/plans/abiforge-compatibility-basis.md), exported to `fixtures/configuration_basis.csv` |
| `lean/AbiLean/CompatibilityBasis.lean`, `lean/CompatibilityBasisExport.lean` | [Fault transfer and the array address pilot](../docs/contribute/plans/abiforge-compatibility-basis.md), with two model witnesses in `fixtures/array_address_basis.csv` |
| `lean/AbiLean/BuildOptions.lean`, `lean/BuildOptionsExport.lean` | Five families of compiler and linker options: 12 of 9720 builds show every option value and every record layout, and no fewer do. Twelve is a lower bound with no premise. That the twelve find every fault needs the families to act independently. Exported to `fixtures/build_options.csv` and `fixtures/build_option_layouts.csv` |
| `lean/AbiLean/SwitchOptions.lean`, `lean/SwitchOptionsExport.lean` | [Popular Linux switches](../abiforge/BUILD_OPTIONS.md#thirteen-builds-for-the-other-switches): 13 builds show each of 116 switches in a header with 36 macro fields, and no fewer do. Pairs of switches are not covered. Exported to `fixtures/switch_options.csv` |
| `lean/AbiLean/SwitchPairs.lean`, `lean/SwitchOptionsExport.lean --pairs` | [Pairs of the same switches](../abiforge/BUILD_OPTIONS.md#ninety-three-builds-for-every-pair): 93 builds show every two switches that do not hide each other, and no fewer do. Triples are not covered. Exported to `fixtures/switch_pairs.csv` |
| `lean/AbiLean/ScalarSlot.lean` | [One rule for an integer slot](../docs/contribute/plans/abiforge-compatibility-basis.md#target-one-contract-per-consumer-step) at every width and in every carrier, checked against old clients in `../tests/test_scalar_slot_rule.py` |
| `lean/AbiLean/SlotReading.lean` | The same rule behind pointers, in arrays and through callbacks, at every depth. The same clients check it, and `../tests/test_slot_reading.py` checks abicheck's comparison of two types |
| `lean/AbiLean/FieldOffset.lean` | model, rule, theorems |
| `lean/AbiLean/Examples.lean` | non-vacuity witnesses, negative checks N1–N6, `#print axioms`, truth-table `#eval` |
| `lean/AbiLean/Layout.lean`, `lean/AbiLean/LayoutExport.lean`, `lean/layout_table.json` | layout model with alignment, class-reduction theorems, exported 1248-case table (experiments E2–E6) |
| `lean/AbiLean/Fragment.lean`, `lean/AbiLean/FragmentExport.lean`, `lean/fragment_cases.json`, `experiments/layout_fragment.py`, `FRAGMENT.md` | the closed layout fragment (E10): explicit 6368-case space, generator bijection, oracle, gcc/clang/abicheck run, proved reduction |
| `lean/AbiLean/EnumFragment.lean`, `lean/AbiLean/EnumFragmentExport.lean`, `lean/enum_fragment_cases.json`, `experiments/enum_fragment.py`, `ENUM_FRAGMENT.md` | the closed enum fragment (E12): 11372 cases, generator bijection, value oracle, gcc/clang/abicheck run, proved interval and reduction |
| `lean/AbiLean/FuncFragment.lean`, `lean/AbiLean/FuncFragmentExport.lean`, `lean/func_fragment_cases.json`, `experiments/func_fragment.py`, `FUNC_FRAGMENT.md` | the closed function-signature fragment (E13): 2160 cases, report contract and SysV call-interface oracle, execution and abicheck runs |
| `lean/AbiLean/RetFragment.lean`, `lean/AbiLean/RetFragmentExport.lean`, `lean/ret_fragment_cases.json`, `experiments/ret_fragment.py`, `RET_FRAGMENT.md` | the closed return-type fragment (E14): 1176 cases, report contract and SysV return/sret oracle, execution and abicheck runs |
| `lean/AbiLean/StructRetFragment.lean`, `lean/AbiLean/StructRetFragmentExport.lean`, `lean/struct_ret_fragment_cases.json`, `experiments/struct_ret_fragment.py`, `struct_ret_fragment_observed.json` | E14b: same-class struct returns compared by member layout, 1190 cases; proved characterisation for any member list, execution oracle on gcc and clang |
| `lean/AbiLean/MemberFragment.lean`, `lean/AbiLean/MemberFragmentExport.lean`, `lean/member_fragment_cases.json`, `experiments/member_fragment.py`, `member_fragment_observed.json`, `MEMBER_FRAGMENT.md` | the implicit-`this` extension of E13/E14 (E15): proved `this` shift lemma and static/non-static rule; every E13/E14 case as a C++ member, plus 170 static/non-static transitions (Lean export = execution, case by case), by execution on g++ and clang++ |
| `lean/AbiLean/RecordEditFragment.lean`, `lean/AbiLean/RecordEditFragmentExport.lean`, `lean/record_edit_fragment_cases.json`, `experiments/record_edit_fragment.py`, `experiments/record_edit_competitors.py`, `RECORD_EDIT_FRAGMENT.md` | the closed record-edit fragments (E16): remove, swap, retype one field, 9252 cases; proved enumeration and generator bijection; layout, three evidence lanes, old-consumer probe, abidiff/ABICC on a shared vocabulary, every case on gcc and clang |
| `tla/`, `experiments/`, `EXPERIMENTS.md` | experiments E1–E15 and their results |
| `tla/disposition_trace.py`, `tla/trace_corpus.py`, `tla/check_trace.py`, `tla/DispositionTrace.tla` | E11: real pipeline runs recorded and checked against the disposition spec |
| `lean/fires_truth_table.json` | the rule's truth table as computed by Lean (test oracle) |
| `fixtures/` | old/new C library (exposed and opaque record), four old consumers, `run_experiment.sh` |
| `../tests/test_lean_field_offset_rule.py` | conformance + regression tests |

## Reproduce

```bash
# Lean 4.15.0, core only (no Mathlib). Any install route works; this one
# avoids running an installer script:
curl -sSfLO https://github.com/leanprover/lean4/releases/download/v4.15.0/lean-4.15.0-linux.tar.zst
# sha256 af71a2569a9f68337de2434829b3008cd8e32c436e9cb6bd8c84a2c2ba3585c9
tar --zstd -xf lean-4.15.0-linux.tar.zst && export PATH=$PWD/lean-4.15.0-linux/bin:$PATH
(cd formal/lean && lake build)        # prints #print axioms and the truth table

formal/fixtures/run_experiment.sh /tmp/out      # gcc + abicheck (castxml)
pytest tests/test_lean_field_offset_rule.py -q  # add -m integration for the fixture run
```

Recorded run (2026-11-11): Lean `4.15.0` (commit `11651562caae`), no
dependencies (`lake-manifest.json` has `packages: []`); `lake build` →
`Build completed successfully`; gcc 13.3.0 (clang 18.1.3 also present);
castxml 0.7.0. `grep -rn 'sorry\|admit\|^axiom\|native_decide\|implemented_by\|extern' formal/lean/AbiLean` is empty.

## Why this rule

`abicheck/diff_types.py::_diff_type_field_pair` is the smallest rule with a
precise consumer-level meaning:

```python
if f_old.offset_bits is not None and f_new.offset_bits is not None \
   and f_old.offset_bits != f_new.offset_bits:
    emit TYPE_FIELD_OFFSET_CHANGED        # default_verdict BREAKING (types_2.py)
```

Its catalog impact text — "Old code reads/writes fields at stale offsets" —
is a statement about a previously compiled consumer, which is exactly what can
be modelled. The record-size alternative (`TYPE_SIZE_CHANGED`) needs an
allocation/out-of-bounds model and the result is UB, not an observable value.

## The model

| Lean | Meaning | abicheck data / code |
|---|---|---|
| `Field`, `Layout` | ground-truth record layout: name ↦ start offset | `RecordType.fields: list[TypeField]` (`model/entities.py`) |
| `FieldEvidence.oldOff/newOff : Option Nat` | extracted offset per side; `none` = unknown | `TypeField.offset_bits: int \| None` |
| `EvSound` | **assumption**: a present value is the true offset | extractor correctness (castxml `records.py`, DWARF `dwarf_snapshot.py`) — *not proved* |
| `NamesUnique` | fields matched by name are the same field | `_diff_type_fields` keys `{f.name: f}`; anonymous members are flattened to their member names |
| `OffsetsUnique` | struct, not union (needed only for the *safe* direction) | — (flattened anonymous unions violate it: see N5) |
| `readAt` | a load at offset `o` from a library-filled object sees that field's value, or padding | the C fixture's `r->b` |
| `Op.read f` / `Op.passOpaque` | consumer dereferences `f` / only passes the pointer around | consumer source |
| `Consumer.built` | layout the consumer was compiled against | old headers |
| `Visibility.opaque`, `Admissible` | forward-declared only in both versions ⇒ consumers cannot name fields | `compare/opaque_struct_downgrade.py`, `diff_filtering._downgrade_opaque_type_changes` |
| `fires` | the raw rule, literally | `_diff_type_field_pair` |
| `emitsBreaking` | raw rule + opaque downgrade | report severity `breaking` |

Three different claims are kept apart:

* **(a)** `SomeConsumerBroken v old new pad` — *some* admissible consumer
  compiled against `old` has its contract violated on *some* input;
* **(b)** `Violated c new pad` — the contract of *this* consumer `c` is
  violated on some input;
* **(c)** `EveryCallFails c new pad` — *every* input violates it.

## Theorems (all checked, no `sorry`)

| Theorem | Statement |
|---|---|
| `fires_sound` | `EvSound ∧ NamesUnique new ∧ fires e` ⇒ for **every** consumer built against `old` that reads `e.name`: (b) holds |
| `emitsBreaking_sound` | `emitsBreaking v e` ⇒ (a). **This is the exact meaning of the BREAKING verdict** |
| `not_every_call_fails` | (c) never holds, for any layouts (the all-`pad` input reads correctly) |
| `opaque_never_broken` | under `opaque`, no admissible consumer is broken (justifies the downgrade) |
| `unchanged_reads_safe` | if every field a consumer reads kept its offset (and `OffsetsUnique`), its contract holds on every input — unused fields and accessor-only consumers |
| `unknown_old_not_fires`, `unknown_new_not_fires` | unknown on either side ⇒ no finding |
| `unknown_is_undetermined` | with the old offset unknown, the evidence is consistent with a broken *and* an unbroken world: neither BREAKING nor "compatible" is entailed |
| `violated_mono` | adding operations to a consumer (same `built`) never repairs a violation |
| `findings_perm`, `anyBreaking_perm`, `anyBreaking_dup` | permuting/duplicating identical evidence does not change findings or the aggregate |

So the rule is **sound for (a)**, sound for (b) **only for consumers that
read the moved field**, and **never** justifies (c).

### `#print axioms`

```
fires_sound, emitsBreaking_sound, Examples.readerB_broken : [propext, Classical.choice, Quot.sound]
unchanged_reads_safe, unknown_is_undetermined, anyBreaking_perm,
  Examples.N1/N5/N6                                       : [propext, Quot.sound]
findings_perm                                             : [propext]
not_every_call_fails, opaque_never_broken, violated_mono  : (none)
```

These are Lean's three standard axioms (propositional extensionality,
quotient soundness, choice) pulled in by core `simp`/`decide` lemmas; no
`sorryAx`, no project-declared axiom. The proofs are constructive in content
(the violating input is an explicit `fun x => if x = f then pad+1 else pad`).

## Hidden C protocols and minimal selector coverage

`AbiLean/HiddenContracts.lean` defines a public view (the C prototype and
export name) and optional observations of a fixed old client. The theorem
`exact_iff_constant` characterizes when a total correct decision exists.
Every pair of worlds with identical observations must have the same label.
The reverse implication is an existence result using classical choice.

With a fixed public view and independently variable per-selector outcomes,
`Independent.finite_minimum` proves a minimum of `n` calls on `Fin n`.
`Independent.unbounded` rules out a fixed finite complete list over all
natural numbers. A reduction becomes sound if the contract guarantees that
every possible change factors through a known map to `n` classes.
`Independent.class_minimum` proves that one representative per class
is then necessary and sufficient when the classes vary independently.
The proof takes the map and representatives as inputs. Establishing that a
real provider respects these classes is a separate obligation.

For the [two Linux protocols](../abiforge/README.md#hidden-c-contracts-with-a-frozen-caller),
`schedule_exact_iff` covers arbitrary ordered lists including repeated calls.
`assess_exact` proves a definite answer is justified exactly when all worlds
matching that view agree. The model assumes the loader failure was verified
and the two return values identify the two source choices. It abstracts away
ELF instruction bytes, symbol sizes, debug data and all other checker evidence.
Its lower bound applies to this projection. It says nothing about the power
of disassembly or the behavior of unmodelled inputs.

From `formal/lean`, rebuild the checked tables with Lean 4.15.

```sh
lake build
lake env lean --run HiddenContractsExport.lean | diff -u ../fixtures/hidden_contracts.csv -
lake env lean --run HiddenContractsExport.lean -- --schedules | diff -u ../fixtures/hidden_schedules.csv -
```

CI also reconstructs each observation class from native executions, compares
all 40 partial assessments per frontend and checks the unique minimum set.
A failed or missing observation invalidates the replay.

## Selector classes of documented C protocols

`AbiLean/ProtocolClasses.lean` answers the question left open above for a
declared model: where the class map comes from. A *change* is any set of
independently changeable contract facts (atoms). A call breaks when the
change meets the atoms its selector depends on. The tables in
`AbiLean/ProtocolTables.lean` are generated from the sourced contracts in
`abiforge/model/c_protocols.py` for `fcntl`, `setsockopt` and `prctl`.

| Theorem | Meaning |
|---|---|
| `same_iff_outcomes` | Equal dependencies hold exactly when no change separates two selectors, so the partition is sound and coarsest |
| `observes_iff`, `decoder` | When a schedule determines every selector outcome, with an explicit decoder |
| `observes_lower_bound`, `irreducible_sufficient` | The irreducible classes are the exact minimum for that goal |
| `detects_iff`, `detects_lower_bound` | Noticing at least one break is a set cover. A packing of atoms bounds it from below |
| `builds_minimum` | One changed library per atom identifies any dependency set, and no smaller list does |
| `independent_minimum`, `per_selector_minimum` | Independent classes, obtained from `HiddenContracts.Independent.class_minimum` |
| `class_count_is_no_bound` | With dependent classes, four selectors detect every `fcntl` break although there are seven classes |
| `merge_unsound` and the `*_merge_refuted` theorems | A key that joins different classes admits no correct predictor |
| `exported_schedules` | The exported class numbers and schedules are the ones the theorems speak about |

If every selector has its own independent handler (`per_selector`), the
minimum equals the number of selectors. The reduction therefore rests on the
cited shared decoders. Lean does not prove that glibc, the kernel or another
provider honors them, and a provider that changes one handler alone lies
outside the `shared` model. The result covers these tables, not the C ABI.

```sh
lake env lean --run ProtocolClassesExport.lean | diff -u ../fixtures/protocol_classes.csv -
lake env lean --run ProtocolClassesExport.lean -- --minima | diff -u ../fixtures/protocol_minima.csv -
```

## Non-vacuity and near misses (`Examples.lean`)

Concrete instance mirroring the fixture: `v1 = [a@0, b@4]`, `v2 = [a@0, x@4, b@8]`.

* `fires evB = true`, `readerB_broken`, `exposed_broken` — premises are
  satisfiable; the violating input `a=1, x=7, b=42` makes the old reader see
  `7` (checked by `decide`).
* Near misses where a premise is absent and the conclusion is *not* allowed:
  `readerA_safe` (reads unmoved `a`), `opaqueUser_safe` (accessor only),
  `emitsBreaking .opaque evB = false`, `¬ EveryCallFails readerB …`.

## Negative checks (counterexamples, not tactic failures)

Each is a *proved negation* of the weakened statement, with an explicit witness:

| | Weakening | Witness |
|---|---|---|
| N1 | treat unknown offsets as `0` (drop the `is not None` guards) | old unknown (truly 4), new 4: weak rule fires, reader is not broken |
| N2 | (b) for every old consumer, not just readers of `f` | `readerA` |
| N3 | ignore opacity | opaque record: `SomeConsumerBroken` is false |
| N4 | strengthen to (c) | all-`pad` input |
| N5 | drop `OffsetsUnique` from the safe direction | union `{a@0, b@0}`: unmoved `b` reads `a`'s value |
| N6 | drop `NamesUnique` from soundness | layout listing `b` at 8 and at 4 |

## Product link

`formal/fixtures/run_experiment.sh` builds v1/v2 shared libraries, compiles the
consumers **once against v1**, runs them against both, then runs
`abicheck compare` with headers. The library allocates and fills the object,
so there is no under-allocation or out-of-bounds read; the divergence is an
observed value, not a crash (compiled with `-O0 -fno-strict-aliasing`; reading
a v2 object through the v1 type is formally a cross-TU type mismatch in ISO C,
so "no crash" is not used as evidence of anything).

```
consumer        lib=v1  lib=v2      model
reader_b        42      7           [.read "b"]  -> Violated   (fires_sound)
reader_a        1       1           [.read "a"]  -> safe       (unchanged_reads_safe)
accessor_user   42      42          [.passOpaque] -> safe
opaque_user     42      42          opaque record -> safe      (opaque_never_broken)
abicheck exposed: type_field_offset_changed rec::b 32 -> 64 bits, severity breaking, exit 4
abicheck opaque : no changes, exit 0
```

Model fact ↔ extracted fact: `evB = ⟨"b", some 4, some 8⟩` (bytes) ↔ report
`old_value "32"`, `new_value "64"` (bits), `contract_relevance IN_CONTRACT`,
`evidence_status artifact_proven`. abicheck's BREAKING corresponds to (a): it
reports the change although two of the three exposed-record consumers are
unaffected — correct, because the verdict is existential over consumers.

## Findings

1. **Mismatch fixed — extractor fabricated offset 0 (N1 in production).**
   `extract/headers/castxml/records.py::expand_anonymous_field` used
   `optional_int_attr(..., "offset") or 0` for both the anonymous member and
   its inner fields, turning *unknown* into *0* — exactly the N1 weakening,
   violating `EvSound`. Fix: propagate `None` (`_add_known_offsets`).
   Regression tests fail before / pass after. castxml normally emits `offset`
   on every `Field`, so this is a latent defect (malformed/foreign XML), not an
   observed field false positive.
2. **Opaque records are not recorded, not disposed.** For the opaque fixture
   `disposition_audit.detected_total` is `0`: the record never enters the
   header surface, so no finding is created and then downgraded. The verdict
   matches the model; whether a DWARF-visible but header-opaque layout change
   should be *recorded* as a non-gating disposition (AGENTS.md "Record before
   disposing") is a product question, left open.
3. **`NamesUnique` holds via flattening; `OffsetsUnique` does not.** Real
   dumps flatten anonymous unions (`s::a`, `s::f` both at 0). That is harmless
   for the firing direction but means the absence of a finding is never a
   proof of compatibility for union members (N5) — consistent with abicheck
   not treating "no finding" as a claim.

## Boundaries

| Layer | Status |
|---|---|
| Rule soundness relative to the model | **proved** in Lean |
| Python rule = Lean `fires` | **tested** exhaustively on `{None,0,32,64}²` against the Lean-computed table; *not* proved |
| Opaque downgrade = `Visibility.opaque` | tested on one fixture; the opacity detector itself is not modelled |
| ELF/DWARF/castxml extraction correct (`EvSound`) | **assumed**; one defect found and fixed; tested on fixtures only |
| Compiler/ABI premises (C layout, SysV x86-64, loads at fixed offsets) | **assumed**; observed with gcc 13.3 on one fixture |
| Not modelled | widths/partial overlap/bitfields, writes by the consumer, consumer-side allocation, inline functions in headers, C++ bases/vptr, alignment |

## TLA+ models: TLC and the Python checkers

**Trace validation (E11).** Besides model checking, real pipeline runs are
checked against `DispositionPipeline.tla`:

```bash
python formal/tla/trace_corpus.py --out traces.json        # needs gcc + castxml
python formal/tla/check_trace.py traces.json --tlc tla2tools.jar
python formal/tla/check_trace.py traces.json --mutants --tlc tla2tools.jar
```

`tla/DispositionPipeline.tla` (E7) and `tla/ScopeCompleteness.tla` (E8) are
checked two ways, and CI compares the two (job `tlc` in
`.github/workflows/formal-lean.yml`):

* **TLC** (tla2tools `v1.7.4`, TLC 2.19 rev `5a47802`, sha256
  `936a2620…0e88`; Temurin JRE `21.0.5`) on every `tla/MC_*.cfg`. The jar is
  downloaded and checksum-verified in CI, never committed (`.gitignore`).
* **Python BFS** (`tla/check_disposition.py`, `tla/check_scope.py`), separate
  hand transcriptions of the same `Init`/`Next`.
* **Correspondence** (`tla/compare_tlc.py`). For each cfg it (1) runs TLC
  with the invariants and asserts the outcome, and (2) reruns TLC on the same
  constants with the invariants removed and `-dump dot,actionlabels`, parses
  every state, and requires the initial states, the reachable states, the
  labelled transitions, and the states where TLC stutters to equal the Python
  `graph()`. The constants come from the cfg file, so both checkers always see
  the same ones. The Python graph has no stuttering edges, so TLC's
  self-loops are compared against the Python states that have no successor.
  A violated model must give a TLC counterexample that is a path of the Python
  graph, from an initial state to a state the Python predicate also rejects.
  CI also runs it against each seeded-wrong `check_scope.py`
  (`--python-mutant`), and every one must fail.

```bash
curl -fsSLO https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
echo "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88  tla2tools.jar" | sha256sum -c - && \
  python3 -I formal/tla/compare_tlc.py --jar tla2tools.jar
```

Recorded run (2026-11-12):

| cfg | TLC verdict | reachable states (TLC = Python) | transitions (TLC = Python) | terminal states |
|---|---|---|---|---|
| `MC_noadds` (5 ids, 3 steps, no same-call adds) | `NothingVanishes` holds | 3100 | 16573 | 1023 |
| `MC_adds` (4 ids, 2 steps, adds) | `NothingVanishes` violated, trace length 2 | 983 (458 violating) | 6590 | 585 |
| `MC_scope` (3 members) | `TypeOK`, I1, I2, I3 hold | 1710 | 4406 | 864 |

**Found by the first TLC run.** The two transcriptions agreed on every
state and transition. TLC still rejected `ScopeCompleteness.tla`, which the
Python BFS could not notice:

1. `Exit` used `Max` before defining it. TLA+ has no forward references, so
   the module did not parse (`Unknown operator: 'Max'`). The definitions are
   now in order.
2. Once that was fixed, TLC reported `Deadlock reached` in every finished run,
   because `Next` had no step once every member was acquired. The spec now
   has an explicit `Finished` stuttering action. It adds only self-loops, and
   the reachable set (1710) is unchanged.

`DispositionPipeline.tla` needed no change. Its TLC counterexample for
`MC_adds` is *drop `f1`, add a new `f2` to `changes`*. The Python BFS's
shortest trace is *drop 1, add a new 2 to a bucket*. Both have length 2, both
are paths in both graphs, and both are the E7 count-balancing shape.

**What each checker adds.**

| | TLC | Python BFS |
|---|---|---|
| Spec parses, is well-formed, has no deadlock | yes (the Python BFS cannot see a parse or deadlock error) | no |
| Reachable graph for the cfg constants | yes | yes, compared edge for edge |
| Invariant verdicts in the cfg | yes | yes, compared verdict and state count |
| Seeded spec faults (`--mutant`: I1, I2 and I3 each fail) | no: the mutants exist only in Python | yes |
| Per-state invariant agreement | only the first violating state (TLC stops there) | every state |
| Link to the real code | no | `experiments/scope_completeness_audit.py`, `experiments/disposition_step_audit.py` reuse the Python predicates on abicheck's functions |

**Remaining gaps.**

* Invariants are compared only as verdicts plus TLC's first counterexample.
  The per-state truth value of each invariant is evaluated in Python only.
  TLC does not export it, and the graph run drops the invariants. A
  transcription error in a predicate that leaves the verdict unchanged would
  not be caught.
* The comparison covers the cfg bounds only (≤5 ids, ≤3 steps, 3 members).
  Larger bounds are neither model-checked nor compared.
* The seeded mutants are Python-only. TLC is not shown to reject them.
  Their effect on TLC is inferred from graph equality, plus the fact that
  they change only the Python side.
* The TLA+ specs are still hand transcriptions of the implementation. TLC
  checks the spec, not abicheck. The link to the code is the audits above,
  on a corpus and on all ≤3-member releases, not a refinement proof.
* Liveness and fairness are not stated or checked. Only safety invariants
  are.

## Next steps

The roadmap (generator completeness, Lean/TLA+ roles, experiments E1–E14) is
[`docs/contribute/plans/formal-methods-and-generator-completeness.md`](../docs/contribute/plans/formal-methods-and-generator-completeness.md).
Candidate rules if the per-rule line is ever resumed:

### Next rules worth formalising

1. `TYPE_SIZE_CHANGED` with consumer-side allocation (needs a memory model with
   bounds; the conclusion is "out-of-bounds write exists", i.e. UB — state it
   as such, not as an observed value).
2. `TYPE_FIELD_TYPE_CHANGED` (width/representation) — extends `readAt` with widths.
3. `FUNC_PARAMS_CHANGED` / calling-convention rules — small model of argument slots.
4. `ENUM_MEMBER_VALUE_CHANGED` — very small model; good for the switch/serialize consumer split.
5. The evidence-combination layer (tri-state `Fact`, ADR-063) — the "unknown
   never fabricates a finding" property generalised across detectors.

## Field-offset pilot

[Run the independent field-offset checks and review the rollout plan](OFFSET_PILOT.md).
