# SysV ABI boundary and evidence audit

This audit models an already-built C or C++ consumer on Linux x86-64
SysV LP64 with ELF shared providers and the Itanium C++ ABI. A replacement
can fail admission when it belongs to another architecture. The old
consumer and its deployment context are held fixed during the comparison.
A consumer's address observation is relative to an object, subobject or
symbol identity. ASLR-dependent absolute addresses are outside that
observation.

See the [candidate classes and grouping criteria](sysv-classification.md) and
[per-rule obligations](sysv-obligations.csv). Family diagnostics refer to a
representative. A `contextual:` entry identifies a conditional check.

## Reference execution profile

The [reference measurement](sysv-profile.json) identifies GNU/Linux
x86-64 LP64, GCC 14.2.0 and Clang 19.1.7 with GNU ld.bfd 2.44,
glibc 2.41, libgcc_s.so.1 and libstdc++.so.6.0.33. It records SHA-256
digests of the compiler drivers, GCC frontends, GNU assembler and linker
and the actual mapped loader and runtime libraries. The commands use C17
and C++20, O2, debug information, PIC, no LTO, generic tuning and the
x86-64 baseline. GCC uses ABI version 19 with compatibility aliases at 13.
Clang uses its Itanium default. RTTI, exceptions and the new libstdc++
string ABI are enabled. The baseline permits MMX and SSE2. AVX and wider
vectors need a separately selected ISA profile. The CPU's ability to
execute a vector instruction alone does not select that calling ABI.

Run the following with the reference tools first in PATH.

```sh
python -m abiforge.run.sysv_profile > /tmp/profile.json
diff -u research/standard-space/sysv-profile.json /tmp/profile.json
```

The command generates two DSOs and two callers in a fresh directory.
All four combinations return a mixed C aggregate and catch an exception
raised with a nonempty std::string across the DSO boundary. The executable
binds eagerly and uses a private RUNPATH. Each process starts without
preload, audit or library-path environment overrides. The reported loader
and runtime identities come from dl_iterate_phdr after those operations.
A different tool or DSO hash calls for a new receipt. Builds with local
target features, older language modes, altered library ABI flags,
unnamed or stripped tables, lazy PLT slots, separate namespaces or
late loads are separate experiments. Their results retain their own
premises. The reference smoke test cannot certify earlier measurements.

