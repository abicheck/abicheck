---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# A compatibility basis for Lean, ABIForge and abicheck

**Status** — The array-address pilot, B1 inventory, L1 path model, D1
detector audit and a separate SYCL profile are implemented for the
scopes below. The work queue lists the broader research goals.
The G1, D2 and S1 pilots now cover a six-factor GCC fixture, one raw
offset rule and three finite selection objectives. No full checker
campaign has been retired.

## Decision and scope

Investigate whether a finite set of **parameterized consumer operations**
explains every contractual failure in a stated profile. Keep sizes, indices,
names, paths and graph cardinality as parameters. A finite number of predicates
can take infinitely many arguments. This alone gives no finite bound on tests
of a Python implementation.

Start with replacement of one Linux x86-64 ELF shared object under SysV AMD64
LP64. Freeze the old client, track the loaded provider and retain the old
build as a control. Use C17 and C++17 first. Split profiles for compiler,
effective flags, library and runtime ABI, header frontend, and evidence on
each side. Use Itanium rules for C++ operations where applicable. Keep a
second experiment for recompiling unchanged source. Compile success does
not imply the same overload or constant. Candidate wheel audits have their
own direction and interpreter floor. Record libc explicitly when testing
loader diagnostics.

The unit of coverage is a rule, directed change, operation and profile with a
specific observation. Multiple rules may share a witness. A rule may require
several consumers, controls and contexts. The denominator comes from a
versioned rule inventory independent of the generator and checker. The
[Linux ABI inventory](abiforge-abi-inventory.md) supplies starting questions.
Retain its interactions, and the open subcases in
`abiforge/model/c_abi_l2_inventory.py`. Neither is a proof that the basis is
complete. Do not merge C source coverage, C++ source coverage, C ABI
transport and successful packaging into one percentage.

## Architecture now

| Owner | Responsibility and handoff |
|---|---|
| `formal/lean/AbiLean/CompatibilityBasis.lean` | Define observation, feasible domain and fault model. Prove sufficiency, state any lower bound in a named unit, and expose assumptions for transfer to an implementation. |
| `formal/lean/CompatibilityBasisExport.lean` | Emit representatives from the proved definition. Formal CI compares the export with `formal/fixtures/array_address_basis.csv`. |
| `abiforge/model/array_address.py` | Validate the schedule before compilation, embed it in concrete unsigned Row states and declare the consumer obligation. No checker or compiler output enters selection. |
| `abiforge/model/compatibility_basis.py` | Pair an obligation with an independent oracle result and a scoped checker outcome. The campaign retains raw evidence and configuration. |
| `abiforge/run/linux_map_layout.py` | Compile both sides, check layout assertions, verify the imported object and run the frozen client. Keep all directed comparisons by default. |
| `abiforge/checkers/array_address.py` | Project sizes and member offsets onto exact typed findings with units and multiplicity using the existing `FindingAssertion`. |
| `abiforge/run/abi3_wheels.py` | Apply the same assessment to a candidate wheel. Keep import and call evidence separate from the exact member findings and audit scope. |
| abicheck | Remain the system under test. Extract facts in `extract/`, match entities and detect changes in `compare/`, apply relevance and severity in `policy/`. Production imports neither ABIForge nor Lean. |

The nested `compatibility_check` assessment carries contract, operation, subject and oracle,
`oracle_matches`, a structured checker outcome and status. An unavailable
observation or inconclusive checker assessment gives `unknown`. A measured
oracle disagreement gives `oracle-conflict` even when the checker agrees
with the model. Preserve the raw checker outcome in either case. A passing
assessment means agreement for this assertion. The wheel runner still
requires complete member scope and matching findings. Its import probe
cannot independently certify Stable ABI membership. A build failure before
assessment remains a campaign failure. The new fields belong to experimental
receipts only. Public snapshots, verdicts, exit codes and the existing
ChangeKind ledger keep their meanings.

## First result and falsification test

For a fixed one-byte field and mathematical natural numbers, relative byte
position is `offset + i * stride`. Equality at indices 0 and 1 implies
equality at every index. No singleton fixed index separates every legal
pair. At any chosen index i the layouts (0, i+2) and (i, i+1) coincide
there. These are arithmetic facts. Machine representability, valid extents
and actual access must be established separately.

`observed_bits_iff` links this criterion to the existing Lean field-offset
rule and element-size comparison with complete, correctly matched bit
evidence. It leaves extraction, matching and policy to separate checks.

A second theorem concerns a Boolean detector of any change in this function.
Two faults ignore offset and ignore stride respectively. A simultaneous
change exposes neither. The minimum is two **transitions**, one per isolated
change. The export uses (0,2) → (1,2) and (0,2) → (0,3). Three concrete
states suffice. The client still reads four tagged values. Index count,
transition count, compilation count and checker comparisons are different
budgets.

`retains_faults` applies even to an infinite domain if representatives are
feasible, every feasible input has a selected representative with the same
key, and failure transfers to that representative for each named fault.
The last premise is open for abicheck. A detector that misses an address
change only when signedness also changes escapes both selected tests.
`tests/test_compatibility_basis.py` preserves this counterexample. This
blocks replacing the default matrix with the two witnesses.

### Reproduction and acceptance

From a checkout with the pinned Lean toolchain, GCC, G++, CastXML and the
test environment, run the following. Use a fresh output directory.

```bash
out=$(mktemp -d)
(cd formal/lean && lake build AbiLean.CompatibilityBasis)
(cd formal/lean && lake env lean --run CompatibilityBasisExport.lean) > "$out/basis.csv"
diff -u formal/fixtures/array_address_basis.csv "$out/basis.csv"
python -m abiforge.run.linux_map_layout "$out/c.json" --std c17 --cc gcc --address-witnesses
python -m abiforge.run.linux_map_layout "$out/cpp.json" --std c++17 --cc g++ --address-witnesses
pytest -q -o addopts='' tests/test_compatibility_basis.py tests/test_linux_map_layout.py -k 'not test_map_probes and not registry_clients'
```

The integration test independently rebuilds the full and selected matrices
for each available header backend. Require each selected row to equal the
corresponding full row including client values, findings and exact assessment.
The full domain has 12 states, 144 directed transitions and 12 identity
controls per profile. The selected report labels transfer unproved and
claims no full partition. Existing `--compact-clients` shares executions
only after byte identity and retains all checker comparisons. The
[wheel runbook](../abiforge.md) covers the Python control.

### Pilot measurements

