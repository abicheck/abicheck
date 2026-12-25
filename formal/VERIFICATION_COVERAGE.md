# What the verification campaigns cover

Each row counts against a fixed total. The first group follows from the code,
and [a test](../tests/test_verification_coverage.py) keeps it current. The
second records runs with GCC 13.3, Clang 18.1 and CastXML 0.8 on Linux x86-64,
December 2026. "Before" is `main` at `9e13632417`.

## Declared scope

| Item | Before | Now |
|---|---:|---:|
| Finding kinds in total | 479 | 487 |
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