The [rule inventory](sysv-boundary-rules.csv) records applicability, input
facts, an affected rule and the mechanism for each interaction. Section
numbers refer to the [AMD64 low-level system interface](https://gitlab.com/x86-psABIs/x86-64-ABI/-/blob/e1ce098331da5dbd66e1ffc74162380bcc213236/x86-64-ABI/low-level-sys-info.tex)
(source SHA-256 `2d42f2ab76b99a3b8456e6bc07e18314e85991119f72db90ca1175328e27b705`),
[Itanium C++ ABI](https://github.com/itanium-cxx-abi/cxx-abi/blob/fae5e46c86147a457a057c6372fa95ec38209fe8/abi.html)
and [exception ABI](https://github.com/itanium-cxx-abi/cxx-abi/blob/fae5e46c86147a457a057c6372fa95ec38209fe8/abi-eh.html).
For ELF see the [gABI](https://gabi.xinuos.com/elf/), [GNU version scripts](https://sourceware.org/binutils/docs/ld/VERSION.html)
and glibc 2.41's elf/dl-lookup.c and elf/dl-version.c. Compiler and loader
extensions require evidence specific to the selected implementation.

## Boundary model in Lean

| Operation | Distinct observations | Specification anchors |
| --- | --- | --- |
| Load an image | ELF image, dependency closure, mandatory version admission | ELF gABI ELF header and dynamic linking, GNU symbol version requirements |
| Bind a symbol | Lookup name, binding version, definition identity, symbol kind | ELF gABI symbol table, GNU symbol versions, Itanium C++ §5.1 |
| Access storage | Address, extent, alignment, representation, alias identity, TLS address and initialization before first access | AMD64 psABI §3.1 and §3.2, ELF TLS, Itanium C++ §2.1–2.4 |
| Transfer a call | Arguments, result, stack, variadic state, callee-saved registers, machine control state | AMD64 psABI §3.2.1–3.2.3 and §3.5.7, Itanium C++ §3.1 |
| Follow class tables | Virtual slot, adjustment, construction table, member pointer | Itanium C++ §2.3–2.6 and §3.2 |
| Run a protocol | Lifetime, array cookie, guard, RTTI, unwind, callback | Itanium C++ §2.7, §2.9 and §3.3, Itanium exception ABI, declared callback contract |
| Use a compiled value | A value embedded by the consumer, such as an enumerator used across the boundary | C and C++ constant semantics and the provider's public contract |

The [Lean model](../../formal/lean/AbiLean/SysvBoundary.lean) has seven
operations and 30 slots. A request carries a slot and arbitrary input.
The reply can record success, refusal or an observed value. The provider
sees the preceding requests and replies. The same consumer continues
from the reply it actually receives. This permits stateful protocols,
arbitrary input sizes and arbitrary finite execution lengths.

For any two model providers and any finite consumer execution with
different outcomes, Lean proves there is a **first differing contact**
after a shared prefix. That contact belongs to one of the 30 slots and
one of the seven operations. Agreement on the contacts preserves the
consumer's result. Every slot can vary independently in the model.
These theorems give an upper bound on the **kinds of observation in this
projection**. For an unrestricted response function, Lean constructs a
defect at an untested argument of one slot for any finite set of test
arguments. Bounding tests requires further constraints on providers and
the faults under consideration.

Lean now gives a sufficient condition for a finite generator. Partition
the complete contact contexts, including histories, into an enumerated set
of keys and choose one representative per key. For each build, prove that
every context has the same observation as its representative. If the two
builds agree at those representatives, all finite consumer results agree.
The machine simulation theorem gives the other proof obligation: each
concrete step must produce the projected reply and preserve the relation
between the resulting machine state and the extended history.

For evidence selection, `diagnostic_factors_iff` characterizes an exact
checker at a given level. Any two build pairs with identical observations
at that level must have identical diagnostics, including the text.
Finding a pair that violates this criterion rules out that observation
profile. Measured minima record what the current extractor and tests
observe.

The proof takes the ABI projection as input. A proof covering every
valid C/C++ program would also need a refinement from compiler and
loader execution to this projection, including handwritten assembly,
target extensions and modeled runtime contracts. For unbounded execution,
the first-contact result applies to each finite prefix. It supplies no
decision procedure for eventual termination or equivalence. [P0 rule inventory](../../docs/contribute/plans/abiforge-abi-inventory.md)

## How the byte-level results fit

The [relay proof](../../formal/RELAY_GRAPH.md) takes complete ELF files
and relates the loader and call graph to a placed instruction machine
for one restricted contract. Its seven first discrepancies classify
loss of a binding or of a previous pair of returns. The seven operations
above organize contacts across the whole boundary vocabulary. There is
no one-to-one correspondence between the two lists. See the
[coverage map](../../formal/VERIFICATION_COVERAGE.md) and the
[extension criteria](../../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64).

## Crosswalk and minimum evidence

[The evidence table](sysv-boundary-evidence.csv) contains a row for each
of the **186 original fixtures plus 22 added native witnesses**. Every
one of the 30 model slots has at least one witness mapped to it. A row
uses the primary observable part of the operation. A composed fixture
can exercise other parts as well. The Lean check proves exact agreement
with the original 186 names, unique names across both sets, and
at least one assigned witness per slot.

For the original corpus, the table preserves the measured minimal
profiles from the [two-build inventory](two-build-evidence.json). The
ELF for each side is implicit in side-specific profiles. Alternative
profiles and minima per subcase stay visible. For example, old headers
and new DWARF are a different profile from DWARF on both sides. The
`condition_levels` column shows the highest level within each recorded
alternative. It can list several levels across subcases. A verified
symbol-table companion is L0 evidence for symbol facts. A full DWARF
companion contributes L1. The `native_fixture_floor` is a historical
witness label. It does not replace the measured checker minimum.

The [L2 blocker ledger](sysv-l2-blockers.csv) records the observation
missing at L2 for the remaining 38 artifact-diagnostic fixtures. The
23 vector rows use paired headers and effective target settings from the
build records. A target attribute in a header can override the build
defaults for some features while leaving others, including the vector
width, to those defaults. The other 15 rows use the paired source
bodies and their build context for path-sensitive facts. Each ledger row
links back to its measured profile and receipt in the JSON audit. These
floors apply to the current diagnostic and the profiles measured for
each fixture. A new binary or source extractor can establish a different
floor by reproducing both the full diagnostic and the preserving control.

For the 38 contextual fixtures, the indicated L0, L4 or L4+L5 level
locates the condition. The `external_fact` column records the extra
deployment observation needed to predict the result in a specific
environment. The checker establishes a breaking route on all 38 fixture
pairs using paired artifacts and the applicable static check or fresh
probe. The fallback case requires a dependent DSO carrying the strong
version requirement.

The [existence audit](sysv-contextual-existence-audit.md) gives a breaking
scenario for each of the 42 conditional rows, including the four added
boundary cases. It records which scenarios can be derived statically for
the chosen context and which have only been established by native replay.

| Added observable change | Smallest demonstrated inputs for the ABI finding or control |
| --- | --- |
| Incompatible ELF target, disappearance of a required export, split exported data alias, changed exported extent, ABI-tag or inline namespace linkage | L0 for the findings in these fixtures |
| New dependency unavailable at deployment | L0 finds `DT_NEEDED` drift. The verdict also needs the actual loader closure |
| Changed value embedded by a C or C++ consumer | L0+L1 DWARF or L0+L2 headers finds the enum-value change. The deployment verdict also needs the consumer's use of the old value |
| Changed scalar representation in exported storage | L0+L1 DWARF or L0+L2 headers for the variable-type finding |
| Changed tail rounding with stable field offsets | L0+L1 DWARF for the record-size finding in this fixture |
| Split RTTI identity, or excessive string capacity under the libstdc++ dual ABI | L0 finds the relevant export or dual-ABI change. The deployment verdict also needs the consumer's identity use or old allocation contract |
| Changed Itanium array cookie and user pointer | L0+L2 headers for the array-cookie finding. ELF and DWARF alone report no array-cookie diagnostic in this fixture |
| Failure to preserve RBX | L0. Compare the effect on the caller's RBX across both return paths. |
| Failure to restore RSP | L0. Compare the stack delta caused by `ret` and its optional immediate. |
| Changed MXCSR control bits | L0. Track stack saves, reloads and changes to the preserved control bits. |
| Changed x87 control word | L0. Track the saved control word and the value reloaded before return. |
| Direction flag set on return | L0. Track the final `std` or `cld` from the ABI's clear entry state. |

`abicheck compare --depth binary` reports `sysv_return_state_violated` for
these five classes. Each test uses same-sized, stripped ELF exports and a
native caller that checks the ABI property. A third build changes code and
restores the state, so the checker must accept it. The decoder admits short
straight-line bodies for uniquely named unversioned strong exports. Calls,
jumps, unknown opcodes, untracked memory and incomplete evidence leave the
return state unknown. The minimum is L0 for every supported pair. Additional
operations within a slot can still require new fixtures.

The five modeled return violations give exactly **32 distinct masks**
including the preserving case. Lean proves that one representative per
mask suffices and any suite preserving all exact masks must contain at
least 32 representatives. The generated Lean checks compare the
representatives with the decoder's results. The native test measures all
32 combinations and checks the exact diagnostic labels through one
comparison of two stripped ELF builds. This bound counts observations
within the decoded return fragment.

For ordinary named arguments from the seven certified classes,
`tableAllocate_exact` proves that the allocator's 441 normalized
transition rows reproduce the modeled locations and final register
and stack state for any finite argument list. The model permits arbitrary
initial stack offsets and tracks their translation through the call.
This fragment uses eightbyte-aligned objects and already classified
arguments. GCC and Clang replays cover the transition rows and check
representative breaking and preserving L2 reports.

## Refinement for the measured Linux x86-64 fragments

The native campaigns consume the same fixture tables generated by Lean.
The minima below refer to the named checker observations. The loader
inputs in the last row also constrain the chosen execution, independently
of the evidence level of its ELF finding.

| Fragment | Checked refinement | Lowest demonstrated checker inputs |
| --- | --- | --- |
| Type classification | Nonempty natural and GNU packed records, unions and arrays over the six modeled scalar types. The extent, unaligned-leaf flag and first two eightbyte classes determine lowering, the result route and the allocation of a complete named signature, including the hidden result pointer. | **L1** with paired DWARF for the natural recursive argument fixture. **L2** for packed arguments and aggregate results. Packed arguments use the replacement header with either an old header or old DWARF. Aggregate results use the old header with either a replacement header or replacement DWARF. |
| Object layout | In a sequential record, a field offset table selects the same byte address as the typed path. The proof composes record fields and array indices at any admitted depth. The export checks the full path through nested aligned records with GCC and Clang in C17 and C++17. | **L2** for reproducing the typed-path campaign from declarations. The separate declaration-diagnostic controls observe **L1** with paired DWARF for the C fixture and **L2** with the old C++ header and either replacement DWARF or the replacement header. |
| C++ dispatch | Phase and selected slot resolve the normalized target and adjustments. These observations determine dispatch for arbitrary receiver coordinates and nullable results. A missing displacement stays missing for the path that reads it. The VTT export exercises the construction and complete-object entries separately. | **L0** for the named VTT and virtual method vcall-word findings. A verified symbol companion can restore local names at L0. The covariant result-vbase fixture uses **L2** with headers. |
| Loader and runtime | The event interpreter preserves eager relocations across a later global load and computes the guard owners at every admitted ordering. The TLS interpreter separates namespace and provider identity from per-thread values and reproduces all 54 modeled namespace traces. | **L0** ELF for binding and timing findings, plus the paired DSO closure and a chosen loader scope/order. The fresh public-call route uses paired **L2** headers to compile the probe. ELF flags alone leave both shared and isolated namespace outcomes possible. |

## Wide transport, positioned bit-fields and runtime composition

| Fragment | Lean and native check | Lowest demonstrated inputs |
| --- | --- | --- |
| Vectors and x87 inputs | For any finite sequence of the modeled inputs, an integral number of 64-byte stack blocks translates the complete placement without changing register decisions. The relative padding of a spilled ZMM distinguishes all eight cursor phases. GCC and Clang replay the 216 vector pairs with an intervening `long double`, checking payloads when the host supports the required ISA. | The mixed replacement fixture produces **BREAKING at L1** with paired DWARF and identical allocated sections. The exact header-route diagnostics, including operands, are reproduced at **L2** and differ at L1. The separate target-option fixtures still need **L3**. |
| x87 results | The mixed-frame model separates ST0 and ST0/ST1 from MEMORY, which reserves one INTEGER argument register. Separate native caller and callee probes exercise all four x87 shapes at both stack phases. | **L1** with paired DWARF for the x87 transport fixture. The bounded machine return-state diagnostic for a changed x87 control word uses **L0**. |
| Positioned bit-fields | A signed or unsigned window at any modeled bit offset depends only on the window contents. Prefix and suffix bits can vary independently. Native GNU packed structs replay fields beginning at bit 61 with zero and nonzero surrounding bits, including fields crossing the eightbyte boundary. | **L1** with paired DWARF for the measured named, nested, packed and signedness diagnostics. The positioned payload itself is a native observation. |
| Overlapping subobjects | The nested layout uses separate data and complete extents. The empty-member placement checks conflicts on type identity and address, including cases with unchanged size and alignment. Both generated tables retain the GCC and Clang offsets. | **L1** with paired DWARF for the measured address and nested tail-padding findings. The empty-member designated-initializer diagnostic uses **L2**. |
| Deep nonvirtual subobjects | With eight-byte alignment and one live marker byte per layer, a 24-row table reconstructs exact offsets and complete sizes through any finite chain of bases, ordinary members and nonempty `[[no_unique_address]]` members. The relative offset and extent observations require only 15 distinct representatives. GCC and Clang replay 245 chains and observe 758 offsets and sizes per compiler. | **L1** with DWARF from both builds detects all seven displaced markers in the 17-layer replacement. Its outer size and alignment agree with the preserving build. Stripped ELF and either single-sided DWARF route miss the offset diagnostics. |
| Mixed subobject alignments | For nonvirtual chains with a nonempty byte field per layer and power-of-two alignments from 1 through 64 bytes, the incoming extent can be reduced modulo the greater of the field and subobject alignments. An ordinary member distinguishes all phases at each pair of alignments. The 4,233 labeled transitions recover every finite modeled chain, including array fields of arbitrary positive length. GCC and Clang replay the table and seven longer chains, checking 4,322 offsets, sizes and alignments per compiler. | **L1** with paired DWARF recovers all seven changed offsets in the measured 17-layer mixed pair. Its outer size and alignment stay 64 and 16 bytes. Stripped ELF and either single-sided DWARF route miss the offset findings. |
| Shared virtual leaves | In the modeled hierarchy, nonvirtual arms contribute their own vptrs and byte payloads before the most-derived object places its virtual leaves in order of first encounter. Lean proves that every requested identity is allocated exactly once for any finite list of arms. Conversions through different arms recover the same address after adding their respective displacement. GCC and Clang check construction and complete-object conversions across 243 hierarchies with 4,408 observations per compiler. | **L0** detects the measured reorder of public direct virtual bases from the paired RTTI and primary vtables, even when the numerical words, object size and alignment match. The checker requires distinct known destinations at the anchored slots. A control with added padding moves the destinations while retaining the slots and produces no reorder diagnostic. |
| Nested shared virtual bases | For a finite ordered inheritance forest whose requests for each virtual identity have the same definition, the modeled preorder visits every reachable virtual base and allocates it once. Signed conversion words along any finite path recover the destination even when an edge moves backward in the object. With the measured alignments, an added 16-byte block translates each virtual offset by 16. GCC and Clang check 4,240 offsets, displacements and geometry values per compiler over 64 hierarchies, including constructor and complete-object paths. | **L1** with paired DWARF detects the measured reorder inside an intermediate virtual base whose standalone primary table is absent. Paired **L2** headers produce the same diagnostic text and operands. L0 and both single-sided DWARF routes leave the pair unconfirmed. Each native probe uses the headers and library of its own build. |
| Versioned lazy relocation and guard retry | A first call resolves the PLT slot. Aborting initialization clears the value and retains that slot for the retry. The event interpreter matches all 32 native profiles. Dropping any one of requested-version eligibility, visibility or binding mode merges a preserving and a breaking case in this profile. | **L0** ELF for the version and binding findings, plus the paired scope and timing of the load and call. The fresh caller uses the public **L2** declaration and the fixture's seed hook. |
| C++ invisible references after earlier stack arguments | Any finite prefix of modeled ordinary, vector and x87 inputs reduces to reachable INTEGER/SSE counters and a stack cursor for the following ordinary suffix. The 52 relative transport representatives are sufficient and necessary for the modeled mixed aggregate or invisible pointer, optional result buffer and receiver, and two trailing scalars. GCC and Clang in C++20 replay 504 scalar pressure cases and all 52 representatives after 13 stack eightbytes and after a `long double` following both even and odd stack cursors. | **L1** with paired DWARF for the measured contained-copy break at `receive`. The binary-only and single-sided DWARF profiles miss the trait diagnostic. **L2** reproduces the header-route text. L1 yields the same verdict, symbol and operands with DWARF-specific wording. The same-build stripped ELF is used at L0 and L2. |

A compiler- and loader-wide upper bound still requires a refinement from
the concrete implementations for every admitted rule and composition.
These proofs cover their stated classifiers, placements, byte windows and
loader event machines. The remaining P0 obligation is to show that the
native extraction and execution project to those machines for the full
pinned profile, including combinations beyond these campaigns.

## Completion criterion

| Claim | Required evidence |
| --- | --- |
| Contextual corpus | Every registered pair has a preserving control and a checker-established breaking route. CI requires this for all 38 original contextual pairs. |
| A bounded ABI profile | Pin the compiler, target features, ABI extensions, runtime and supported loader scopes. Prove that each admitted concrete operation projects to a modeled contact, that representatives preserve the observation over all admitted requests and histories, and that the checker reports the specified result at its recorded level. |
| A combined profile | Apply those proofs to the joint operations and mixed states admitted by the profile. The P0 registry currently links all 12 nominated interactions to campaigns. The campaigns supply observations for the exercised cases. |

The full P0 certification still requires native-to-model refinement and
representative invariance through call lowering, object layout, dispatch,
and runtime and loader operations. A green corpus establishes coverage
of its named cases. An arbitrary application behavior contract may also
require specifying observable results and admissible inputs before any
compatibility claim can be made.

## Reproduce

```sh
python -m abiforge.run.sysv_boundary_audit > /tmp/sysv-boundary-evidence.csv
diff -u research/standard-space/sysv-boundary-evidence.csv /tmp/sysv-boundary-evidence.csv
python -m abiforge.run.sysv_boundary_audit --lean > /tmp/SysvBoundaryChecks.lean
python -m abiforge.run.sysv_boundary_audit --l2-blockers > /tmp/sysv-l2-blockers.json
(cd formal/lean && lake build && lake env lean /tmp/SysvBoundaryChecks.lean)
python -m pytest -q tests/test_sysv_boundary_witnesses.py
```

The [rule crosswalk](sysv-boundary-rules.csv) extends the initial 40 P0
rules to 52. Lean checks that each has a named witness, every slot has
at least one rule, all 169 interaction rows reference distinct valid rules,
and the 21 named campaign combinations reference
distinct rules and nonempty campaigns. The 12 original inventory pairs
are checked against the registry before export. Formalizing the rule
semantics and validating extraction remain separate obligations.

Formal CI checks the crosswalk and the generated table. The Linux ABI map
runs the new witnesses against binaries and headers built for the test.

## Rule and interaction ledger

Regenerate [the ledger](sysv-obligations.csv) with
`python -m abiforge.run.sysv_boundary_audit --obligations`. The baseline at
73326998e had 186 inventory entries and 18 additions. The 40 local rules
and 12 initial edges were checked for membership. The ledger also includes
all compositions named by the campaign inventory (21 total, including
L3×C1×C3). A mapping to a slot and a receipt for one sample leave the
rule family open. Profile arrays retain old/new axes, with ELF implicit on
both sides. A symmetric profile applies to both. Unknown means there is
no linked result for that field. A campaign command nominates a probe,
without certifying its result.

### How to read the counts

The [candidate classes](sysv-change-classes.csv) identify predicates,
such as a failure to preserve a register. The [witness index](sysv-boundary-evidence.csv)
retains historical identifiers in its `class` column. A single witness
can exercise multiple predicates, and multiple witnesses can exercise
the same predicate. For example the RBX case, a joint register matrix
and a provider with a pre-existing loss all exercise GPR preservation.
MMX cleanup is a separate requirement even when it shares the checker
code. The classification keeps behavior, protocol, context and API
observations visible. A class label does not establish a breaking verdict.

The ledger separates families, interactions and bounded fragments. The
first two require a proof for the whole stated rule or combination. For a
fragment, only its explicit premises are quantified. Counts in the last
three columns refer to the **bounded experiments** at each iteration.
No complete family or unrestricted interaction is certified yet.

| Iteration | Families | Interactions | Fragments | Model | Generator | Checker |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial inventory | 40 | 21 | 0 | 0 | 0 | 0 |
| Saved registers | 40 | 21 | 1 | 1 | 1 | 1 |
| Additional interactions, parameter and local TLS | 40 | 25 | 3 | 3 | 3 | 3 |
| Named VTT receiver | 40 | 25 | 4 | 4 | 4 | 4 |
| Mixed bases | 40 | 25 | 5 | 5 | 5 | 5 |
| Joint normal return | 40 | 25 | 6 | 6 | 6 | 6 |
| Mixed prefixes | 40 | 25 | 7 | 7 | 7 | 7 |
| Partial return regression | 40 | 25 | 8 | 8 | 8 | 8 |
| Rule dependencies and MMX mode | 52 | 62 | 9 | 9 | 9 | 9 |
| [DF and MMX byte sequences](sysv-mode-bytes.md) | 52 | 63 | 10 | 10 | 10 | 10 |
| [AMD64 clause review](sysv-amd64-clauses.md) | 52 | 99 | 10 | 10 | 10 | 10 |
| [Effective C bit-field sign](sysv-bit-sign.md) | 52 | 99 | 11 | 11 | 11 | 11 |
| [Itanium construction tables](sysv-itanium-clauses.md) | 52 | 116 | 11 | 11 | 11 | 11 |
| [Signed int and long in RDI](sysv-integer-excess.md) | 52 | 116 | 12 | 12 | 12 | 12 |
| [CET loss and RDI width](sysv-integer-excess.md#independent-cet-delta) | 52 | 117 | 12 | 12 | 12 | 12 |
| [All final CET masks and RDI width](sysv-integer-excess.md#all-final-cet-masks) | 52 | 117 | 13 | 13 | 13 | 13 |
| [Contextual return summaries](sysv-return-bound.md#combining-return-components) | 52 | 169 | 13 | 13 | 13 | 13 |
| [Unsigned bit-field allocation units](sysv-bit-units.md) | 52 | 169 | 14 | 14 | 14 | 14 |
| [COMDAT emission and strong imports](sysv-special-members.md#last-copy-of-a-specialization) | 52 | 169 | 15 | 15 | 15 | 15 |
| [Direct base order and offsets](sysv-base-order.md) | 52 | 169 | 16 | 16 | 16 | 16 |

The 12 additional rules cover image admission, symbol kind, aliases,
alignment, embedded values, callback transport and six return obligations.
The [AMD64 clause index](sysv-amd64-clauses.csv) contributes 36 more
ordered combinations. A clause ID in the anchors column refers to its
specific premise and source lines. The ledger can show a bounded test and
its measured inputs next to a parent row without certifying the parent.
The index includes open requirements with no adequate family in the
current catalogue. These do not disappear from the audit when the
catalogue is joined.

Each of the 52 rules names one directed dependency. Some coincide with
existing campaigns. `--pairs` enumerates every unordered pair of distinct
families. Of 1,326 pairs, 100 have an explicit two-rule obligation and 1,226
are unclassified. A triple is not counted as a proof for any of its pairs.
The screen does not assert that every pair is feasible or that interactions
are limited to pairs. Repeated occurrences, order, hidden state and
higher arities still need independent analysis. Even this count is
conditional on the current list of families. There is no justified
platform-wide completion percentage.

The 208 witness rows include 166 unconditional sample profiles. Grouped
by the lowest **listed** level, 54 use L0, 39 L1 (36 also list L2), 35 L2,
23 L3, 15 L4 and zero L5. This statistic can understate a multi-case
fixture's maximum requirement. Among 42 conditional rows, 21 observe the
condition at L0, one at L1 or L2, 18 at L4 and two at L4 with L5. The
deployment fact is separate. Historical receipts were not all rerun
at this revision.

[The side-by-side profiles](sysv-side-profiles.csv) expand each receipt
into its subcases and alternatives. Regenerate with
`python -m abiforge.run.sysv_boundary_audit --sides`. An alternative is
one paired observation. Combining the cheapest side from two alternatives
could invent a profile that never worked. The table retains 282 paired
observations, including five conditional ones. In 38 more conditional
cases only a combined level was recorded. Both separate inputs stay
unknown. Across 34 witness IDs, 33 alternatives use old L1 and new L2,
and 33 use old L2 and new L1. Levels summarize cost. Use the actual
artifact names to reproduce the observation. None of these counts implies
a lower bound against an arbitrary extractor.

### Saved-register experiment

Linux ELF64 LSB ET_DYN, SysV LP64, AMD64 baseline, normal return per
psABI §3.2.1, GCC 14.2 and Clang 15.0.1 assembly drivers, GNU ld 2.44,
glibc 2.41, eager binding without preload or auditing. The caller uses
GNU assembly and has no C++ runtime dependency. Itanium tables, exception
paths and target-specific vector extensions remain outside this row.
The experiment requires unique unversioned global STT_FUNC exports in
executable ranges with known sizes up to 96 bytes, no text relocations,
interpreter or PIE. Unknown old or new bodies cannot establish a regression.

Start with a preserving export. Push any subset of RBX, RBP, R12–R15 in
that order, clear any subset with self-XOR, pop the saved subset in
reverse and return. Each coordinate records whether the entry value is
nonzero. A restored coordinate equals its full entry value, a cleared
one is zero. The all-nonzero entry exposes every possible loss at once.
The model proves this witness, preservation for every entry and exact
finding equality at fixed symbol spelling. The [64 representatives](sysv-gpr.csv)
use no saves. Generate them with `--gpr`. The Lean checks generated with
`--lean` compare their labels to the model. No compiler-correctness
theorem or proof of the Python x86 decoder is assumed.

Both L0 bodies matter. Comparing only export name, kind and size loses
the distinction between the padded RET and XOR/RET builds. With a fixed
preserving old function, replacing RET with XOR/RET changes the verdict.
With a fixed broken replacement, an identical broken old function has
no new regression. This lower bound concerns that projection only.
Headers, DWARF and a pre-existing client are unnecessary.

On this host the decoder sweep took 0.14 s for 4096 programs and under
0.005 s for 64. The original six-register replay took 11.27 s including both toolchains,
compilation, CLI comparisons and changed controls. The generated caller
sets every register to 71, records the six post-call inequalities and
restores its own caller's registers. Only the two DSOs enter the checker.

```sh
python -m pytest tests/unit/extract/test_elf_sysv_return.py -k masks --durations=0 -vv
python -m pytest -m integration tests/test_sysv_boundary_witnesses.py -k saved_register_matrix
python -m abiforge.run.sysv_boundary_audit --lean > /tmp/SysvBoundaryChecks.lean
(cd formal/lean && lake build AbiLean.SysvBoundary AbiLean.CAbiEvidenceFloor AbiLean.SysvCxxInvisibleCall && lake env lean /tmp/SysvBoundaryChecks.lean)
```

### Mixed evidence for receive(Input)

The [16 profiles](sysv-traits.csv) cross absence, DWARF, headers and both
on each side. Regenerate with `python -m abiforge.run.sysv_boundary_audit --traits`.
Lean checks the route on every row. The native test compares kind, symbol,
field, old and new operands and text in every cell, with a second changed
build as the preserving control. GCC 14.2 and Clang 19.1.7 used C++20,
`-O2 -g -shared -fPIC`, binutils 2.44 strip and the Itanium C++ ABI on
x86-64. The record contains a one-word leaf and a double, with unchanged
size and alignment. A user-provided copy constructor in the leaf makes
the wrapper nontrivial for calls. The generated caller returned 11, 23,
11 for released, replacement and control providers respectively.

The declaration path reads the header backend's parameter call trait.
The debug path reads the named DWARF subprogram's positional trait.
Both require the same record identity in the mixed comparison. A concrete
paired debug trait takes precedence. In the default workflow only matching
slots are compared before the common binary projection. It still drops
unmatched declarations. Explicit binary depth excludes this join.
Contradictory or missing slot identity, unknown traits and nonstandard
recorded conventions cannot justify a mixed finding.

| Projected result for the changed slot | Cells | Minimal old/new inputs in addition to ELF |
| --- | ---: | --- |
| DWARF wording | 4 | DWARF / DWARF |
| Declaration wording | 5 | headers / headers, headers / DWARF, DWARF / headers |
| No trait finding | 7 | one or both sides lack the trait |

This 16-to-3 reduction preserves the slot's contribution to the verdict.
An unrelated finding, including loss of debug information, can still
change the overall report. The proof is parameterized by symbol spelling
and parameter index. It assumes comparable complete facts. It proves that
the two transport widths differ regardless of prior register pressure.
It does not establish that any particular compiler emits the required
facts. In the earlier 504-to-52 transport campaign, relative positions
and stack translation are proved independently of this evidence reduction.

### Versioned TLS and first use

The local V1 experiment uses g++ 14.2 and clang++ 19.1.7, C++17, baseline
AMD64, GNU ld 2.44 version scripts, stripped DSOs, libstdc++.so.6.0.33
and glibc 2.41. It excludes preload, auditing, competing definitions and
version fallback. The generated probe uses explicit V1 lookup through
one local handle in the base namespace and another in a fresh namespace.
In each of two threads, the first call initializes an exported TLS cell.
A later call must preserve an intervening write. With separate cells the
second name no longer sees either write. Changing the seed from 7 to 19
affects behavior while retaining alias identity.

ELF supplies STT_TLS, section, module-relative offset, binding and GNU
version. The checker compares the retained version keys and alias groups.
It needs neither the probe nor the initializer body. Removing the offset
relation from otherwise identical name, size, version and type facts
merges a split with a preserving build. The model normalizes each build
to shared or distinct. Four abstract pairs suffice for the alias report.
The native campaign fixes the old pair as shared and tests both outcomes.
Only this direction counts toward the ledger. The per-thread and namespace
observations test the selected loader, without proving a loader simulation.

```sh
python -m pytest -q tests/test_two_build_profiles.py tests/test_header_value_parameter_convention.py
python -m pytest -q -m integration tests/test_sysv_cxx_invisible_call.py tests/test_sysv_boundary_witnesses.py
```

### VTT receiver adjustment

The bounded H3×V4×V2 test keeps every phase method's return value zero.
It records the actual receiver during L construction and again after D
construction. With GCC 14.2 and Clang 19.1.7 at C++17, PIC, O0, V is 16
bytes after the start of D. The original VTT entry selects the construction
table at +56. Its virtual thunk reads the vcall displacement of −16.
Retargeting just this entry to V's address point at +16 selects a method
without an adjustment. The measured triples (V, construction receiver,
complete receiver) relative to D are (16, 0, 0) and (16, 16, 0). Linking
with `-Bsymbolic` changes relocations and keeps (16, 0, 0).

`SysvCxxVttDispatch.receiver_break` proves the difference for any base
address. `entryReport_exact` gives an equal diagnostic for one of three
representatives, including the reverse transition. This uses the named
L0 projection. Removing local names collapses the construction table in
the model's stripped projection. The existing stripped-DSO control checks
that the checker declines that conclusion. A control with no VTT finding
may still be UNCONFIRMED overall. Reproduce with
`python -m pytest -q tests/test_sysv_vtt_virtual_thunk.py -k virtual_thunk_receiver`.

### Empty-subobject conflicts and tail padding

The mixed-base experiment fixes a 16-byte aligned Layout containing a
Carrier with an int, an Empty base and a final int. When the bases share
a Tag ancestor, the second Tag must have a different address. Placing
Empty first moves Carrier by four bytes and the final int from byte
four to eight. Distinct ancestors permit co-location. Both variants
keep their complete size. GCC 14.2 and Clang 19.1.7 were exercised with
C++17, O2 and PIC. A changed implementation with the original order is
a separate control. A modified order with distinct ancestors is also
ABI preserving.

The [Lean export](../../formal/fixtures/sysv_cxx_mixed_base_reports.tsv)
contains four profiles at two levels. The full layout diagnostic has
four distinguishable outcomes, proved necessary and sufficient by
`minimum_reports` and `exact_report`. A preserving reorder has one order
finding. A breaking reorder has two base offsets, one field offset and
the order finding at L1. At L2 it also has the data-size change from
64 to 96 bits. ELF only and the two single-DWARF subsets cannot recover
the offset reports. The original and replacement probes establish
concrete byte offsets independently of the recorded bit operands.
These observations do not rule out a different extractor using less
information.

Run `python -m pytest -q tests/test_sysv_cxx_mixed_bases.py` to compare the
emitted text and operands to the two routes. The full native run took
112.46 s here, including three compiler/frontend combinations and all
weaker controls. The four representatives are a diagnostic reduction.
The test deliberately replays all eight rows to check refinement.
Run `python -m abiforge.run.sysv_boundary_audit --summary` for the current
ledger counts and evidence distribution.

### Joint normal-return effects

The same AMD64 leaf profile now includes RET or RET 8, an optional
MXCSR rounding-bit toggle, an optional x87 rounding-bit toggle and
an optional STD after the GPR sequence. The entry direction flag is
clear. The probe binds eagerly, reserves scratch space, saves the stack
pointer in R10 (untouched by these leaves) and restores the stack,
direction and FP controls before calling libc. Every symbol is padded
to 96 bytes in all three stripped builds.

The first ten-bit sweep took 2.43 s for 65,536 decoder inputs and 0.02 s
for 1,024 representatives. Those timings predate the MMX extension.

### Return after MMX and partially preserving providers

AMD64 §3.2.1 separately requires x87 mode at function boundaries. A
register-register MMX PXOR sets all x87 tags valid even when its two
operands coincide. EMMS clears them. The decoder accepts these two
instructions in the straight-line grammar. A memory source, SSE prefix,
unsupported instructions and FEMMS remain unclassified by that grammar.
FEMMS needs a CPU extension outside this baseline. Outgoing calls, control
flow and other MMX operations still need separate refinement.

The probe starts with empty tags. It samples byte four of a 16-byte
aligned 512-byte FXSAVE area before issuing EMMS, then restores the FP
controls, stack and DF before entering libc. The new mask has 11
components. The probe reads all 2,048 masks from both GCC and Clang
providers, including the changed preserving build, inverted masks and
the all-loss provider.

A caller can tolerate an earlier RBX loss and rely on R12. The generated
caller in `test_new_sysv_loss_despite_existing_violation` saves RBX and
checks R12. Its exit codes on the old, replacement and altered control
DSOs are 0, 1 and 0. The old checker returned UNCONFIRMED. The new one
reports BREAKING and names R12 alone. Losing no additional component
produces no finding, even when some old components are repaired. A change
within an already lost component is outside this particular observation.

`JointReturn.exists_caller` proves that a live set disjoint from old
losses but affected by new losses exists exactly when the replacement
loses a new component. `table_covers` preserves the verdict, code, symbol,
operands and text. The [clean](../../formal/fixtures/sysv_joint_return.tsv)
and [partial](../../formal/fixtures/sysv_joint_partial.tsv) tables each
have 2,048 entries. Their union has 4,094 distinct outcomes at a fixed
symbol. [The proof of minimum_reports](sysv-return-bound.md) establishes
that every complete enumeration needs at least this many reports.
The zero-loss and all-loss keys each repeat one outcome. A sweep
of 4,194,304 operand pairs matched the two tables in 42.20 s. The CLI
and hardware replay took 31.74 s on GCC and 32.22 s on Clang. These
measurements include different work and are not a speedup ratio.

Regenerate with `lake env lean --run SysvJointReturnExport.lean` and
the same command with the argument `partial` in `formal/lean`.
Run `python -m pytest -q tests/test_sysv_boundary_witnesses.py -k 'saved_register_matrix or new_sysv_loss or all_pairs_match_lean'`.
Use `python -m abiforge.run.sysv_boundary_audit --summary` for counts.

### Mixed prefixes under all paired evidence choices

The C++20 probe appends a long double after 0–6, 9 or 10 longs and 0–8
doubles, then passes Input, an unsigned long and a double. The last two
integer counts spill three and four words before the x87 argument. The
long double needs a 16-byte boundary. When SSE registers run out first,
the original mixed aggregate goes entirely on the stack and its trailing
integer takes the register used for the replacement's invisible pointer.
The original caller puts the address of a live guard in both possible
locations. Each of 81 calls must return 11 on the released and modified
preserving DSOs and 23 on the replacement.

The relative transport proof and the diagnostic proof have different
keys. The latter retains the original symbol and explicit argument index.
In particular a prefix of ten longs and eight doubles makes Input p19.
The [Lean export](../../formal/fixtures/sysv_prefix.tsv) covers all 81
indices and names as pairs, each with three evidence routes. The replay
checks 1,296 observations per compiler against 243 expected rows, plus
the corresponding changed controls. There are four paired DWARF cells,
five declaration cells including both asymmetric minima and seven with
insufficient evidence for each signature. This is a reduction for one
diagnostic with a fixed direction of change. It does not imply that
different relative transport traces have different diagnostics.

Run the invisible call test above. To refresh the table, run
`lake env lean --run SysvPrefixExport.lean` from `formal/lean` after
building `AbiLean.SysvCxxInvisibleCall`.

With Python 3.14 on the local Linux host the combined transport, native
and checker replay took 47.43 s with GCC and CastXML and 47.06 s with
Clang. These times include the complete evidence matrix. The 243 rows
are read as an oracle, so no separate native speedup is asserted.