On Linux x86-64 with GCC/G++ 14.2, the cross of C17 and C++17 with
CastXML 0.8.0 and Clang 19.1.7 gave four profiles. In each, the two
independently built witnesses agreed with their reference rows in the
144-transition campaign. The full runs also passed the stricter member
and size checks. The result covers eight sampled comparisons against
576 reference comparisons. The separate CPython 3.12 build and 3.9
floor experiment passed all three wheel fixtures, including the ordinary
extension that imports on its build interpreter despite failing the
requested Stable ABI condition. The tests reproduce these checks. These
observations neither establish a speedup nor discharge checker transfer.

## Integrated audit and first research results

Use a fresh output path in a checkout with the test environment activated.
The default run uses native Linux x86-64, GCC, C17, stripped ELF and CastXML.
The second command also runs the synthetic SYCL controls. No SYCL SDK is
needed for these controls.

```bash
python -m abiforge.run.operation_inventory > inventory.json
python -m abiforge.run.compatibility_audit results-c --sycl-host
python -m abiforge.run.compatibility_audit results-cpp --std c++17 --backend clang
```

Read `audit.json` in each result directory. Inspect `checks` for the
native reference, `layout.comparisons` for measured compiler facts,
`detector.trials` for the zero-based row IDs in the fault matrix and
`retention` for cases missed by each proposed schedule. A zero exit means
the reference checks succeeded. A lost fault blocks substitution even when
the experiment succeeds. The two scopes share the operation
`array-member-address`. The nested layout experiment and the detector
experiment use distinct fixtures. Neither is evidence of a detector run on
the other's inputs.

### B1 inventory

The six pilot operations link to 20 of 61 Linux questions (52 P0 plus
nine screening questions) and 12 of 193 C ABI families. The remaining
41 questions and 181 families have no pilot link. Existing candidate
campaigns and pending subcases remain visible. Removing a candidate
leaves the independent denominator in place. These counts describe links
only. The C ABI family inventory cannot answer the
[C language coverage question](abiforge-c-language-basis.md).

The same command prints a step × rule × kind matrix. A step is one kind of
contact between an already-built client and the library: loading the image,
binding a name, accessing storage, transferring a call, following class tables,
running a shared protocol, or using a compiled-in value. Each of the 40 local
rules belongs to one step. Every kind with a `BREAKING` default names its steps
in `abiforge/checkers/consumer_operations.py` and its rules in
`abiforge/checkers/operation_mapping.py`. The test compares the two tables, so
a wrong link in one of them shows up as a conflict. One person wrote both, so
their agreement is a consistency check, not independent evidence.

The execution oracle supplies the independent check. Every executed cell of
the edit matrix asserts that a client which failed did so at a step declared by
one of the reported breaking kinds (`unexplained_failures`). The oracle only
separates a loader failure from a later one, so it can refute a declared step
but cannot tell the later steps apart. A first run over the 480 runnable cells of the
default configuration (GCC 13, `-O0`, headers) saw clients fail in 109. It
found 10 cells that both tables had wrong: changed parameter types also change
the C++ symbol name, so the old client fails at the lookup, not in the call.
The pull-request tier then found one more: an object that stops sharing storage
with its alias still binds, and the client reads a stale value. The remaining
failures match the declared steps.

The matrix leaves these places open:

- Rules D3, E4 and R1 have only kinds with a non-breaking default.
- The compiled-in value step has no rule. The psABI and Itanium documents do
  not govern a constant copied into a client, so its four kinds
  (`enum_member_removed`, `enum_member_value_changed`,
  `serialization_tag_changed`, `var_lost_const`) rest on the checker alone.
- Three more breaking kinds report no rule: `var_became_const`,
  `type_became_opaque` and `opaque_invariant_broken`.
- 29 breaking kinds belong to other architectures, platforms, Python wheels or
  SYCL, which this inventory does not cover.

That every break falls into one of the seven steps is a hypothesis. A breaking
kind or an observed client failure that fits none of them refutes it.

Every client failure of the first run was reported by a breaking kind, except
one. After a scoped enum's type changed sign, an already-built client passing
-1 got 255 back, while `enum_underlying_signedness_changed` was an `API_BREAK`.
The kind is now `BREAKING`, like the same change to a parameter or a field.

### L1 proof and compiler challenge

`AbiLean.RecursiveLayout` models nonempty arrays and sequential records
with positive sizes and alignments. Typed paths carry valid indices.
For arbitrary finite depth, `Path.in_bounds` bounds a selected subobject
by its root. `Path.offset_from_steps` and `Path.same_span` show that the
preceding end and effective alignment at field steps, index and stride
at array steps, and final extent suffice for the byte interval. A
counterexample keeps outer size and alignment equal while moving a field.
The model assumes suitable scalar layouts and power-of-two alignments
for the ABI interpretation. Packing, overlaps, bit-fields, bases, lifetime,
overflow and by-value transport remain open.

Formal CI regenerates `formal/fixtures/recursive_layout.csv` from Lean.
The runner uses only alignment, count and index to construct declarations.
GCC 14.2 and Clang 19.1.7 agreed on size, alignment, offset and extent
for all seven examples in each of C17 and C++17, including byte offset
262208. A negative test changes only an expected offset and must fail
the comparison. These measurements check the selected concrete instances.

### D1 detector challenge

GCC 14.2 produced libraries for C17 and C++17, each with CastXML and
Clang header acquisition. All 144 directed comparisons per profile
matched the scoped checks at acquisition, raw comparison and policy.
The runner builds the frozen clients. The separate full layout campaign
above executes them. D1 injects corruptions into measured intermediate
outputs in memory. A missing fact triggers an inconclusive assessment.
Its detection counts as recognition of lost evidence.

| Injected corruption | Reference hits per profile | Hits among the two witnesses |
|---|---:|---:|
| Missing offset | 144 | 2 |
| Dropped member | 72 | 1 |
| Reversed values | 120 | 2 |
| Missing size | 96 | 1 |
| Offset suppressed on a simultaneous signedness change | 36 | 0 |
| Policy impact downgraded | 120 | 2 |

Adding the transition from unsigned tag at offset 0 to signed tag at
offset 1, with stride 2 throughout, recovered the sixth corruption
in all four profiles. This supplements the two pinned witnesses. The finite
minimum depends on the obligations preserved, as quantified below. The independent
stress controls cover 16-bit size truncation, a stale alias and a lost
qualifier. Historical failures retain a separate replay status. No
result here certifies arbitrary source mutations or authorizes pruning.

### G1. Minimum builds before compilation

`abiforge/model/configuration_basis.py` selects configurations directly
from six binary settings for the single-translation-unit C++ fixture.
The layout depends on enum width, packing and char signedness. The
dialect controls one overload. Optimization combined with disabled
RTTI controls the other. These dependencies come from the fixture and
the ABI assumptions. No reference rows enter selection.

