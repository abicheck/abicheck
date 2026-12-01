---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Formal coverage of language edits and consumer upgrades

The campaign exercises three distinct questions. Does a client still compile or
select the same overload? Do the bytes and symbols of the library match the
target-specific model? Can an already-built or rebuilt executable run while
two dependent libraries are upgraded? Each question has its own observation.

## Delivered scope

| Fragment | Bounded domain | Checked result |
| --- | --- | --- |
| C11 pointer calls | One pointer to int. Parameter or return. Old API, new API and client each choose none, const, volatile or both. | 128 source scenarios. Lean proves when all previously legal clients remain legal and predicts each individual call outcome. GCC and Clang compile independent translation units. TLC checks that the baseline is visited before classifying a regression and that classification terminates under weak fairness. |
| C11 layout on x86-64 Linux SysV | A union of unsigned long long and char[7,8,9,15,16,17], pack 1/2/4/8, inside a char/union/char record. Also unsigned bit-fields of width 1/16/31 followed by an optional zero-width barrier and a one-bit field. | Lean proves complete, duplicate-free enumeration of the 24 union and 6 bit-field configurations. Executables measure size, alignment, offsets and the byte/bit actually written. The checker compares all single-axis edits and unchanged controls. |
| C++17 overloads on the Itanium ABI | One or two same-name members accepting int, with four const/ref combinations. Four receivers. Identity, insertion, removal or replacement of one candidate. | Lean checks the set of overload masks. 280 old/new/receiver rows predict rejection or selected member identity. Executed methods return distinct values. Two additional compiler probes observe ambiguity when a second, equally ranked integral conversion becomes available. |
| ELF upgrade | Two versions each of a provider and a shim with stable SONAMEs. A shim calls its matching provider symbol. The new public header maps the same client call to a new shim entry point. | Both installation orders, an old executable and a client rebuilt from the same source. The harness stages the DSOs and distinguishes an undefined reference at link, an unresolved symbol at eager load, and successful execution returning the expected value. Ten native checkpoint observations include both baseline runs. |
| Evidence and CI | Stripped ELF, ELF with DWARF, stripped ELF with public headers. GCC and Clang run separately. | Exact finding rows for the declared projection, explicit inconclusive results, checked-in Lean export, TLC-to-native correspondence, three seeded rule mutations, standard corpus receipts and a verified coverage floor. |

The C11 qualifier rule follows 6.5.2.2 and 6.5.16.1. Return scenarios initialize
a client pointer from the call expression. Top-level parameter qualifiers have
16 additional redeclaration controls. The C++17 fragment models implicit
object binding for these member signatures; its ambiguity controls use
int-to-long and int-to-unsigned-long conversions. The aggregate and upgrade
probes assume the named target, the compiler packing extension and ELF dynamic
linking. The source probes report acceptance of a specific client expression.
The callback fragment separately assigns the function address to a typed slot
(C11 6.7.6.3 and 6.5.16.1). Across 128 parameter and return scenarios, all
previously valid callback types survive exactly when the pointee qualifiers
stay equal. For example, widening a parameter from `int *` to `const int *` keeps
direct calls valid but breaks a client storing the address as `void (*)(int *)`.
These clients reuse the same library pairs in the evidence lanes.

### Two levels of indirection

The nested fragment independently varies const on the intermediate pointer and
on the int. For C11 parameter passing and return-value initialization, the
intermediate pointer can acquire const, while the int must have identical
qualification on both sides. For example, `int **` converts to `int *const *`.
Converting `int **` to `const int **` requires a diagnostic. Of the 128 upgrades,
80 fail the baseline, 28 regress, and 20 keep compiling. These counts measure
source compatibility and add no binary checker comparisons.

## Local results

Lean 4.15.0 exported 694 rows. TLC 2.19 explored 22 states of the const-only
pilot, 920 states of the full qualifier model and 24 of the mixed upgrade
model. The full qualifier terminal relation matches all 384 direct-call, callback and nested-pointer case IDs.
Every modeled mixed-installation terminal tuple occurs in the native replay.
TLC rejects three mutations: reversing qualifier inclusion, ignoring leaf qualification, and skipping baseline applicability.

Each of GCC 14.2 and Clang 15.0.1 compared 342 library pairs in three lanes.

| Evidence lane | Compared per compiler | Cells matching scoped rows | Inconclusive cells |
| --- | ---: | ---: | ---: |
| Stripped ELF | 342 | 70 | 272 |
| ELF with DWARF | 342 | 238 | 104 |
| Stripped ELF with headers | 342 | 342 | 0 |

Counts in the last two columns are **cells**. For overloads the assertion
projects added/removed exported identities and their multiplicity. For layout
it scores sizes, field offsets and union/envelope alignment where observable.
DWARF-only comparisons leave a changed alignment unknown. The source qualifier
projection needs headers. A cell may contain additional out-of-scope findings.

