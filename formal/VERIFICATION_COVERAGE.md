# What the verification campaigns cover

Each row counts against a fixed total. The first group follows from the code,
and [a test](../tests/test_verification_coverage.py) keeps it current. The
second records runs with GCC 13.3, Clang 18.1 and CastXML 0.8 on Linux x86-64,
December 2026. "Before" is `main` at `9e13632417`.

## Declared scope

| Item | Before | Now |
|---|---:|---:|
| Finding kinds in total | 479 | 506 |
| Kinds with an independent rule | 1 | 54 |
| Hidden contract observations | 20 | 100 |
| Bounded records | 0 | 168 |
| Bounded argument lists | 0 | 1023 |
| Identity scenarios | 1 | 16 |
| Generated edit operations | 0 | 15 |
| Generated edit scenarios | 0 | 9 |
| Equivalence states | 2 | 10 |
| Equivalence route groups | 1 | 9 |

## Measured runs

| Run | Before | Now |
|---|---|---|
| Rules exercised by a compiled pair | 1 | 50 of 54 |
| Kinds followed through all phases | 2, without SARIF or the command | 68, 12 comparisons through the command |
| Claim comparisons, all evidence | none | 126 of 126 agree |
| Identity comparisons | none | 292 of 292 hold |
| Generated cases, last fresh seed (888001) | none | 250 agree, 0 discrepancies, 5 rejected |
| Equivalence comparisons, G++ | one scenario | 100 of 100 equal |
| Equivalence comparisons, Clang with debug information | none | 112 of 112 equal, after one fix |
| Ordered record pairs compiled for abicheck | 0 | 1,600 of 1,600 agree on GCC and on Clang |

Kinds with an executable witness of any sort are counted in
[changekind-real-coverage.md](../docs/contribute/changekind-real-coverage.md).
The closed formal fragments (E10, E12 to E16) are unchanged and listed in the
[README](README.md).

## General edit rules

Proved in `lean/AbiLean/` for all inputs of the stated model, not for a list of
cases. No rule is tied to a finding kind. "Tested" means that
[a test](../tests/test_formal_edit_rules.py) compares an exported table with an
answer that uses neither Lean nor abicheck.

| Rule | Proved | Breaking sibling, proved | Tested |
|---|---|---|---|
| Spelling: one type under two names | `TypeSpelling.respelling_changes_nothing`, `symbol_eq_iff` | `same_last_component_differs`, `retargeted_alias_is_another_type` | No table |
| Reserved space put into use | `ReservedSpace.region_kept_iff`, `size_kept`, `size_kept_at_end_iff`, `passing_kept` | `overrun_moves_next`, `alignment_is_needed`, `class_is_needed`, `dropped_reserved_field_changes_class` | `reserved_space.csv`, 432 rows: layout, calls by value on GCC and Clang, 11 rows through abicheck |
| Fields wrapped in an unnamed struct | `UnnamedRecords.wrapped_in_place_iff`, `next_kept` | `unaligned_wrapper_moves`, `tail_padding_moves_next` | `unnamed_records.csv`, 240 rows: layout |
| Reach of a changed record | `ByValueReach.unreached_layout`, `reach_is_exact`, `inner_move_shows`, `publishing_a_definition` | The converse in `reach_is_exact`; `Example.edit_can_cancel` limits it | No table |
| Types and `const` behind a pointer | `PointerConversion.Outside.layout_from_outside`, `cpp_parameter`, `cpp_result`, `c_to_void` | `Outside.lost_indirection`, `symbol_follows_the_type`, `c_from_void`, `cpp_void_is_directional`, `one_level`, `two_levels` | `pointer_conversions.csv`, 324 pairs: diagnostics of GCC and Clang in C17 and C++17 |
| `T[]` and `T[n]` | `DataObjects.copy_serves_both_iff` | `grown_table`, and the converse | No table |
| Alignment of an alias | `DataObjects.alias_alignment_exact` | The converse, and `raised_and_lowered` | `alias_alignment.csv`, 28 rows: layout on GCC and Clang |
| Symbol and version of an old program | `SymbolBinding.safe_iff`, `new_default_version_is_safe` | `rebound_version`, `dropped_version`, `swapped_labels` | `symbol_binding.csv`, 12 libraries: old and new programs run |

Already proved elsewhere, so not repeated:

- the address of `tab[i]` without the array bound: `RecursiveLayout.Path.same_span`;
- a client that cannot see a definition: `FieldOffset.opaque_never_broken`, and
  one that reads a moved field: `FieldOffset.fires_sound`;
- one parameter exchanged for another of the same representation:
  `FuncFragment.set_compatible_iff`.

Not modelled by these rules:

- volatile, restrict, references, member pointers, templates and the
  substitutions of a real mangled name;
- unions, bit-fields, packing, virtual bases and reuse of a base's tail padding;
- x87 and vector members, and arguments that find no free register;
- function pointer and derived-to-base conversions;
- libraries without symbol versions, interposition, `dlsym` and weak references;
- what an old client wrote into reserved bytes.

`passing_kept` is sufficient, not necessary: a neighbour of the same class can
keep an eightbyte's class although the new fields leave it. The proofs concern
the models. That the checker follows them is tested, not proved.

## Which campaign answers which question

| Question | Campaign | Pull request | Schedule |
|---|---|---|---|
| Does a finding follow from measurements, and is one missing? | [claim_campaign](CLAIM_VERIFICATION.md) | Full evidence | Four evidence lanes |
| Where was a fact lost? | [phase_campaign](CLAIM_VERIFICATION.md#where-a-fact-was-lost) | All pairs | All pairs |
| Does a small domain hold without exception? | [bounded_domains](CLAIM_VERIFICATION.md#small-domains-in-full) | In full | In full |
| Is a finding on the right entity? | [identity_campaign](GENERATED_EDITS.md) | In full | In full |
| What did nobody think of? | [generated_edits](GENERATED_EDITS.md) | 24 cases, seed 0 | Up to 400, new seed |
| Does the way of running change the answer? | [analysis_equivalence](CACHE_EQUIVALENCE.md) | G++ | Also Clang, longer walk |

## Not covered

- 433 kinds have no independent rule. Among them are `type_removed` and
  `type_added`, so a lost record is confirmed only through its functions. The
  generator found a missed `type_removed` by accident, beside another finding.
- Four rules have no compiled pair: `struct_field_offset_changed`,
  `struct_field_type_changed`, `struct_size_changed` and
  `symbol_version_defined_removed`. Reports state their `type_*` and node twins.
- PE, Mach-O, other architectures, build data and sources.
- SYCL device code. `AbiLean/SyclHostSlots.lean` covers the host interface and
  `AbiLean/SyclLaunch.lean` the launch requirements.
  `AbiLean/SyclEvolution.lean` covers the edits of a declaration, and
  `AbiLean/SyclDeviceInterface.lean` kernel arguments and names, images,
  constants, device globals and device functions as interfaces. No model covers
  what a kernel computes, or the layouts of native GPU images.
- A campaign that passes shows agreement on its cases, never correctness of
  others. Only the statements proved in `lean/` are general, and only about
  their models.