| Observation required | Minimum builds | Lower bound |
|---|---:|---|
| Layout, dialect and the optimization × RTTI input pair observed separately | 8 | Each build has one of eight distinct layout and char results |
| Layout and both resolved symbol names observed together | 32 | Each build yields one of 8 × 2 × 2 distinct triples |

`AbiLean.ConfigurationBasis` proves coverage and minimum length for
each projection over all six-bit inputs. The joint schedule chooses
only 00 and 11 for optimization and disabled RTTI. It does not cover
all four spellings of that input pair. Formal CI regenerates the CSV
and the Python tests compare both ordered schedules with the export.

We regenerated all 64 rows with GCC 14.2.0 on x86_64-linux-gnu.
They matched the committed grid byte for byte. The replay checks every
predicted row, including the omitted ones. A negative test changes an
omitted row to another existing outcome, defeating a set-only check.
A different toolchain, extra flags or distinct provider and client
settings require new evidence. The integrated report always labels
this historical grid separately from the current native profile.

### D2. When an offset key loses a checker fault

For one already matched field, compare the raw
`TYPE_FIELD_OFFSET_CHANGED` rows from `_diff_type_field_pair` with
a frozen read at the old bit position. Check owner, field, direction,
units and multiplicity. On three qualified or unqualified subjects,
ten possible offsets per side and four signedness pairs, 864 moved
and 108 unchanged cases agreed. Another 228 lacked a known offset on
at least one side. The expected absence of a finding leaves the
underlying change unknown.

The 300 keys consisting of subject and ordered optional offsets had
no conflicting raw results. In 216 keys, the D1 multi-edit corruption
was detected for only some signedness pairs. Adding a signedness-change
bit removed these conflicts. For the modeled corruption,
`AbiLean.DetectorTransfer` proves why identical offset evidence alone
fails on a move and why the extra bit preserves detection for any
natural offsets. Its retention theorem requires a feasible representative
for every key. It does not prove that the Python implementation, extraction
or downstream policy factors through that key.

### S1. Minimum transitions after a checker replay

Count a directed comparison within one D1 profile as one unit. The
candidate set contains all 144 transitions, including identity controls.
The four recorded profiles gave the same minima. Row numbers below are
zero-based examples in the original order. Certificates use state pairs.

| Obligations | Minimum | Example rows |
|---|---:|---|
| Six D1 corruptions | 1 | 10 |
| Above plus isolated offset and stride changes, projecting away signedness | 2 | 1, 9 |
| Above plus both exact unsigned Lean witnesses | 3 | 1, 3, 9 |

Row 10 changes all three attributes, masking both abstract address
omissions. Row 9 moves the field and changes signedness without changing
stride. It cannot substitute for row 3 when the unsigned context matters.

The search branches on an uncovered obligation. For each proposed
minimum, an independent pass checks feasible witnesses and coverage, then
checks that no candidate satisfies two of the listed lower-bound obligations.
This proves both bounds against the recorded matrix. If a tight set of
disjoint obligations is unavailable or evidence is incomplete, the pilot
withholds the certificate. The bound assumes the measured hit sets.
It provides no guarantee for a different detector, historical regressions,
or the cost of builds. Full reference runs remain enabled.

### Reproduce the three pilots

```bash
python -m abiforge.run.configuration_basis --plan-only
python -m abiforge.run.configuration_basis
python -m abiforge.run.detector_transfer
python -m abiforge.run.selection_certificate results-c/audit.json results-cpp/audit.json
```

The last command reads the integrated reports created above and checks
the certificates without invoking a compiler or the search. The formal
workflow publishes the same reports in `compatibility-audit-castxml`
and `compatibility-audit-clang`, each with C17 and C++17 subdirectories.
Use `configuration_basis`, `detector_transfer` and `selection_certificate`
in each report to distinguish the three scopes.

### Independent check of the S1 minima

The Linux coverage map job runs a second check for each backend after
uploading the reports. To repeat it with Python 3.11 or newer, unpack
one backend's artifact into `results/` and supply the matching backend.

```bash
python -I -S research/standard-space/compatibility-basis/verify.py \
  --backend castxml results/c17/audit.json results/c++17/audit.json
```

The script uses only the standard library. It reconstructs the three
objectives from the measured detection rows, directed states and two
fixed Lean examples. For each proposed set it checks coverage and tries
every smaller subset of the 144 transitions. For a three-row claim this
includes the empty set, 144 singletons and 10,296 pairs. A smaller cover
fails the job and identifies the rows. This check accepts witnesses of
up to three transitions and assumes the recorded fault observations.
It does not use the optimizer or the certificate's disjointness argument.

### Linux release calibration (E1, E2, N1, N2, D3, M1)

Run both commands on Linux x86-64 with GCC, G++, binutils, matching CPython
development headers and the two header frontends installed.

```bash
python -m abiforge.run.linux_calibration /tmp/release-castxml.json --backend castxml
python -m abiforge.run.linux_calibration /tmp/release-clang.json --backend clang
```

The primary input on **both** sides is an optimized, stripped shared library
and its public header (L2, B+H). GCC builds C17 and C++17 providers with
`-O2 -g0 -s -shared -fPIC`.
The runner checks the ELF sections, actual AST producer, header exclusions and
debug channels. Each provider pair is built once within a run. L0 omits
both headers. L2-L0 supplies only the old header and L0-L2 supplies only the
new header. The scanner receives no source, build database or consumer. Each
CI backend publishes `calibration.json` and `l2-smoke.json` in its
`linux-calibration-*` artifact.

| Family | Break | Compatible control | Independent observation |
|---|---|---|---|
| Pointer to record | Move a field of a caller-allocated record | Same edit behind a library-owned handle | Compiler offset assertions and a frozen handle client |
| Nested C array | Grow the element and move a field | Fill padding | Element stride and offset of the second element's field |
| C callback | Change an int argument to double | Spell out signed int | Compiler type assertion and SysV INTEGER/SSE classes |
| Nested C++ template | Add an instance member | Add a static member | Template size and displacement of the next member in the caller's object |
| C++ virtual dispatch | Swap virtual declarations | Swap nonvirtual declarations | Itanium member-pointer slot offsets and calls with matching headers |
| C symbol | Drop an export | Drop a static function | Dynamic exports from nm |
| Calling convention | Change SysV to Microsoft x64 | Spell out SysV | First integer argument register in the machine code |
| Packed enum | Append 256 | Append 255 | Enum width and the following field's offset in a by-value record |
| Python consumer | Remove the C entry point | Preserve it with a forwarding wrapper | Load a frozen CPython extension against each provider |