The first Clang sweep found 18 wrong-detail DWARF bit-field comparisons. The
legacy DW_AT_bit_offset counts from the high end of a storage unit. Both DWARF
readers now translate this to the target's address order. The repeat sweep
matched every decidable cell on both compilers. The standard c_elf seed also
ran four pointee qualifier operators per compiler through run_cell. Only those
ordinary reconciled cells feed the language-scenarios floor in the coverage
ledger.

## Reproduce

From the repository root, with the project installed and its normal C/C++
toolchain dependencies available:

```bash
(cd formal/lean && lake build)
(cd formal/lean && lake env lean --run LanguageScenarioExport.lean) | diff - formal/fixtures/language_scenarios.csv
python -m formal.tla.check_language_scenarios --jar /path/to/tla2tools.jar
python -m formal.experiments.language_scenarios --cc gcc --cxx g++
python -m formal.experiments.mixed_upgrade --cc gcc
python -m formal.experiments.language_evidence gcc-evidence.json --cc gcc --cxx g++ --family gcc --operator-records gcc-records
python -m abiforge.coverage report gcc-records --check-floor language-scenarios
```

Repeat the three native commands with clang and clang++. The evidence receipt
contains one record per pair and lane, including the checker verdict, kinds and
assertion problems. The formal workflow runs representatives on PRs and pushes,
the full native matrix nightly and on dispatch, and uploads the receipts.
Toolchain setup failures fail the requested CI leg. Versions for Lean and TLC
are pinned in the existing formal workflow.

See also the [earlier fragment measurements](abiforge-language-fragments-campaign.md)
and [abiforge completeness plan](abicheck-abiforge-completeness.md).

## Linux L2 client contracts

Run the bounded campaign on Linux x86-64 with GCC or Clang, both header
frontends and binutils available. The formal workflow uploads the JSON for
each producer as `linux-l2.json`.

```bash
python -m formal.experiments.linux_l2_contracts gcc-l2.json --cc gcc --cxx g++
python -m formal.experiments.linux_l2_contracts clang-l2.json --cc clang --cxx clang++
```

| Family | Library comparisons per producer | Independent client evidence |
| --- | ---: | --- |
| Nested C11 pointer parameters and returns | 32 | Four client types per declaration pair, each with a direct call and assignment to a typed callback. Lean supplies the 128 direct-call expectations. C function type compatibility supplies the 128 callback expectations. |
| SysV arguments | 15 | Five shape transitions at each of 0, 5 and 6 leading integer arguments. A two-word aggregate can use integer registers, SSE registers, the stack or an invisible reference. |
| SysV returns | 5 | The same five transitions across integer registers, SSE registers and a hidden result pointer. |

The three aggregate shapes have identical size and alignment. Each executable
checks the loaded library's identity before checking the two payload values.
The old/old and new/new runs are controls. The old/new run records whether
the values survived or the process received a signal. A changed calling
protocol may preserve these particular values. Exact checker expectations
therefore come from the declared shape and the SysV convention.

The checker receives a stripped DSO and its public header. Each JSON summary
records the target, generated comparisons, client-oracle checks and checker
results separately for each family. Each comparison includes the client
observations, verdict and findings for CastXML and the direct Clang frontend.
An identity control with a finding is a false positive. A missing or incorrect
expected finding is a miss. A refused comparison is unknown. All three fail
the CI step after it writes the report. Counts cover the listed transitions
on x86-64 SysV LP64. They do not estimate coverage of other calling
conventions or the entire C and C++ languages.

### Secondary-base dispatch and remaining obligations

The independent obligations below distinguish three effects of a C++ ABI edit.
A passing result for one row contributes no coverage to another.

| Itanium C++ ABI obligation on Linux x86-64 | Witness | Current gate |
| --- | --- | --- |
| The secondary base's virtual slot continues to select the declared override | The library returns a Right pointer into a Both object. An independently linked client calls both slots and reads a member of Both through each override. | Two declaration orders, both upgrade directions and both identity controls. The checker must name Right and the old and new positions of each moved method. |
| A changed base-subobject offset still adjusts the receiver correctly when the slot order is fixed | Keep the secondary slot fixed and vary the primary base payload from one long to three. Compare the client's conversion with the library's address. | Two identity controls and both directions. The addresses differ on both crossed runs. |
| A covariant override adjusts the returned pointer to the caller's expected subobject | Return a separate object through a covariant override. Compare the result with its independently obtained secondary-base address and also exercise a null return. | Runs in the same four layout comparisons. Each call through the library-supplied receiver must reach the override and return the expected address. |

Run `python -m formal.experiments.secondary_dispatch result.json --cxx g++`
or select clang++. The CI artifact is `secondary-dispatch.json`. Matched
clients print 41 and 42. Crossed clients print 42 and 41. During a second
comparison the campaign disables the checker's per-method moved-entry detector.
The ordinary class-level break can still appear. The two changed comparisons
must reject the mutant on each frontend, and both identity controls must pass.