The mixed release removes the export and grows the opaque record. Require
a removal on `legacy` and forbid blaming `Row`, `get_row` or `read_b`. A correct
release verdict can still fail attribution. The generated `EntityClaim`s
declare their own evidence requirements independently of the checker catalog.
A failed build, witness or evidence check stops the run. No such failure
can contribute a true negative.

The JSON reports TP, TN, FP and FN for decidable verdicts, separate counts
for limited evidence, unsupported blocks, unknown answers and risk verdicts,
and the outcome of each scoped claim. A binary break needs BREAKING. Either
BREAKING or API_BREAK blocks a compatible control. Risk is allowed on controls.
The primary profile contains ten breaks (including the mixed release) and
nine compatible controls. The 30 entity claims also check that the virtual
change names both slots and the interface. The two controls that add fields
can produce risk diagnostics, which remain visible in the report.

**Asymmetric evidence.** For these two-sided claims the runner scores only
facts available on both sides. Keep the raw verdict and the individual
inputs even when the intersection is just B. Each of L0, L2-L0 and L0-L2
leaves seven breaks and seven controls undecided in this sample. The mixed
verdict stays decidable while its three handle claims become unknown. Read
`limited_breaks` together with FN when assessing end-to-end coverage.
Four separate negative probes request a malformed header on either side,
alone or alongside a good header. The frontend must explicitly exclude it
or report its parse failure. A failed or partial scan has no effective
profile and contributes no TP or TN. These probes exercise acquisition
and are kept separate from the 76 release comparisons per backend.

#### What the three-case minimum preserves

Run a quick check of the evaluator before the full campaign.

```bash
python -m abiforge.run.linux_calibration /tmp/l2-smoke.json --l2-smoke --backend castxml
```

`AbiLean.CalibrationSelection.minimum_l2` proves the minimum number of
directed comparisons at a fixed L2 profile for two requirements. Keep
one pure break, one pure compatible control and one mixed case. Retain
the union of six seeded response faults (always blocking, always clean,
always unknown, treating all records as public, ignoring pointer-reached
records and attributing a break to the wrong entity). One comparison
has exactly one polarity. The three exported witnesses cover all six
faults together. Missing evidence interpreted as removal is a seventh
fault exercised outside symmetric L2.

Before any compilation, `abiforge/run/calibration_selection.py` checks
the Lean export against the current claim inventory and synthetic answers.
It tests all 191 subsets of size zero, one or two among the 19 cases.
CI regenerates `formal/fixtures/calibration_selection.csv` from
`CalibrationSelectionExport.lean` and checks for drift. The smoke run
builds only `record/break`, `record/control` and `mixed`. Its JSON lists
the 16 omissions. The theorem concerns this evaluator projection only.
Requiring each family and polarity gives 19 distinct keys and a lower
bound of 19 by `minimum_for_keys`. The default run therefore retains
every case. The S1 transition minima concern a different domain.
These experiments give no population false-positive rate or proof of
language completeness.

### Prebuild reduction inside Linux L2 layout families

For the widths below, ABIForge can choose **14 of 66 directed comparisons**
before starting a compiler. This separate experiment keeps the earlier
19-case calibration intact. Each variant inserts a `char` array of width
`w` (1 through 11). Repeat each family for arrays of 2 and 5 elements.
Both versions use stripped Linux x86-64 providers and public headers,
with the same native release settings as the L2 calibration above.

| Edit | Widths represented together | Widths to compile per count |
|---|---|---|
| C17, insert after a one-byte tag and before an int in each leaf | 1–3, 4–7, 8–11 | 1, 4, 8 |
| C++17, append instance storage after an int in each `Box<int>` | 1–4, 5–8, 9–11 | 1, 5, 9 |
| C++17, add inline static storage to the template | 1–11 | 1 |

For example, in C the first three added bytes fit in the old padding.
The fourth moves the int from byte 4 to byte 8 and increases the element
stride from 8 to 12. A consumer reading the final int of a five-element
packet now uses byte 60 instead of byte 40. In C++ the tail follows the
whole array. Static storage contributes no bytes to each object.

`AbiLean.FamilyReduction` preserves the family, array count, element stride,
consumer byte offset and packet size. For positive widths, `same_class`
and `least_width` characterize the first representative using four-byte
alignment. The layout model assumes valid extents and compiler acceptance.
`covers` and `minimum` certify the bounded schedule. Its 14 distinct keys
require at least 14 comparisons. This minimum counts directed comparisons
under that key, with fixed compiler and frontend. Reusing identical baseline
sources within each run gives 18 provider builds in reduced mode and 70 in
full mode, including four baselines in each. Consumer probes are additional.

#### Testing the transfer to abicheck

Lean's `transfer` requires that the observation depend only on the key.
`width_sensitive_fault` gives a counterexample for a checker that fails
only at width 2. For this finite domain `replay_iff` makes comparison with
the representative necessary and sufficient for preserving the set of
answers per key. Changing the checker, toolchain or evidence calls for
a new replay. The checked-in CSV is generated by `FamilyReductionExport.lean`.

```bash
python -S -m abiforge.run.family_reduction /tmp/plan.json --mode plan
export PYTHONHASHSEED=0
for backend in castxml clang; do
  out="/tmp/families-$backend"
  python -m abiforge.run.family_reduction "$out/reduced.json" --mode reduced --backend "$backend"
  python -m abiforge.run.family_reduction "$out/full.json" --mode full --backend "$backend"
  python -I -S research/standard-space/compatibility-basis/verify_families.py \
    --backend "$backend" "$out/full.json" "$out/reduced.json"
done
```

Plan mode uses only Python and the exported table. The reduced run needs
no full-run data. CI runs both in separate processes and publishes their
JSON under `linux-l2-families-*`. The standalone verifier reconstructs
the classes by adding padding one byte at a time. It checks compiler and
evidence identity, typed size and offset values, verdicts, finding multisets
including values and attribution, and applicable seeded faults. Every
omitted input must agree with its representative in the full run and the
independent reduced run.

The verifier separately checks that the reduced run visits every measured
Python line from the full run. The trace covers functions on the calling
thread in the checker, detectors, comparison and policy modules selected
by `abiforge/checkers/calibration_lines.py`. Run without a debugger or
other trace hook. This measures the union of lines exercised by the
campaign. Branches, native extraction, invocation counts and future
checker defects remain outside that guarantee. Keep the full campaign
when the verifier reports a difference and split the affected class
before using a smaller schedule.

### Auditing the Linux L2 diagnostic list

Run the checklist from the repository root on Linux x86-64 with GCC/G++,
Clang, CastXML and GNU binutils. GCC must support AddressSanitizer and the
linker must support i386 and x32. The architecture transitions use small
freestanding DSOs without a target libc. No foreign binary is executed.

```bash
for backend in castxml clang; do
  python -m abiforge.run.l2_checklist "/tmp/checklist-$backend.json" --backend "$backend"
done
```

The denominator consists of the 99 default BREAKING kinds in the native
single-library corpus scope with a declared observable B+H alternative for
C or C++ on x86-64 ELF. It includes changes away from that platform. SYCL
has its own profile. The runner compares this query to the fixed list in
`abiforge/model/l2_checklist.py` and stops on drift. A taxonomy count measures
diagnostic reach. It cannot establish the completeness of the ABI inventory.

Each entry names a concrete edit and subject. The registry runs the existing
operator expectation and execution oracle, including mandatory singleton
`any_of` groups. Operators use GCC at `-O2` in C17 or C++17, except for the
C23 Clang producer for `_BitInt` and the GCC C++20 `char8_t` case. The driver
strips and checks for debug sections. Seven additional experiments use
`-O2 -g0 -s` and check the ELF header, storage addresses, dynamic symbols,
vtable extent or runtime dependency independently. Both sides must retain
their public headers and the requested frontend without debug enrichment.

A private implementation change is the compatible control for each seed,
configuration and contract. The same control can serve multiple edits.
A blocking verdict or a targeted finding on that control fails the check.
The empty version node case requires the removal finding while allowing
a compatible or risk verdict because the node had no users.

Both CI jobs publish `linux-l2-checklist-<backend>/checklist.json`. Read
`diagnostics` for per-kind status and follow its `case` into `experiments`
for verdicts, finding subjects and independent evidence.

| Status | Interpretation |
|---|---|
| `matched` | The edit produced the required kind on its subject with a passing control. |
| `alternative` | A specified sibling finding explains this witness. The requested kind receives no credit. |
| `dependency-closure` | Resolving an unprovided import required the extra DT_NEEDED closure. |
| `failed` | The build, evidence, oracle, verdict, attribution or control failed. The command exits nonzero. |

#### Interpreting the eight remaining witnesses

Read the `matched` count as exact diagnostic coverage. Count `alternative`
separately when asking whether a particular edit was diagnosed. Several
entries can describe the same change. Adding the two counts gives a count
of explained checklist entries, with no claim about independent failure
modes. The `details` arrays in each experiment preserve repeated findings,
member names, raw values and individual impacts.

| Requested diagnosis | Required evidence for this example |
|---|---|
| `FUNC_LIKELY_RENAMED` | The exact pair `r_run` → `mylib_r_run` plus removal and addition. Both headers are present. Code and the public C signature corroborate the prefix. The old client still fails to bind. |
| `STRUCT_SIZE_CHANGED` | `TYPE_SIZE_CHANGED` on `point`, 8 → 16 bytes |
| `STRUCT_ALIGNMENT_CHANGED` | `TYPE_ALIGNMENT_CHANGED` on `point`, 4 → 8 bytes |
| `STRUCT_FIELD_OFFSET_CHANGED` | `TYPE_FIELD_OFFSET_CHANGED` on `point.y`, 4 → 8 bytes |
| `STRUCT_FIELD_TYPE_CHANGED` | `TYPE_FIELD_TYPE_CHANGED` on `point.x`, `int` → `long long` |
| `STRUCT_FIELD_REMOVED` | `TYPE_FIELD_REMOVED` on `rec.tag` |
| `VIRTUAL_METHOD_ADDED` | `TYPE_VTABLE_CHANGED` puts `Widget::more` before `read`. The export appears and the vtable grows from 24 to 32 bytes. The fallback defers to the evidenced transition. |
| `IMPORTED_SYMBOL_UNPROVIDED` | Only a complete dependency closure establishes that no provider supplies `kdep_missing`. |

For the five public C layout changes the header detector reports layout quantities
in bits. The `STRUCT_*` detector reads debug layouts in bytes. Run
`pytest -m integration tests/test_abiforge_debug_layout_contracts.py` to
cross-check these five correspondences on separate builds. Only the
independent oracle uses DWARF in the stripped comparison. A public field
removal identifies the member without claiming its former type. Private
records and compiler packing flags absent from the headers are outside
this equivalence.

Inspect `experiments["c_elf/import_left_unprovided"].evidence.closure_replay`
for a controlled change of installation. The root ELF, header and executable
stay byte-identical. A rebuilt provider still loads. With its export removed,
the same executable fails to load, while B+H alone still observes identical
inputs. A missing provider file gives `RUNTIME_NEEDED_UNRESOLVED` with
`--follow-deps`, leaving the import unresolved. This companion experiment
never increases the B+H count.

Both checklist jobs require `FUNC_DELETED` for the exact public method.
When CastXML omits the declaration, its optional Clang pass can recover
the explicit deletion in the same public class. The checklist runs with
Clang installed. A standalone scan without that evidence still reports a
lost export as `FUNC_REMOVED`.

An execution result of `non-observable` means the particular client did
not exhibit the expected break. Keep it separate from a client reporting
`binary-break`. Multiple diagnostics can share a witness. Neither result
identifies a unique cause for every finding. The checklist neither proves
a minimum nor replaces the paired release calibration or full layout replay.

### Mixed argument transport and hidden layout flags

The Linux L2 checklist also publishes `mechanisms.json`. Run the independent
experiment on Linux x86-64 LP64 with GCC and one header frontend at a time.

```bash
PYTHONHASHSEED=0 python -m abiforge.run.l2_mechanisms /tmp/replay.json --backend castxml
PYTHONHASHSEED=0 python -m abiforge.run.l2_mechanisms /tmp/smoke.json --backend clang --reduced
```

The transport experiment varies the number of leading integer arguments
from zero to six and doubles from zero to eight. A C17 record containing
an unsigned byte and a double follows, then a long and a double. Under
SysV AMD64 the natural record needs one register in each bank. Failure
to reserve either returns both to their previous state. Packing misaligns
the double and forces memory. The two trailing values reveal which bank
still has room.

`AbiLean.MixedTransport` proves **seven representatives are necessary and
sufficient for the 63 points** when observing register versus memory for
the record and each trailing value on both sides. The key omits absolute
register indices. Python checks the committed export before compilation.
The native probe checks the actual slots by capturing registers and stack
words at function entry. Each caller uses its matching header. No call
crosses incompatible signatures.