The artifact also groups the historical fragment receipt's L2 unknown cells by
their recorded reason. All 106 of 288 point to an unrecorded build-time
`-fpack-struct` flag. This classifies the stored evidence. It does not establish
that every undecided row is inherently undecidable from the distributed ELF.

### Minimum source-client matrices

The language replay generates two headers and compiles the same client against
each. For C11, the API takes a two-dimensional array parameter. The outer
bound changes from 3 to 7 and decays in the parameter type. The inner bound
is 2 or 3 and must match the client's pointer-to-array type. For C++17, the
API function and the client's function-pointer slot can each be potentially
throwing or non-throwing. A potentially throwing function cannot initialize
a non-throwing slot.

For C11 calls with one fixed parameter, the client supplies either one or two
integers. Only a variadic prototype accepts the second argument. For C++17
construction from an integer, direct initialization works with either form of
the constructor. Copy initialization requires an implicit constructor.

Each family has eight triples (old API, new API, client). The reduced PR
replay uses five per family per compiler. It covers every old/new, old/client
and new/client value pair, every reachable pair of compile outcomes, and
each edit direction that rejects a previously accepted client. Lean checks
the selected subset against all eight triples and proves the lower bound by
checking all 256 subsets. The scheduled and manual runs replay all eight.
Across all four families this gives 20 PR triples or 32 exhaustive triples
per compiler. Within a replay, repeated translation units reuse the same
compiler observation. These counts measure source compatibility.

The formal workflow also runs `formal.experiments.client_type_checker`.
For every distinct old/new declaration pair it compares stripped libraries and
their public headers with CastXML and Clang. It then passes the saved snapshots
and two actual consumer probe matrices to `abicheck compare`. The campaign
checks each consumer's old/new compile outcome against the Lean fixture, the
specific rejected consumer IDs, findings, verdict and process exit code.
The artifact for each producer includes `client-types.json`.

Removing `noexcept` illustrates the effect of consumer evidence. The default
header-based verdict is `COMPATIBLE_WITH_RISK`. A previously valid non-throwing
function pointer that fails to initialize produces `consumer_probe_rejected`
and raises the verdict to `API_BREAK`. Changing a variadic prototype in either
direction already produces `BREAKING` under the default ABI policy.

### Old and rebuilt overload clients

The baseline exports `f(long)`. One upgrade adds `f(int)`, another adds
`f(unsigned long)`, and an identity control retains the original declarations.
The same C++17 source calls with `0` or `0L`. A return marker identifies both
the loaded library and the selected overload. Each old executable runs with
both libraries. Accepted rebuilt clients also run with the new library.

The full replay has six edit/argument pairs. Lean proves five suffice to cover
every reachable (edit, rebuilt outcome) and both argument types, and that no
smaller subset suffices. The only omitted PR row is the second identity call.
The checker sees an overload addition as a risk. Rebuilding the int call against
the unsigned-long addition demonstrates ambiguity. With the paired consumer
probe the CLI reports an API break. A successful change of selected overload
is observed by the executable and retains the checker's risk verdict.

### Virtual defaults and list construction

Each release pair has one unchanged client source. Both versions compile it,
then the replay runs the old executable with both libraries and the new
executable with the new library. Its output identifies the loaded library and
the selected implementation or constructor. In the virtual family, a negative
result would identify the base implementation.

Changing only the base default from 3 to 7 affects a rebuilt call through
the base reference. The same derived object called through its derived
reference still receives 5, and explicit arguments remain 9. Three calls
cover all value transitions and both receiver types. Full replay also checks
the explicit argument through the derived reference. Adding a list constructor
changes the rebuilt brace call while the parenthesized call keeps the two-int
constructor. Lean proves the reduced sizes of three and two calls for these
respective criteria. The workflow saves the observations and the findings
from both header backends in `call-site.json`.

### Hidden friends and argument-dependent lookup

The old header declares a global `pick(const api::Base&)`. The new header
adds a friend `pick(const Item&)` inside `api::Item`, which derives from
`Base`. Rebuilding `pick(api::Item{})` finds the friend through
argument-dependent lookup and selects the exact match. The previously linked
client continues calling the global function. Qualifying the function as
`::pick` keeps the global target for the same argument. Passing a `Base` to
the unqualified call also preserves the target.

The PR replay uses these three calls in one client per release. Lean checks
all subsets of the four argument/qualification combinations: three are
required to observe capture and isolate the effects of qualification and
argument type. Full replay also calls `::pick(api::Base{})`. Both header
frontends must report `HIDDEN_FRIEND_ADDED` on the new function. The
default verdict is `COMPATIBLE`; the executed client records the target
change on rebuild.