The full job executes representatives first, then the remaining points.
It requires an attributed offset change for `Item.value` and a clean
`long` to `signed long` spelling control. It rejects any difference in
typed observations within a class or additional traced comparison and
policy lines outside the representatives. This tests the condition of
the Lean transfer theorem on one checker build. It gives no guarantee for
other inputs, branches, compilers or versions. The reduced job skips this
transfer test and always runs the following two layout experiments.

| Provider edit | Independent measurement | L2 expectation |
|---|---|---|
| Add a negative enumerator at eight positive limits, default or short enums | GCC measures storage width and tail offset in both builds | An ADR-095 risk on `Mode` for both builds exactly where the short build moves the tail. Other limits stay compatible. |
| Pack a public record to 1, 2 or 4 bytes | GCC measures record size and field offset | A shrinking exported object requires a size finding on `data`. Unchanged layouts and opaque handles stay clean. |
| Pack the same public record accessible only through pointers | The field moves from byte 4 to 1 or 2 with an unchanged public header | Require a single ADR-095 risk on `Row.value` attributed to `read_value`. Silence, a blocking verdict and a risk on another entity all fail. |

The scanner receives only the stripped shared object and public header.
The compiler probes and hidden build switches remain with the experiment.
For each pointer or opaque pair, ABIForge links a client once against the
old release. The provider getter returns 42 on both sides. Where the public
record definition is available, the client also samples one byte at the old
offset. This byte lies inside both objects and changes from 42 to 0 only for
the two packing changes. The opaque client accesses the object solely
through the provider. A tenth pair changes the getter implementation while
preserving both observations. The ten packing pairs require two exported
object breaks, two pointer risks and six clean controls per frontend.

The checker uses the paired ELF load offsets and public layout facts described
in [ADR-095 D6](../adr/095-header-layout-without-build-flag-evidence.md).
A confirmed client failure in this experiment earns detection credit only at
risk severity for an otherwise unverified pointer layout. Consumers of older
snapshots should re-dump both versions to collect the new optional fact.

### SYCL profile

See the [SYCL coverage plan](abiforge-sycl-coverage.md) for campaign
owners and toolchain requirements. The audit indexes ten consumer
operations. With `--sycl-host` it also records the raw receipts of 31
image and 18 PI/UR checks. Linked controls include a 32-to-64-bit kernel
parameter change, truncated image, lost entry and unreadable adapter.
Inspect the exact row IDs under `sycl.host_controls`. An expected unknown
is a successful uncertainty check. It leaves the underlying coverage
question open.

Keep host headers, device headers, image metadata, captured argument
transport, device linkage, launch constraints and runtime resolution
separate. Host offsets cannot certify device layout. Actual device runs
need their own compiler, target, backend, driver, selected image and
consumer observations. A missing toolchain cannot close an obligation.

**Next SYCL assignment.** Replay the indexed DPC++ host-only and device-only
header edits, then compare the frozen capture and work-group controls on
an OpenCL CPU device. Cross-check kernel metadata before dispatch. Keep
an unchanged body-layout control and record the selected device. A
metadata-only or wrong-device run must leave execution open. Treat
AdaptiveCpp and CUDA as independent profiles until their respective
observations have been related to the same operation.

### Linux upgrades with frozen clients and build options

Use `upgrade-summary.json` from each Linux L2 checklist job to decide which
experiment to inspect. Its sections measure different populations. A score
across sections would count the same break more than once.

| Question | Receipt | Unit |
|---|---|---|
| Did the old consumer demonstrably fail? | `checklist.json` → `client_coverage` | Distinct library pairs, including a separate ELF-only category |
| Which switches merit a client? | `inventory.json` | Compiler help spellings and individual ELF probes |
| Did the checker detect a broken layout under this evidence? | `flags.json` | Replacements of a single baseline per producer |
| Do installed consumer flags resolve otherwise indistinguishable layouts? | `packages.json` | Real release comparisons with paired pkg-config files |
| Does the old Python extension still work? | `wheel.json` | Four library upgrades per frozen wheel |
| Which named exports matter to clients? | `product/receipt.json` | Recorded installations, projected withdrawals and fresh C ABI runs, separately |

**Clients.** The 99 diagnostics share 88 experiments. Preserve the generic
consumer and run targeted clients on a frozen set of 24 pairs, regardless
of the current diagnosis. Eight lost C++ imports and one changed bit-field
read break old executables. Ten source clients require recompilation checks,
including registration through function pointers and explicitly typed
C++ results. Five pairs demonstrate layout changes only. The combined
view counts the strongest observation per pair. It includes the import
whose diagnosis needs the dependency closure. A passing call exercises
one use and cannot establish compatibility for every consumer.

**Options.** Each of GCC and Clang gets 17 C++17 probes. These include
libstdc++ ABI macros, architecture-dependent declarations, RTTI, visibility
and linker export controls. Rejected builds remain visible, including a
throw with exceptions disabled and unavailable LTO plugins. A spelling
counts once if a value was measured, even when several macros use the same
switch. The historical join requires matching compiler identity and target.
Neither an advertised spelling nor an ELF delta grants checker credit.
The separate C17 calling-convention experiment measures the register result.

**Packet.** Hold the client and baseline fixed. Cross optimization
(`-O2`, `-O0`), packing (default, 1, 2, 4), short enums and short wchar
under each producer. Both optimization modes use stripped providers and
`-g0`. These are the full Linux x86-64 replay counts per frontend on
GCC 14 and Clang 19, with risk kept separate from definite verdicts.

| Evidence | True breaks | Missed breaks | Clean controls | False breaks | Risk |
|---|---:|---:|---:|---:|---:|
| L0, binary | 48 | 8 | 8 | 0 | 0 |
| L2, binary and public header | 48 | 8 | 8 | 0 | 0 |
| L2 with exact header options | 56 | 0 | 8 | 0 | 0 |
| L3 with compilation database | 56 | 0 | 4 | 0 | 4 |

The eight L2 misses share a mechanism. With short wchar the tail moves
from byte 12 to 10 in a 24-byte packet. For every such replacement, a
compatible producer with different permitted payload data yields identical
ELF and header bytes. Both produce a zero for the old client's last read.
Clients compiled to match each provider read 119 and 0 respectively.
A deterministic decision on these inputs cannot separate them without
an additional fact. The compatible twins are extra controls outside the
64-row denominator. Explicit options describe the header environment.
The L3 run separately ingests the producer compilation database.

**Installed contracts.** Package each stripped provider with its public
header and a pkg-config file advertising the consumer options. The public
`compare` command detects all 56 breaking replacements with the expected
bit offsets on `Packet::tail`. Both frontends leave the eight compatible
replacements and eight separate byte-identical controls clean. Each replay
checks the selected frontend, binary digest, compiler arguments and process
exit code. The additional package metadata is part of this experiment.
The binary-plus-header result above stays unchanged.

**Minimum.** `formal/lean/AbiLean/UpgradeFlags.lean` proves that 11
representatives per producer are necessary and sufficient for these 32
layout profiles, including all faults local to a layout. The Python check
recomputes every layout and validates the CSV before building. For a fixed
producer and frontend the full replay compares the frozen output and
checker observations within each class. Retaining mutant detection requires
stability of both the checker and the mutant. An optimization-specific
fault is a counterexample. L3 can report a packing switch even at identical
layout, so the reduction loses evidence there. Use `--reduced` only for a
quick sample. It leaves transfer unknown. CI runs the full grid.

**Product scope.** A real NumPy C extension is built into one wheel and
reloaded in fresh Python processes. It exercises a lost import, a same-size
field reorder, an optimization change and a visibility-preserving wrapper.
The checker receives only the replaced C library and header. The NumPy
version stays fixed. Go, Fortran and Rust providers expose C interfaces to
frozen C clients, each with a break and a private-layout control.

The oneDAL ledger checks committed evidence from three releases, including
12 CPU and 18 SYCL OpenCL CPU replays. It keeps 3,521 baseline CPU obligations
separate from client load success after a SONAME change. The fresh Linux
tests project six CPU and four DPC++ symbol withdrawals into small providers
and check which clients stop loading. They exercise binding only. Repeating
SDK execution or measuring GPU behavior requires a separate installation.

Run from the repository root with the checklist dependencies, Go, Rust,
cbindgen, gfortran and Python development headers. Install `build`,
`setuptools>=70`, `wheel` and `numpy>=2,<3` in the wheel interpreter.
The wheel command also accepts a separate interpreter via `--python`.

```bash
set -e
for backend in castxml clang; do
  out=$(mktemp -d)
  python -m abiforge.run.l2_checklist "$out/checklist.json" --backend "$backend"
  python -m abiforge.run.upgrade_inventory "$out/inventory.json"
  python -m abiforge.run.upgrade_flags "$out/flags.json" --backend "$backend"
  python -m abiforge.run.upgrade_product "$out/product" --backend "$backend" --foreign go --foreign rust --foreign fortran
  python -m abiforge.run.upgrade_wheel "$out/wheel.json" --backend "$backend"
  python -m abiforge.run.upgrade_packages "$out/packages.json" --backend "$backend"
  python -m abiforge.run.upgrade_summary "$out" --backend "$backend"
done
```

## Target: one contract per consumer step

The end state for one profile (Linux x86-64, SysV and Itanium, frozen client)
is a short list of contracts instead of a list of change kinds. A contract
names the facts an old client takes from the old library at one step. It says
that the client keeps working exactly when those facts are equal. A change
kind then only names a finding for the reader, and its verdict follows from
the contract. A language feature or a build option matters only through the
facts that it changes.

Each contract closes in four parts:

1. **Statement and proof.** Lean states the client's reading of the slot and
   proves which facts decide it, with no bound on sizes or widths.
2. **One owner in abicheck.** One function answers the question. Every
   carrier and evidence lane calls it, and exceptions by width, carrier or
   spelling are removed.
3. **A client that disagrees.** A frozen client runs against the new library.
   The verdict has to equal the client's answer in every carrier.
4. **A second reader.** A small checker outside abicheck repeats the
   comparison from the facts of both sides, so a compatible answer does not
   rest on one implementation.

| Contract | Steps | 1 | 2 | 3 | 4 |
|---|---|---|---|---|---|
| Integer slot (`ScalarSlot.lean`, `SlotReading.lean`) | storage, call | proved at every depth | every carrier, also behind pointers and references, in arrays and callbacks | `tests/test_scalar_slot_rule.py` | open |
| Array address (`CompatibilityBasis.lean`) | storage | proved | open | pilot | open |
| Record layout (`RecursiveLayout.lean`) | storage | proved for sequential records | open | bounded fragments | open |
| Argument and return registers (`FuncFragment.lean`, `RetFragment.lean`) | call | proved for the closed fragments | `model/call_interface.py` | bounded fragments | open |
| Name and version binding | load, bind | open | open | matrix | open |
| Class tables | class tables | open | open | matrix | open |
| Shared protocols | protocol | open | open | matrix | open |
| Compiled-in values | compiled value | open | open | matrix | open |

The integer slot shows why the order matters. `abi_equivalent` ignored the
sign from 8 bytes up, because the register image is the same. The image is the
same at 4 bytes too, where the sign change was a break. The proof has no width
in it, and one stored value, -1, finds every sign change at every width. The
client confirmed it from 1 to 16 bytes, so the threshold was a wrong verdict
and not a special case.

The same rule holds behind any derivation (`SlotReading.lean`), so
`compare/slot_reading.py` applies it to pointees, array elements and callback
signatures. The old client confirmed eight C and five C++ carriers, and found
one gap that the unit tests had missed: frontends print a pointer to an array
as `long[2]*`, which the type parser did not read. A retype that old binaries
read alike is a source break there, because the derived type is another type.

Three exceptions remain in this contract. Two different typedef names stay a
break unless the public headers show that the aliases carry no attribute. A plain `char`
whose sign no evidence states equals only itself. Outside ELF x86-64 a nested
type proves nothing.

Some premises stay assumptions in every contract: the ABI documents, the
compilers that follow them, and the extraction of facts from artifacts. They
are tested, not proved. Behavior behind an unchanged signature, source
compatibility and evidence missing from the inputs are outside the target.

## Work queue and ownership

Each ID is a separate branch brief. Use `feat/abiforge-<id>` with a lower-case
ID. Assign one owner per branch. Only the integration owner edits shared
indexes, the aggregate Lean imports and CI wiring after accepting each
module. A counterexample with a minimized fixture and a corrected scope is a
valid research result. Keep unsuccessful trials with their reasons.

| Wave | Independent branches | Join condition |
|---|---|---|
| 1 | B1 inventory, L1 layout, D1 detector audit, C1 C rules, X1 C++ rules, F1 wheels, F2 extension, F4 producer indexing | Stable rule IDs, a reviewed observation per pilot and reproducible controls |
| 2 | L2 contexts, G1 build options, C2/C3, X2, F3, F4 reverse direction, F5 | Explicit applicability, overlap and transfer gaps per operation |
| 3 | D2 checker refinement, S1 planner, P1 product replay | Certificates checked independently and held-out fault retention measured |

The [C language branches](abiforge-c-language-basis.md) own C1–C3. The
[foreign consumer branches](abiforge-foreign-consumers.md) own F1–F5.
An agent can start any independent brief from the named files. Return a
tested change, a receipt or reproducible experiment, unresolved assumptions
and any counterexample to the integration owner. No branch may promote an
empirical result into a theorem.

### B1. Inventory and accounting

Own a new machine-readable operation index under `abiforge/model/` and a
reader under `abiforge/run/`. Cross-reference the Linux obligations,
C ABI family IDs, normative sources and existing C++ scenario IDs. Start
with address computation, argument and return transport, name resolution,
and symbol-version requirements. Include simultaneous changes and one
stateful protocol such as initialization followed by destruction. Preserve
direction, entity path, consumer and effective profile. Map detector kinds
in a separate many-to-many adapter table, including unclassified kinds.
Keep the existing single owner per C ABI family intact.

Validate uniqueness, references and completeness against independent lists.
Deleting an operator must increase the open count. Removing a detector must
leave the oracle unchanged. A missing receipt or profile mismatch must never
raise coverage. For every claimed merge of two mechanisms provide either a
proof of mutual implication in the profile or a distinguishing experiment.
Publish evidence of overlap before asserting independence or minimality.

### L1 and L2. Prove scalable layout rules

L1 owns a new Lean module alongside `Layout.lean` and `CompatibilityBasis.lean`.
Define scalar, nonempty array and ordinary sequential record constructors,
positive alignment, round-up and field paths. Prove by induction which
summaries determine the address of a selected subobject at arbitrary valid
depth. Include the member extent and bounds. Instantiate separately with
the C and C++ layout assumptions. Exclude unions, overlapping subobjects,
bit-fields, virtual bases and machine overflow pending dedicated rules.

L2 consumes L1. Challenge each summary under embedding, changed packing,
tail padding and call transport. Reproduce the late offset cancellation
from the [reduction experiments](abiforge-space-reduction-research.md).
Equal size with different alignment and equal layout with different call
classes must remain distinguishable. Prove each admissible context preserves
the summary or return a counterexample. Cross-check with both compilers,
including deeper held-out paths and large counts using compile-time
assertions without allocating huge objects. Require distinct receipts for
measurements, model predictions and implementation checks.

### X1 and X2. C++ source rules and context

X1 owns a side index to `research/standard-space/single-factors/grammar.csv`
and `grammar-evidence.json`. For a pinned C++17 profile split productions
into alternatives, semantic rules, use sites and preserving controls.
Begin with adjusted parameters, lookup, overload choice and lifetime.
Separate an indexed runner from a successful replay with tool versions and
artifacts. Reconcile existing paired CSVs by edition and edit identity.
Hold the binary name stable in one lane so a lost export cannot mask a
missed type change.

X2 consumes X1 and the callable Lean modules. Prove equivalence of selected
forms under explicit contexts. Challenge it with array inner bounds,
callback exception specifications, alias hiding, dependent names and
changed overload sets. Preserve direction and a silent change of selected
entity even if both source clients compile. For arbitrary instantiation
or evaluation outside the fragment return an open obligation. Do not infer
coverage across editions or translation units.

### G1. Derive feasible configurations before builds

Own a companion to `configuration_grid.py` in the single-factor experiments
and a Lean dependency model. Derive effective flags including precedence,
feature gates and both consumer and provider contexts. Start with the six
binary factors. Derive the 8 separate and 32 joint observation schedules
without reading the 64-row reference, then replay the withheld reference.
Challenge optimization × RTTI, nested packing and short enum × call
transport. Keep flag spellings when a frontend can distinguish them.

Recompute feasible pair coverage after `row_to_cell` repairs and exclusions
in `abiforge/run/tiers.py`. Report impossible, missing toolchain and
unexecuted separately. Preserve unknown interactions. No tier change until
the omitted cases have transfer evidence. A changed toolchain, command,
fixture, environment dependency or projection invalidates empirical reuse.

### D1 and D2. Locate and preserve checker failures

D1 owns differential tests at three seams. Compare compiler facts with
acquired snapshots, typed snapshot pairs with raw detector findings, and
those findings with policy output. Use `abiforge/checkers/abicheck.py`,
`abicheck/compare/type_map_pair.py`, `tests/_detector_mutations.py` and the
regression manifest. Keep historical faults separate from modeled faults.
Inject dropped member, swapped direction, truncation at 16 bits, lost
qualifier, stale alias, missing evidence and multi-edit masking. Include
nonbreaking and absent-evidence controls. Record a fault-by-test matrix and
minimize each lost distinction. A successful verdict with the wrong member
or unit fails.

D2 consumes D1 and L1. For one predicate at a time document what its
implementation reads. Prove factorization through a key where possible.
Otherwise retain the full checker lane and label transfer experimental.
Prove equivalence of a predicate and its implementation before claiming
implementation correctness. Use exact input identity only with all
relevant provenance and settings fixed. Route demonstrated defects to
their owning abicheck layer with a failing regression. Keep missing
extraction evidence distinct from a comparison or policy defect.

### S1 and P1. Selection and product relevance

S1 consumes B1, G1 and D1. Optimize one cost unit at a time. Generate
candidates on demand for uncovered obligations. Start with a small finite
instance where exhaustive search supplies an independent optimum. Validate
membership, coverage and a lower bound over **all feasible candidates**.
An optimum over just a proposed pool stays pool-relative. If a solver is
used, independently check its certificate. Keep a feasible upper bound
when proof of minimality times out. Compare builds, snapshots, executions,
checker calls and elapsed time separately.

P1 consumes B1, D1 and F2. Replay a versioned native library profile from
`research/onedal-coverage/` and a frozen Python extension. Enumerate
dependencies on both sides. Keep provider and member identities, selected
variants and unresolved edges. A green member cannot cover another member
or an absent platform. Attribute the largest open obligation groups and
use measured frequency and cost to order the next experiments.

## Release gates and stopping rules

Report independently per profile the applicable denominator, generated
witnesses, oracle-confirmed observations, observable assertions, exact
passes, misses, unexpected findings, unavailable and unresolved cases.
Report proof coverage by scope and unit. Report detected faults over
detectable faults in the declared model, and separately historical
regressions retained over those caught by the reference. Count shared
witnesses once per obligation. Keep the reason and denominator when a
percentage cannot be established.

First run all new selectors alongside the reference. Reject a selector that
loses any in-scope counterexample, changes attribution, hides an unknown or
cannot reconstruct its assumptions. Reopen the affected scope on a new
fault, profile or checker input. Keep the bounded full campaign as an
independent challenge. A universal claim requires a proof for the named
fragment and transfer assumptions. Runtime cost and historical retention
alone cannot supply that proof.
