# C and C++ compatibility proofs and experiments

Use the [coverage map](VERIFICATION_COVERAGE.md) to find a theorem, its
input domain and its open assumptions. The [registry breakdown](VERIFICATION_COVERAGE.md#registry-coverage)
counts generated edit variants and independent comparisons. It cannot
measure the fraction of every possible C or C++ program covered by Lean.

## Start with the client

| Question | Where to look |
| --- | --- |
| Can the old executable still load and call a replacement library? | [Static ELF mapping](ELF_PROJECTION.md), [one versioned DSO](DSO_REPLACEMENT.md), [search and interposition](DSO_SCOPE.md), [transitive dependencies](NEEDED_GRAPH.md), [imports inside DSOs](RELAY_GRAPH.md) |
| Can changing only a data DSO change a return even if binding and exit status agree? | [GLOB_DAT, RELATIVE and the four selected bytes](DATA_RELOCATION.md) |
| Can a call fail after binding, and which read fails first? | [Zero-filled bytes, page permissions and precise faults](PAGE_ACCESS.md) |
| Which pages have already become read-only at a failed lookup? | [Ordered diagnostics, page protection and ten possible startup sequences](STARTUP_EVENTS.md) |
| What does a snapshot of a loaded process establish? | [Dynamic pointer adjustment, all file-backed bytes and the limits of reconstruction](LOADER_PHASES.md) |
| Can a prior relocation change the tables used by a later lookup? | [Live metadata reads, partial writes and a check for changed bytes](LIVE_RELOCATION.md) |
| Can the loader choose another file or resolve the two pointers in different libraries? | [Directory search and competing providers](OWNER_SELECTION.md) |
| Can both returns vary independently? Can equal normal returns hide a fault? | [Two versioned pointers into one owner](SHARED_READS.md) |
| Will unchanged source still compile? | [Source projection](SYSV_PROJECTION.md) and [language scenarios](../docs/contribute/plans/abiforge-formal-language-scenarios.md) |
| Can the result change, or the second call loop after a first return? | [Placed execution and local witnesses](lean/AbiLean/RelayLocal.lean), [whole deployments](lean/AbiLean/RelayAlternatives.lean) and [limits of finite evidence](DSO_SCOPE.md#limits-of-finite-evidence) |
| How do the proofs relate to product reports? | [Independent claim checks](CLAIM_VERIFICATION.md), [field-offset pilot](OFFSET_PILOT.md) and [evidence assumptions](#boundaries) |

**Two calls through forwarding libraries.** For supported
files, the inspector and the placed instruction machine yield the same
observation for every admissible placement and DSO relocation order.
Losing a previous pair is equivalent to a witness in one of seven first
discrepancy categories. [The proof and replay](RELAY_GRAPH.md) spell out
the loader, instruction and environment assumptions. These do not extend
to arbitrary ELF or C++ objects. The [plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
tracks the missing steps.

**Two calls through fixed providers.** The [data replacement proof](DATA_RELOCATION.md)
uses a different set of eligible files. Three binding failure stages and
four possible positions of a first changed byte suffice for the return
contract. [One client](lean/DataRealized.lean) requires all seven when
the witness meanings stay fixed. No claim about arbitrary object layouts
or source compatibility follows.

**Page access after binding.** The [four-page extension](PAGE_ACCESS.md)
identifies a denied pointer read, a denied word read or a changed value.
There are 17 local witnesses for losing a successful pair and 14 for
losing the previous exit. [PageCertificate](lean/AbiLean/PageCertificate.lean)
connects them to placed runs. [PageAlternatives](lean/AbiLean/PageAlternatives.lean)
compares sets of possible events under independently chosen permissions.

**Two reads from one owner.** The [shared data profile](SHARED_READS.md)
keeps the executable and two PIC readers fixed. [AliasReach](lean/AbiLean/AliasReach.lean)
characterizes reachable pairs of words using equality on their shared
bytes. [AliasSharp](lean/AliasSharp.lean) proves the exact count for each
overlap width on the pinned host. A failed second read retains the first
return. [AliasProbes](lean/AbiLean/AliasProbes.lean) recovers every mode
from the ordinary observation and one data-page denial.
[One observation can miss a change](lean/AliasRealized.lean).

**Choosing the provider of each read.** [OwnerCertificate](lean/AbiLean/OwnerCertificate.lean)
covers ordered directory search, version admission, first matching
definitions and execution with one or two data images. After lookup,
all permutations of the six or eight disjoint writes give the same
report. [OwnerLocal](lean/AbiLean/OwnerLocal.lean) ties a changed word
to its first differing byte in the winning images. Even a complete
event table can [hide whether the addresses coincide](lean/OwnerRealized.lean).
The [provider experiment](OWNER_SELECTION.md) distinguishes what the
client sees from what an instrumented observer can recover.

**Reading the tables again.** The [live loader](LIVE_RELOCATION.md)
fetches dynamic entries and all required tables before each write and
the final refusal or success. [LiveExact](lean/AbiLean/LiveExact.lean)
decides when every metadata fetch is invariant under arbitrary write
prefixes. [LiveTrace](lean/AbiLean/LiveTrace.lean) checks the trace and
the resulting client report for the admitted files. A missing first
definition leaves two writes in place. A missing second definition
leaves three. The [linked boundary case](lean/LiveRealized.lean) places
the end of the relocation table at the first destination address.

**Comparing observed memory.** The [startup model](LOADER_PHASES.md)
reads the dynamic segment again after adjusting pointer fields and
the executable's debugger entry. Its cache can revisit selected
objects at each relocation step. [PhaseProof](lean/AbiLean/PhaseProof.lean)
checks a raw snapshot against the full set of file-backed ranges,
the initialization and relocation writes and the resulting client
report. [PhaseLimits](lean/AbiLean/PhaseLimits.lean) proves that every
permutation of successful relocation stores explains the same snapshot
under this contract. Establishing glibc's actual order requires other
measurements.

**Checking early refusals.** [Startup events](STARTUP_EVENTS.md)
add the actual GNU_RELRO ranges and a model of successful protection
calls. [SealNames](lean/AbiLean/SealNames.lean) checks the fixed import
spellings, diagnostic suffix and every protection offset against the
numerical syscall stream. [SealClosed](lean/SealClosed.lean) identifies
exactly ten sequences after erasing addresses and the client report.
[SealSharp](lean/SealSharp.lean) proves that adding an unused earlier
provider changes the sequence while preserving the report.

**From the first lookup to the last diagnostic.**
[Discovery](DISCOVERY.md) verifies the ordered file probes, link-map
geometry, file-backed mappings, syscall argument and status against the whole
diagnostic stream and a filtered strace. The two-directory profile
has [26 attainable views](lean/DiscoverClosed.lean).
[Two different data files](lean/DiscoverAmbiguity.lean) explain the
same evidence while changing the return pair. [One measured byte](lean/DiscoverIdentity.lean)
separates this particular choice. Allow both 32-bit words to vary and
the [sharp bound](lean/DiscoverExact.lean) becomes 32 additional bits
with the full exit argument or 56 with only the status byte. For a
fixed mapping and write sequence, [DiscoverWindows](lean/AbiLean/DiscoverWindows.lean)
computes the file offsets needed to preserve the requested reads.
[Atomic replacement](lean/DiscoverRename.lean) shows how reopening
a path can supply the wrong bytes even with the same descriptor number.

**Which file was actually read?** [Retained objects](ORIGIN.md) connect
the annotated descriptor calls to sealed DSO samples. For a fixed host
and preload [one trusted sample](lean/AbiLean/OriginUnique.lean)
at the selected provider key suffices to determine the report from
an accepted annotated log. [OriginLimit](lean/OriginLimit.lean)
proves the exact remaining ambiguity if that association is lost.
Each compiler and language combination reproduced all
[24 views with a provider](lean/OriginViews.lean). The
[local diagnoses](lean/AbiLean/OriginLoss.lean) cover three refusals
and eight byte positions for the pair, or three refusals and one
combined change for the exit contract.

**When did the read happen?** [Ordinary files](LIFETIME.md) allow
replacement, shared descriptions, private stores, partial unmapping
and address reuse. [LifetimeClosed](lean/LifetimeClosed.lean) reuses
the selected ELF bytes and actual ordered stores of the origin model.
[LifetimeInterval](lean/AbiLean/LifetimeInterval.lean) classifies
the last effective change between any two probes at one address.
[LifetimeStream](lean/AbiLean/LifetimeStream.lean) separates a changed
answer from the absence of the next probe on an infinite schedule.

**Can two working builds fail when mixed?** [Record replacement](RECORD_REPLACEMENT.md)
proves the outcome for an old executable and a new library from separate
checks of their own source and ELF artifacts. It distinguishes loading
from value preservation and gives sharp test counts for distinguishing
integer positions.

**What if the library exports the data?** [Versioned objects](EXPORTED_OBJECT.md)
connect a GNU executable's GLOB_DAT slot with the new provider's bytes.
A successful binding can still leave a field outside the object. Lean
proves six local explanations and exhibits indistinguishable files for
observers missing the old client or the rebuilt reader.

**Which clients cover an old header?** [Direct field reads](HEADER_SOURCE.md)
start with source bytes. Lean checks grammar, binding and initialization,
locates the first failure and constructs a complete suite per old header.
A pair of replacements with identical exit status shows why observing the
full integer can matter.

**How far can a proof extend?** The [general boundary](COVERAGE_BOUNDARY.md)
separates extraction, both observation inclusions and the existence of
finite distinguishing prefixes. It includes a finite-branching theorem,
an explicit missing infinite behavior, optimal verdicts for incomplete
evidence and an adaptive testing limit. [CoverageSource](lean/AbiLean/CoverageSource.lean)
and [CoverageBinary](lean/AbiLean/CoverageBinary.lean) instantiate the
framework on different inputs.

**When are the tests complete?** [Repeated local opens](TIMED.md)
allow publications and data writes between commands of one fixed client.
[TimedSuite](lean/AbiLean/TimedSuite.lean) reduces preservation of all
successful finite histories to eleven probes for two readers and five
provider keys. [TimedBasis](lean/AbiLean/TimedBasis.lean) relates the
result to measured prefixes. [TimedClosed](lean/TimedClosed.lean)
separately compares relocation stores and the terminal decision after
edits between metadata reads.

To check these profiles with Lean 4.15.0, start at the repository root

```sh
cd formal/lean
lake build AbiLean.RelayLocal
lake env lean RelayAudit.lean
bash ../experiments/page_kernel.sh
bash ../experiments/alias_kernel.sh
bash ../experiments/owner_kernel.sh --reuse-alias
bash ../experiments/live_kernel.sh --reuse-owner
bash ../experiments/phase_kernel.sh --reuse-live
bash ../experiments/seal_kernel.sh --reuse-phase
bash ../experiments/discover_kernel.sh --reuse-seal
bash ../experiments/origin_kernel.sh --reuse-discover
bash ../experiments/lifetime_kernel.sh --reuse-origin
bash ../experiments/timed_kernel.sh --reuse-lifetime
bash ../experiments/coverage_kernel.sh
bash ../experiments/header_kernel.sh
bash ../experiments/record_kernel.sh
lake env lean -j1 -s 131072 RelaySharp.lean
```

The audits follow transitive proof dependencies. The page script includes
the earlier data certificates. See the native replay commands for
[relocated data](DATA_RELOCATION.md#reproduce),
[page faults](PAGE_ACCESS.md#reproduce),
[shared reads](SHARED_READS.md#reproduce),
[provider selection](OWNER_SELECTION.md#reproduce),
[live relocation](LIVE_RELOCATION.md#reproduce),
[post-binding snapshots](LOADER_PHASES.md#reproduce),
[ordered startup events](STARTUP_EVENTS.md#reproduce),
[file discovery](DISCOVERY.md#reproduce),
[retained objects](ORIGIN.md#reproduce),
[private mappings](LIFETIME.md#reproduce) and
[repeated opens](TIMED.md#reproduce). When checking a profile
on its own, omit the reuse flag to build its dependencies first.
The certificates use kernel
reduction. Older parts of the full library also use `Lean.ofReduceBool`.
The original field-offset experiment and its
own axiom report follow the module index.

## Layout

| Path | What |
|---|---|
| [`EXPORTED_OBJECT.md`](EXPORTED_OBJECT.md) | DSO-owned data, strong versioned binding, direct GOT loads, object bounds and limits of ELF-only observation. |
| [`RECORD_REPLACEMENT.md`](RECORD_REPLACEMENT.md) | LP64 layout, object bytes and displacements, matched and mixed builds, exact position test counts |
| [`HEADER_SOURCE.md`](HEADER_SOURCE.md) | Source bytes, a complete per-header client suite, first failing selections and the information lost by exit status |
| [`COVERAGE_BOUNDARY.md`](COVERAGE_BOUNDARY.md) | Greatest domain for exact translation and local explanations, finite tests and missing infinite observations |
| [`TIMED.md`](TIMED.md) | Complete suite for two repeated readers, Linux counterexample to cold tests and changed relocation decisions |
| [`LIFETIME.md`](LIFETIME.md) | Ordinary file histories, exact source bytes, last effective changes, restored values and silent schedules |
| [`ORIGIN.md`](ORIGIN.md) | Retained objects, ordered descriptor use, 24 views with a provider, and exact limits of file attribution |
| [`DISCOVERY.md`](DISCOVERY.md) | Ordered directory search, ELF link maps, two file mappings per DSO, 26 views and a limit on file identification |
| [`STARTUP_EVENTS.md`](STARTUP_EVENTS.md) | Ten address-free startup histories, seven first differences, RELRO and evidence at a partial refusal |
| [`LOADER_PHASES.md`](LOADER_PHASES.md) | Startup changes in PT_DYNAMIC, scheduled reads, final memory and a proof of what order information is lost |
| [`LIVE_RELOCATION.md`](LIVE_RELOCATION.md) | Fetches from current memory, exact byte checks, partial relocation traces and a linked boundary case |
| [`OWNER_SELECTION.md`](OWNER_SELECTION.md) | Directory permutations, version admission, competing providers, first changed bytes and limits of observation |
| [`SHARED_READS.md`](SHARED_READS.md) | Two versioned imports, six relocated slots, overlapping reads, joint returns, faults during either call and exact observation bounds |
| [`PAGE_ACCESS.md`](PAGE_ACCESS.md) | File-backed and zero-filled reads, post-binding faults, nondeterministic page policies and exact minima for two views |
| [`DATA_RELOCATION.md`](DATA_RELOCATION.md) | Two fixed providers, a replaceable data dependency, three binding failures and exact coverage of all first words and process exits |
| [`NEEDED_GRAPH.md`](NEEDED_GRAPH.md) | Transitive dependencies, two eager PLT relocations, partial binding and an exact 28-observation bound for a fixed caller |
| [`RELAY_GRAPH.md`](RELAY_GRAPH.md) | Eager PLT imports inside DSOs, absolute machine steps, infinite tail calls and a sharp 34-observation bound for a fixed caller |
| [`DSO_SCOPE.md`](DSO_SCOPE.md) | Ordered ELF lookup, interposition, nondeterministic scopes and the limits of finite evidence for divergence |
| [`DSO_REPLACEMENT.md`](DSO_REPLACEMENT.md) | A frozen client, one versioned shared library and an eager relocation through PLT, GOT and RET |
| [`ELF_PROJECTION.md`](ELF_PROJECTION.md) | Complete static ELF byte lists, a checked loader and direct call through RET, and a native Linux cross-check |
| [`SYSV_PROJECTION.md`](SYSV_PROJECTION.md) | When a projection preserves client failures, with a checked pair of MOV encodings, a direct source-read fragment and a GCC/G++ replay |
| `CLAIM_VERIFICATION.md` | [Reports checked against independent measurements](CLAIM_VERIFICATION.md), the phase campaign and the bounded domains |
| `VERIFICATION_COVERAGE.md` | [Theorem scope, C and C++ registry coverage and independent campaigns](VERIFICATION_COVERAGE.md) |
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
| `lean/AbiLean/ClangJointABI.lean`, `lean/ClangJointABIExport.lean` | 24 representatives for 192 ordered packing, enum-width and wchar-width profiles across x86-64, AArch64 and i386 |
| `lean/AbiLean/CAbiEvidenceFloor.lean`, `lean/CAbiEvidenceFloorExport.lean` | Minimum evidence for the bounded C/C++ witness inventory under the checked projection premises, exported to `fixtures/c_abi_evidence_floor.csv` |
| `lean/AbiLean/SysvCxxPermutations.lean`, `lean/SysvCxxPermutationsExport.lean` | Two old-client queries recover any of the six three-position orders and detect every change from the baseline. Both tasks have a lower bound of two. A fixed branch leaves the reconstruction bound unchanged. Verified on virtual slots, non-virtual bases, virtual bases, and one reordered branch of a virtual diamond. |
| `lean/AbiLean/SysvCxxEmptyBaseAddresses.lean`, `lean/SysvCxxEmptyBaseAddressesExport.lean` | Six orders of three empty base paths to the same type with fixed object size, alignment and payload offset. Two old-client address probes are minimal. All six comparisons are needed to retain the distinct L2 diagnostic classes. |
| `lean/AbiLean/SysvCxxTailPadding.lean`, `lean/SysvCxxTailPaddingExport.lean` | Four combinations of tail padding reuse by inheritance and by a potentially overlapping member. Two offset probes detect every break at fixed object size and alignment. The four L2 field-offset diagnostic classes require four comparisons. |
| `lean/AbiLean/SysvCxxEmptyMembers.lean`, `lean/SysvCxxEmptyMembersExport.lean` | Four adjacent-swap profiles for repeated and distinct potentially overlapping empty types. One address probe decides the binary contract. L2 separates an address move from a source-only designated-initializer break. |
| `lean/AbiLean/SysvCxxMixedBases.lean`, `lean/SysvCxxMixedBasesExport.lean` | Four layouts crossing a shared empty ancestor with one adjacent mixed-base swap. The data-bearing base offset is a minimal binary probe. The full L2 and native audit needs four profiles. |
| `lean/AbiLean/SysvCxxNestedPadding.lean`, `lean/SysvCxxNestedPaddingExport.lean` | Four profiles for padding reuse through a base and an overlapping member. One offset detects every break and two recover the whole profile. All four L2 field-offset diagnostic classes are needed once the offset operands are preserved. |
| `lean/AbiLean/SysvCxxUniqueStatic.lean`, `lean/SysvCxxUniqueStaticExport.lean` | Eight GNU binding and glibc namespace profiles for one template static. L0 decides the binding change. The sharing contract also needs the loading scope. Eight profiles are minimal for preserving the paired reports and loader observations. |
| `lean/AbiLean/SysvCxxGuardAbortWaiter.lean`, `lean/SysvCxxGuardAbortWaiterExport.lean` | Four profiles for a pending guard request when the owner throws or succeeds. Three representatives preserve the full traces. The second call result suffices to classify the sealed failure. |
| `lean/AbiLean/SysvCxxGuardContention.lean`, `lean/SysvCxxGuardContentionExport.lean` | Four local static contention profiles. Three representatives preserve the full frozen-client traces. The second call result classifies each profile. |
| `lean/AbiLean/SysvCxxGuardMultipleWaiters.lean`, `lean/SysvCxxGuardMultipleWaitersExport.lean` | Six profiles with two pending guard requests and up to two initial failures. Swapping the reader assignments preserves the normalized trace. Four representatives are necessary to preserve the traces. A later call decides compatibility in this matrix. |
| `lean/AbiLean/SysvCxxGuardReentry.lean`, `lean/SysvCxxGuardReentryExport.lean` | Eight defined reentry profiles. Six representatives preserve the full traces. The requested route and whether nested initialization starts suffice to classify each case. |
| `lean/AbiLean/SysvCxxGuardRetry.lean`, `lean/SysvCxxGuardRetryExport.lean` | Four local static initialization profiles. Three representatives preserve the full frozen-client traces. After the first call, one observation detects the change. |
| `lean/AbiLean/SysvCxxGuardSharing.lean`, `lean/SysvCxxGuardSharingExport.lean` | Eight profiles cover a localized guard, two glibc namespace arrangements and both call orders. Guard export evidence and namespace membership together determine replay compatibility. Eight profiles are necessary to retain all joint findings and traces. |
| `lean/AbiLean/SysvCxxGuardLazyPlt.lean`, `lean/SysvCxxGuardLazyPltExport.lean` | Twelve profiles vary a late export, visibility, and eager, cold-lazy or warm-lazy binding. The unresolved slot and late visibility refine the export finding. One cached result suffices. All twelve preserve the joint static and native traces. |
| `lean/AbiLean/SysvCxxGuardLoadTiming.lean`, `lean/SysvCxxGuardLoadTimingExport.lean` | Twenty-four profiles vary the visibility, appearance and timing of a seeded third provider, and consumer call order. The right consumer result is a minimum compatibility observation. Twenty-three representatives preserve all joint findings and candidate traces. Release controls preserve both call orders. |
| `lean/AbiLean/SysvCxxGuardMixedScope.lean`, `lean/SysvCxxGuardMixedScopeExport.lean` | Thirty-two profiles independently vary each DSO binding. Both per-side findings and first-load visibility suffice together. All profiles retain the joint finding provenance, relocated guard owners and native traces. |
| `lean/AbiLean/SysvCxxGuardThirdScope.lean`, `lean/SysvCxxGuardThirdScopeExport.lean` | Sixteen profiles vary independent third-provider guard and storage exports, visibility, and call order. Two client observations suffice and are minimal within the stated probe set. All sixteen retain the full joint export and runtime traces. |
| `lean/AbiLean/SysvCxxGuardConcurrentPlt.lean`, `lean/SysvCxxGuardConcurrentPltExport.lean` | Thirty-two profiles combine versioned PLT lookup with a waiting guard caller. The resolved target persists across guard abort and retry. The waiting caller result suffices for this contract, and all profiles preserve the joint findings and traces. |
| `lean/AbiLean/SysvCxxGuardTransitiveNeed.lean`, `lean/SysvCxxGuardTransitiveNeedExport.lean` | Twenty-four dependency-chain dlopen profiles and twelve startup pairs check a provider with version needs but no version definitions. Eighteen dlopen candidates preserve all joint findings and outcomes. |
| `lean/AbiLean/SysvCxxGuardWeakNeed.lean`, `lean/SysvCxxGuardWeakNeedExport.lean` | Independent GNU version-need and dynamic-symbol binding flags. Twenty-two of twenty-four profiles preserve joint ELF facts and frozen-client outcomes. |
| `lean/AbiLean/SysvCxxGuardUnversionedNeed.lean`, `lean/SysvCxxGuardUnversionedNeedExport.lean` | Thirty dlopen profiles and five startup shapes distinguish absent version definitions, empty nodes, unversioned symbol availability and the startup warning. Seventeen dlopen candidates preserve the joint reports. |
| `lean/AbiLean/SysvCxxGuardNeededVersion.lean`, `lean/SysvCxxGuardNeededVersionExport.lean` | Eighteen named version-need profiles distinguish version-node rejection at load time, missing symbol failure and a globally available rescue. Nine replacements retain the full normalized traces and diagnostic classes. |
| `lean/AbiLean/SysvCxxGuardVersionedPlt.lean`, `lean/SysvCxxGuardVersionedPltExport.lean` | Twenty-four late versioned PLT profiles. The requested version, visibility and unresolved slot predict the consumer change. Default lookup and name-only findings leave matching and mismatching versions indistinguishable. All twenty-four preserve the joint findings and traces. |
| `lean/AbiLean/SysvCxxGuardWeakScope.lean`, `lean/SysvCxxGuardWeakScopeExport.lean` | Sixteen profiles vary GNU unique versus weak guard and storage, first-load visibility, load order and call order. The binding finding and loader scope suffice together. All sixteen retain the joint findings and native traces. |
| `lean/AbiLean/SysvCxxUniqueRetention.lean`, `lean/SysvCxxUniqueRetentionExport.lean` | Four GNU unique binding and handle-lookup profiles. L0 and the lookup path together predict a retention change. Four cases retain the joint analyzer and loader observations. |
| `lean/AbiLean/SysvCxxVirtualMembership.lean`, `lean/SysvCxxVirtualMembershipExport.lean` | Enumeration of six directional insertion/removal edits and four controls. One width query detects all six incompatibilities. Querying only the retained virtual base misses an appended base. |
| `lean/AbiLean/SysvCxxIndirectMembership.lean`, `lean/SysvCxxIndirectMembershipExport.lean` | All 16 ordered pairs of indirect virtual-base path layouts. Two branch-size queries detect the 12 incompatible edits and are minimal even if the schedule also permits querying complete-object size. |
| `lean/AbiLean/SysvCxxCasts.lean`, `lean/SysvCxxCastsExport.lean` | All 16 pairs of RTTI access masks, with seven losses of existing cross-casts. Two native probes are minimal. L2 access diagnostics identify losses for declared bases. The L5 dependency diagnostic for the hidden factory can coincide for a gain and a loss. |
| `lean/AbiLean/SysvCxxExceptions.lean`, `lean/SysvCxxExceptionsExport.lean`, `lean/SysvCxxBaseCatchesExport.lean`, `lean/SysvCxxRethrowsExport.lean`, `lean/SysvCxxExceptionRetentionExport.lean`, `lean/SysvCxxExceptionDestructionThreadExport.lean` | All 36 hidden handler and cleanup pairs, nine direct-base access pairs, 16 nested rethrow pairs, 16 exception-ownership pairs and nine destruction-thread pairs. The declared catch model proves which L2 access operands and L0 RTTI bits identify lost handlers. The nested and ownership models each need two native observations. The destruction-thread contract needs one, and allows the phase to vary on the same thread. |
| `lean/AbiLean/SysvCxxExceptions.lean`, `lean/SysvCxxExceptionProviderUnloadExport.lean` | Nine transitions between immediate unload, an extra loader handle, and runtime `RTLD_NODELETE` promotion. One residency observation detects loss of the promise. The guarded reset is audited only when the original provider remains loaded. |
| `lean/AbiLean/SysvCxxExceptions.lean`, `lean/SysvCxxDiamondCatchesExport.lean` | All 16 ordered transitions in a public two-branch diamond. The two L2 edge observations are necessary and sufficient in this matrix to predict loss of the typed handler. |
| `lean/AbiLean/SysvCxxExceptions.lean`, `lean/SysvCxxDiamondAccessCatchesExport.lean` | All 16 ordered public/protected transitions in a shared virtual diamond. The handler stays matched while either of the two L2 access observations shows a public path. Both observations are necessary. |
| `lean/AbiLean/SysvCxxDiamondJoint.lean`, `lean/SysvCxxDiamondJointExport.lean` | All 256 ordered edits combining access and virtuality. Four edge observations are necessary and sufficient to decide loss of the handler. Nine live comparisons cover the ordered native traces. Seventy-two stored comparisons preserve those traces together with the complete set of diagnostic kinds, symbols, old and new values, and descriptions for the fixture. Both schedules have matching lower bounds. |
| `lean/AbiLean/SysvCxxDiamondRankedAccess.lean`, `lean/SysvCxxDiamondRankedAccessExport.lean` | All 81 ordered edits of the public, protected, and private access ranks on both virtual paths. Both path observations are necessary to detect loss of a typed catch. Four live comparisons preserve the directional traces. Twenty-six stored comparisons preserve the traces and exact narrowing diagnostics. |
| `lean/AbiLean/SysvCxxDiamondRankedJoint.lean`, `lean/SysvCxxDiamondRankedJointExport.lean` | All 1296 ordered edits combine both virtuality bits and both full access ranks. Four binary edge observations are necessary and sufficient to detect the 155 lost typed catches. Nine live comparisons preserve the directional traces. The 264 stored representatives are minimal for the traces and exact diagnostics together. |
| `lean/AbiLean/SysvCxxDiamondOuterAccess.lean`, `lean/SysvCxxDiamondOuterAccessExport.lean` | All 1296 ordered edits of the outer access ranks and lower publicness on fixed virtual paths. Four binary edge observations are necessary and sufficient to detect the 275 lost typed catches. Four live comparisons preserve the directional traces. The 117 stored representatives are minimal for the traces and exact diagnostics together. |
| `lean/AbiLean/SysvCxxDiamondFullRuntime.lean`, `lean/SysvCxxDiamondFullRuntimeExport.lean` | Enumerates 324 full access and lower-virtuality layouts and proves coverage of 104976 ordered pairs. The 5219 handler losses form a product of catching and non-catching layouts. Six edge bits are necessary and sufficient for loss. Nine ordered pairs are minimal for the runtime traces. A separate witness shows that runtime equivalence can leave different access diagnostics. |
| `lean/AbiLean/SysvCxxMemberPointers.lean`, `lean/SysvCxxMemberPointersExport.lean`, `lean/SysvCxxMemberPointerLayoutsExport.lean` | Nine hidden data and function member-pointer selections give 81 ordered pairs and need two observations, even allowing representation probes. The four declared layout pairs need one data-offset observation. |
| `lean/AbiLean/SysvCxxMemberTransport.lean`, `lean/SysvCxxMemberTransportExport.lean` | All 16 ordered pairs of parameter widths and packet field orders, with 12 incompatible transitions and four controls. Two native probes are minimal. Nine comparisons are minimal for preserving the diagnostics when equality agrees with the checked directional keys. The export maps every ordered pair to its representative. |
| `lean/AbiLean/SysvCxxNestedCalls.lean`, `lean/SysvCxxNestedCallsExport.lean` | All nine ordered pairs of three nested two-eightbyte layouts. Two native probes distinguish register and stack failures. Seven comparisons are minimal under the checked diagnostic projection, which merges the three identical-layout controls. |
| `lean/AbiLean/SysvCallAllocation.lean`, `lean/SysvCallAllocationExport.lean` | Composes already-classified named arguments over arbitrary finite lists. The 63 reachable register states are minimal for exact register and stack locations at a fixed stack cursor. The 441 transition rows cover seven argument shapes, with a proof that stack translation preserves decisions. GCC and Clang check each row and longer continuations. |
| `lean/AbiLean/SysvAggregateClassification.lean`, `lean/SysvAggregateClassificationExport.lean` | Recursive natural records and arrays feed the named-argument allocator. Positioned scalar pieces compose across fields and eightbytes. A shifted child disproves reuse of its isolated register class in an enclosing record. Eight shapes are minimal for the transport keys of 13 natural fixtures. Five shapes are minimal for the transport keys of eight GNU packed fixtures shared by GCC and Clang. A separate packed-array probe records where their lowering can diverge. For ordinary results Lean enumerates the seven transport routes and finds a minimal seven-layout basis. The hidden MEMORY result input composes with arbitrary finite named-argument lists. Both compilers check return placement and the argument shift for all 22 layouts. |
| `lean/AbiLean/SysvX87Transport.lean`, `lean/SysvX87TransportExport.lean` | Named x87 operands align to even eightbytes without spending either register bank. A two-eightbyte shift composes over arbitrary finite ordinary and x87 inputs. For the four result shapes and two input parities, six representatives are necessary and sufficient. Both compilers check stack placement and the ST0, ST0/ST1 and indirect return routes. |
| `lean/AbiLean/SysvVariadicCursor.lean`, `lean/SysvVariadicCursorExport.lean` | The caller's allocation and the callee's `va_list` cursors agree for any finite sequence of the four admitted promoted payload types. All 308 fixture cells are independently replayed. Twenty-six representatives are necessary and sufficient for their relative cursor updates and change in the required SSE count, preserving payload identity. |
| `lean/AbiLean/SysvVectorStack.lean`, `lean/SysvVectorStackExport.lean` | Full-width named vectors occupy one SSE index or spill with their 16-, 32-, or 64-byte alignment. Translation by 64 bytes composes across finite lists. All 216 cells retain their absolute locations. The minimum for the relative placements and required frame alignment is 105 representatives. |
| `lean/AbiLean/SysvCxxInvisibleCall.lean`, `lean/SysvCxxInvisibleCallExport.lean` | Composes the Itanium traits of mixed records with the SysV allocator. The hidden result pointer precedes the receiver and changes arbitrary named continuations as one leading INTEGER. Fifty-two cases are minimal for relative placement and the hidden decisions among 504 fixtures. Native calls also check parameter copies and destruction of the result. |
| `lean/AbiLean/SysvCxxWideVector.lean`, `lean/SysvCxxWideVectorExport.lean` | Nine Clang C++ vector argument and result transitions, including the last SSE slot, exhausted bank and INTEGER/SSE rollback. Four preserve placement, directional L2 findings and compatible frozen-client observations. |
| `lean/AbiLean/SysvCxxVectorPrefix.lean`, `lean/SysvCxxVectorPrefixExport.lean` | Twelve same-target prefix transitions from padded SSE to INTEGER/SSE and back. Seven preserve both placements, L2 diagnostic selection and frozen-client observations. |
| `lean/AbiLean/SysvCxxVectorPrefix.lean`, `lean/SysvCxxVectorDestructorExport.lean` | Twelve same-target transitions with a trivial or non-trivial prefix. Seven preserve the invisible reference and vector placements, trait and transport diagnostics, and compatible replay observations. |
| `lean/AbiLean/SysvCxxVectorSret.lean`, `lean/SysvCxxVectorSretExport.lean` | Twelve same-target transitions with direct and hidden-pointer C++ results. Seven preserve result placement, mixed-bank rollback, vector diagnostics and frozen-client observations. |
| `lean/AbiLean/SysvCxxVector512.lean`, `lean/SysvCxxVector512Export.lean` | Eighty-one transitions across Clang translation-unit and local target settings for a 512-bit C++ wrapper. Thirty-six preserve L2 placements and frozen-client outcomes, including mixed-width vector pairs, memory/register transitions, partial spills and mixed INTEGER/SSE rollback. |
| `lean/AbiLean/SysvCxxVectorTargetReturn.lean`, `lean/SysvCxxVectorTargetReturnExport.lean` | Twelve same-target transitions for local AVX-enabled and AVX-disabled functions. Five preserve the aligned stack, split-XMM, partial stack and YMM argument classes, the hidden-pointer, split-XMM and YMM return classes, and their L2 and frozen-client results, including mixed INTEGER/SSE rollback with a hidden result pointer and the placement of two vector arguments. |
| `lean/AbiLean/SysvCxxSpecialCalls.lean`, `lean/SysvCxxSpecialCallsExport.lean` | All 16 pairs of copy-parameter and destructor-return traits. Two native probes detect the 12 binary breaks. Nine comparisons are minimal under the verified directional diagnostic projection. |
| `lean/AbiLean/SysvCxxDeletedMoves.lean`, `lean/SysvCxxDeletedMovesExport.lean` | All 16 pairs of move and deletion states. One inherited-argument observation detects all ten GCC transport changes, including two indistinguishable from unchanged transport in the Clang projection. Eleven comparisons are minimal under the measured diagnostic projection. |
| `lean/AbiLean/SysvCxxDestructors.lean`, `lean/SysvCxxDestructorsExport.lean` | All eight subsets of the three Itanium destructor exports and all 16 ordered hidden cleanup and deallocation pairs. Three symbol lookups and two lifecycle probes are minimal in their respective models. |
| `lean/AbiLean/SysvCxxSecondaryDestructors.lean`, `lean/SysvCxxSecondaryDestructorsExport.lean` | Four exported-thunk subsets and sixteen ordered edits of two secondary destructor slots, with separate fixed-adjustment and virtual-base traces. Both loader probes and both client routes are minimal in their respective matrices. Nine comparisons preserve the directional trace classes. The virtual anchor requires the exact thunk pair. The separate vcall-word matrix enumerates four edits, proves a minimum of three directional pairs and shows either destructor route is sufficient when both share the word. The ordinary method matrix proves a minimum of three directional comparisons and one receiver observation. The covariant result matrix proves three comparisons. The joint receiver/result matrix proves nine directional comparisons and one non-null call that decodes both adjustment choices. The local receiver and result matrices prove three directional comparisons each. A local result word requires verified matching thunk names in both images. The local result RTTI matrix proves three directional comparisons and requires verified matching RTTI anchors in both images. The local direct-base RTTI matrix requires both the result and virtual-base anchors in each image and proves three comparisons per result visibility. The local leaf matrix replaces the base vtable export with a verified class descriptor and matching live type name. Its minimum is three comparisons per name visibility. The local non-leaf matrix checks both SI and VMI shapes, with the same three-comparison minimum for each kind. The local result-table matrix requires two verified primary vtables with equal spans and proves the same directional minimum. The unanchored-result model proves that missing anchors cannot distinguish compatibility, and that two frozen-client comparisons suffice and are necessary for the two outcomes. The unnamed-thunk model also requires two client witnesses even when the result words are retained. |
| `lean/AbiLean/SysvCxxVirtualDiamond.lean`, `lean/SysvCxxVirtualDiamondExport.lean` | Fourteen transitions of a shared-root virtual diamond. Two fixed method probes are necessary and sufficient for observing the bounded reorders. Seven comparisons retain the measured diagnostic projection. |
| `lean/AbiLean/SysvCxxVttDispatch.lean`, `lean/SysvCxxVttDispatchExport.lean` | Twelve pairs for a retargeted Itanium VTT entry and relink controls. Three comparisons preserve the named target diagnostic classes. One kind of native probe, observing construction on both sides, suffices for the bounded stripped cases. |
| `lean/AbiLean/SysvCxxVttLifetime.lean`, `lean/SysvCxxVttLifetimeExport.lean` | Sixteen pairs cross two independent Itanium VTT edits read during construction and destruction. Nine comparisons preserve the joint bidirectional diagnostics. Both lifetime probes are necessary for the stripped target comparison. |
| `lean/AbiLean/SysvCxxVttNested.lean`, `lean/SysvCxxVttNestedExport.lean` | Sixteen pairs for the same base constructor reached through a standalone VTT or a sub-VTT in a derived class. Nine comparisons preserve directional diagnostics. Both released-client routes are required when the VTTs are local to the provider. |
| `lean/AbiLean/SysvCxxCovariantReturns.lean`, `lean/SysvCxxCovariantReturnsExport.lean` | All 36 pairs of covariant spellings across nine fixed receiver/result layouts, including virtual bases. The qualified call is a minimal native probe. Five comparisons are minimal under the measured diagnostic projection. |
| `lean/AbiLean/SysvCxxElfVersions.lean`, `lean/SysvCxxElfVersionsExport.lean` | All 12 ordered release/replacement combinations for a versioned C++ member symbol. Three loader observations detect changes to both released bindings and the default. Seven L0 comparisons are minimal under the checked diagnostic projection. |
| `lean/AbiLean/SysvElfStorage.lean`, `lean/SysvElfStorageExport.lean` | All eight Linux AMD64 exported storage profiles. Observing storage kind, size and object alignment is minimal in the fixture. The same L0 placement warning can occur for both a declared ABI break and a compatible move. |
| `lean/AbiLean/SysvCxxTlsLifecycle.lean`, `lean/SysvCxxTlsLifecycleExport.lean` | Four combinations of private TLS initialization and thread-exit notification. Two old-client observations are minimal, even when the schedule can count completed destructors. |
| `lean/AbiLean/SysvCxxTlsHook.lean`, `lean/SysvCxxTlsHookExport.lean` | Four providers for one Itanium TLS initializer. The export bit decides mandatory binding. The first weak TLS read can differ when the export is absent. Three providers are minimal for the two frozen-client outcomes. |
| `lean/AbiLean/SysvCxxTlsHookVersions.lean`, `lean/SysvCxxTlsHookVersionsExport.lean` | Four GNU version topologies for one TLS hook. Two loader probes distinguish them, and all four distinct L0 diagnostic classes are necessary. The native audit checks the ordinary and sectionless images. |
| `lean/AbiLean/SysvCxxTlsWeakNeed.lean`, `lean/SysvCxxTlsWeakNeedExport.lean` | Twenty startup profiles distinguish version warnings, TLS hook binding and worker teardown. Two probes are necessary and sufficient to distinguish the five providers. |
| `lean/AbiLean/SysvElfTlsInterposition.lean`, `lean/SysvElfTlsInterpositionExport.lean` | Nine linker mode pairs for two ELF TLS definitions. Two frozen dependency orders detect every loss of sharing, and four representatives are minimal for the combined observations. The two symbolic-binding flag bits determine the bounded replay. |
| `lean/AbiLean/SysvElfTlsNamespaces.lean`, `lean/SysvElfTlsNamespacesExport.lean` | Fifty-four TLS profiles across base, shared new and isolated new glibc namespaces. Twenty-four runs preserve the joint namespace, ELF and frozen-client observations. |
| `lean/AbiLean/SysvElfTlsDlopen.lean`, `lean/SysvElfTlsDlopenExport.lean` | Eight glibc scope and linkage profiles. Provider flags alone cannot decide the compatibility outcome. Visibility before the second open and the L0 flag together suffice in this matrix. Three probes preserve the full native trace, and six representatives are minimal for the joint L0 and native observations. |
| `lean/AbiLean/SysvCxxTlsDlclose.lean`, `lean/SysvCxxTlsDlcloseExport.lean` | Four early-close profiles crossing TLS destructor registration and `DF_1_NODELETE`. Two probes suffice to classify the changes and reconstruct the modeled teardown order. The ELF flag determines final retention within the fixture, while the TLS registration still needs a runtime witness. |
| `lean/AbiLean/SysvCxxTlsNamespaceClose.lean`, `lean/SysvCxxTlsNamespaceCloseExport.lean` | Sixteen namespace, registration and NODELETE profiles with close and reopen observations. Ten preserve the joint ELF findings, runtime traces and released-client compatibility classes. |
| `lean/AbiLean/SysvCxxTlsTwoWorkers.lean`, `lean/SysvCxxTlsTwoWorkersExport.lean` | Sixteen TLS registration, join order and NODELETE profiles for two workers. Fourteen preserve the static diagnostic classes, native traces and compatibility labels. |
| `lean/AbiLean/SysvCxxTlsTeardownOrder.lean`, `lean/SysvCxxTlsTeardownOrderExport.lean` | Four cross-DSO registration profiles and three distinct teardown sequences. The number of callbacks and first destructor are a minimal native schedule. |
| `lean/AbiLean/SysvCxxTlsReentrant.lean`, `lean/SysvCxxTlsReentrantExport.lean` | Four profiles for TLS initialization from inside a destructor. A child registered during teardown runs after its parent and before the previously pending destructor. Two probes and three representatives are minimal for the bounded native observations. |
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

The Linux x86-64 vector input audit measures which artifacts from each
build preserve the tested diagnostic, including its symbol, operands and
message. It checks all 64 independent availability profiles for headers,
DWARF and compile information, with ELF from both builds in every profile.
A minimum requires a matching breaking result, a compatible control and
observations for all proper subsets. The runner keeps implementation sources
out of the comparison and checks that adding DWARF preserves the allocated
ELF sections, apart from the build ID.

```bash
python -m abiforge.run.sysv_cxx_vector_input_profiles \
  formal/fixtures/c_abi_evidence_floor.csv /path/to/cxx-vector-evidence \
  /path/to/vector-input-results --suite prefix
```

Use the fixture directory produced by the vector witness tests in
`formal-lean.yml`. Omit `--suite prefix` to measure all 24 declared vector
classes. The result JSON includes the profile outcomes and the report paths.

The inherited immovable-argument witness also has a static route. For
artifacts produced by GCC 14, the matching native GCC frontend preserves
the argument transport diagnostic with ELF and headers on each side.
The native GCC workflow compares a compatible rebuild and an immovable
replacement after removing their implementation sources. The Clang
comparison in the call-transport inventory records the API deletion
separately.

The stripped construction and lifetime VTT witnesses recover the
binary-level target diagnostic when the release build supplies a verified
debug companion with the local construction-vtable symbols. The
replacement needs only its ELF image because the replacement targets are
exported. The dispatch tests also compare compatible relinks against the
same release image.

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

The statements below concern the field-offset model.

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

This table describes the original `TYPE_FIELD_OFFSET_CHANGED` experiment.
The [proof coverage map](VERIFICATION_COVERAGE.md) gives the scope of
the separate call, ELF, source and runtime results.

| Layer | Status |
|---|---|
| Rule soundness relative to the model | **proved** in Lean |
| Python rule = Lean `fires` | **tested** exhaustively on `{None,0,32,64}²` against the Lean-computed table; *not* proved |
| Opaque downgrade = `Visibility.opaque` | tested on one fixture; the opacity detector itself is not modelled |
| ELF/DWARF/castxml extraction correct (`EvSound`) | **assumed**; one defect found and fixed; tested on fixtures only |
| Compiler/ABI premises (C layout, SysV x86-64, loads at fixed offsets) | **assumed**; observed with gcc 13.3 on one fixture |
| Not modelled | widths/partial overlap/bitfields, writes by the consumer, consumer-side allocation, inline functions in headers, C++ bases/vptr, alignment |

### SysV AMD64 call-boundary scope

The call proofs use LP64 and the standard SysV register banks. The table
records the composition boundary for each part of the calling convention.
The [C ABI inventory](../abiforge/model/c_abi_l2_inventory.py) also records
individual witnesses outside these compositional models.

| ABI obligation | Compositional coverage | Separate evidence or remaining composition |
| --- | --- | --- |
| Object classification and direct calls | [Recursive integer and SSE aggregate classification](lean/AbiLean/SysvAggregateClassification.lean) feeds [named allocation](lean/AbiLean/SysvCallAllocation.lean). Natural unions combine all declared alternatives at their common origin. [Default bit-field transport](lean/AbiLean/SysvBitFieldTransport.lean) models unsigned fields and zero-width separators. [Nested records and arrays](lean/AbiLean/SysvNestedBitFields.lean) compose their positions and strides. [Flat packed bit-fields](lean/AbiLean/SysvPackedBitFields.lean) add split eightbytes and scalar misalignment. | [Trailing unnamed bit-fields](lean/AbiLean/SysvUnnamedBitFields.lean) and odd-stride packed arrays have compiler-specific lowering. Packed nesting and unions, other bit-field union shapes, and union alternatives using vectors or x87 need further classification rules. |
| Returns and hidden parameters | [Ordinary aggregate results](lean/AbiLean/SysvAggregateClassification.lean) and [default x87 results](lean/AbiLean/SysvX87Transport.lean) cover the admitted register and result-buffer routes. | [Contained C++ special members](lean/AbiLean/SysvCxxInvisibleCall.lean) compose with the allocator for the mixed input and result records, including a receiver. Other source class forms have [separate special-member witnesses](../abiforge/README.md#special-members-and-invisible-references-on-sysv-amd64). |
| Wide stack arguments | [Full-width named vector placement](lean/AbiLean/SysvVectorStack.lean) handles register allocation, whole-vector spills, frame alignment and relative positions for arbitrary prior spill counts. | [Local target overrides](lean/AbiLean/SysvCxxVector512.lean) may use split carriers and have their own matrix. A unified classifier for vector fields inside arbitrary aggregates remains open. |
| Variadic argument consumption | [Variadic cursor composition](lean/AbiLean/SysvVariadicCursor.lean) relates `%al`, register-save offsets and overflow offsets for the four admitted promoted payloads. | [Variadic vector and over-aligned witnesses](../abiforge/model/c_abi_l2_inventory.py) exercise additional operand classes. Hidden format and value-consumption protocols need focused L4 or frozen-client evidence. |

A reduced schedule preserves only the observation used in its proof.
The union witnesses realize all seven modeled result routes. A MEMORY
argument still has its rounded size as a parameter. Collapsing MEMORY
arguments of different sizes would lose exact stack positions.
Relative stack offsets can share a representative across translated calls.
Exact diagnostic text requires a key that also preserves the report
operands and descriptions.

For a completeness claim, define the ABI observations a released client is
allowed to make, then associate each operation in that model with an inventory
entry. A class is closed when its summary preserves the observation under
composition, its generator reaches every required representative, and native
compatible and incompatible witnesses validate its evidence floor. Sizes,
offsets, symbol names and similar operands can remain parameters of a finite
set of rules. The inventory is complete for a profile when every admitted
operation has that proof and replay. Hidden protocols and behavioral promises
have their own declared observation and evidence boundary.

The [minimum-evidence inventory](fixtures/c_abi_evidence_floor.csv) records
the first checked evidence profile that distinguishes each bounded change
from its compatible control. L0 uses ELF metadata such as exported names,
versions and loader dependencies. L2 adds headers for declared layouts and
calling conventions. L4 adds focused source observations of protocols such
as variadic consumption and forwarding. Frozen clients observe the deployed
binary contract for a particular input or sequence. Native register probes
can identify the cause of a failure before a client runs. The unnamed
bit-field receipt records the verified argument and result registers, the
L2 verdict and the frozen-client verdict for the same upgrade.

For a comparison of two builds, the inputs are their binaries and available
debug information, public headers, compilation records, or source trees.
The generator's clients validate the expected outcomes in the test campaign.
For each diagnostic, an input profile is sufficient when it reproduces the
full-profile diagnostic for the incompatible pair and accepts the compatible
control. A minimal profile has no sufficient proper subset among the tested
profiles. A runtime-only witness does not establish a diagnostic from the
two builds.

The [layout input campaign](../abiforge/run/sysv_cxx_layout_input_profiles.py)
checks all 16 assignments of headers and DWARF to the two ELF operands
for each C++ layout class. It can also consume the generated C and C++
declaration controls. The campaign accepts a debug-bearing rebuild only
after its allocated sections match the released fixture.
An artifact profile counts as minimal only after all its proper subsets
have been compared on both the compatible and incompatible pairs.

```sh
python -m abiforge.run.sysv_cxx_layout_input_profiles /tmp/cxx-layout-evidence /tmp/layout-inputs \
  --c-contracts /tmp/c-client-contracts
```

The Linux campaign verifies 11 inventory entries against native receipts
in `evidence-floors.json`. The Clang artifact links two declared C/C++
layout changes to L2, and five variadic protocols, three direct parameter
effects and one bounded lifecycle case to L4. The parameter effect profiles
cover conditional calls to `free`, a changed length passed to `memset`,
and callback invocation counts. The lifecycle check compares the return
after up to four calls with selectors 0, 1, and 2 from initial local counter
state. A native fixture checks the shortest reported history and the
explicit open, close, reopen sequence. The variadic comparison
attributes the finding to L4. The Clang campaign verifies the diagnostic
with both unstripped and stripped libraries, using public headers,
compilation commands and sources for both builds. Each row includes the
compatible control and the incompatible result. The
CastXML artifact checks the same five variadic protocols and records the observed
frozen-client boundary for that backend. The inventory count in these
artifacts describes the full Lean table. The `classes` object contains
the entries verified by this audit.

The same campaign checks 20 additional transport entries in
`sysv-transport-evidence-floors.json`. It uses the receipts already produced
by the GCC/CastXML and Clang replays. Both routes verify compatible controls
and L2 diagnostics for 18 classes. The two compiler-dependent bit-field
classes leave L2 unchanged and require a frozen client. The audit fails
when a backend receipt or a required boundary case is missing. Wide-vector
replay retains the compiler evidence when the host cannot execute AVX.
The named and nested rollback clients pass two trailing doubles so the
replacement reads a known value after the aggregate moves from the stack
into SSE registers. Both clients return 41 on the old and compatible
libraries and 29 on the incompatible library.

`sysv-elf-evidence-floors.json` checks 25 ELF binding and TLS inventory
entries. Eleven are observable through ELF at L0. Declared TLS alignment
requires L2, with a placement-only control that keeps the same L0
observation. Thirteen TLS behavior cases use an old client. The audit
checks unchanged static evidence at the compared levels for each of
those client observations. For `dlopen` promotion and `dlmopen` namespace
isolation, this comparison covers the ELF evidence. The close and reload
matrices also compare L2 and L4/L5. A `NODELETE` change is visible at L0.
The symbol-version replay uses GCC. The storage, initialization and
interposition replays use both GCC and Clang.
Changing the default ELF version changes unqualified lookup. The already
versioned clients in that case still resolve the same bindings.

`sysv-cxx-layout-evidence-floors.json` checks 18 L2 entries against the
native C++ layout and virtual-membership matrices. Seventeen entries
cover binary changes, including virtual slots, empty-base addresses,
padding reuse and direct or indirect virtual bases. The designated
initializer entry preserves the old-client trace and rejects source
recompilation. The padding and empty-subobject matrices record and check
the actual Clang and CastXML header frontends.

`sysv-cxx-dispatch-evidence-floors.json` links 32 construction and
destruction dispatch entries to the native campaign. Ten are visible at
L0 through named VTT targets, exported destructors or exported thunks.
Twenty-two require an old client for stripped or local VTTs, hidden
destruction policies or virtual-call and covariant adjustments. The
stripped construction control includes a compatible relink with the same
partial assurance as a real changed target. The export-removal controls
preserve virtual destructor behavior while the directly linked loader
probe loses the removed thunk.

`sysv-cxx-rtti-evidence-floors.json` checks 18 cast and exception
entries. Exported RTTI signals two classes at L0. Nine declared
inheritance contracts have L2 findings, including access narrowing that
can remove an old typed handler. Seven hidden classes require the frozen
client. The hidden cast control has the same source finding as the
incompatible pair but keeps every previously available target. Throw,
cleanup, destruction-thread and unload replays supply the other
client-observable distinctions.

`sysv-cxx-call-evidence-floors.json` checks 14 member-pointer, call
transport and covariant-return entries. Eleven have L2 findings. The
offset-zero covariant case has a compatible finding and preserves the
released caller's result. Two hidden member-pointer values and the GCC
inherited immovable argument require frozen-client observations. The
immovable replay records the GCC and Clang provider traces for the same
released caller, alongside the separate source-level API diagnostic.

`sysv-cxx-vector-evidence-floors.json` checks 24 L2 vector entries against
Clang's observed carrier placement and preserves the emitted diagnostic
text. The same frozen executable exercises the compatible provider and
the safe entry points in the incompatible provider. Compiler placement
establishes the incompatible call. The audit records partial evidence in
`compiler_only` when the host cannot execute the selected ISA, and those
entries remain pending in the native rollup.

`sysv-cxx-guard-evidence-floors.json` checks 24 local-static entries with
GCC and Clang. Five have L0 ELF evidence. Nineteen record what the
released clients see across initialization policies, load scopes,
preemption, version requirements and post-close lookup.

`sysv-evidence-progress.json` lists the Lean entries audited by the
workflow, their source reports and the remaining entries by floor. The
workflow rejects duplicate classes, inventory drift and floor mismatches.
Every inventory entry must have a receipt. Entries with only compiler
observations appear under `compiler_only_reports` and remain pending
until a capable runner replays their clients. The verified count
measures native audit coverage of the declared inventory.

The [named signed bit-field model](lean/AbiLean/SysvSignedBitFields.lean)
certifies a separate L2 obligation. Signedness changes the interpretation
of a high-bit payload while its register class, size, alignment and
offset remain identical.

The [union bit-field matrix](lean/AbiLean/SysvUnionBitFields.lean) records
two evidence floors. A declared named bit-field changes the carrier and
is visible at L2. A zero-width alternative can change the carrier when
the provider compiler changes. Native register probes and frozen clients
verify that compiler-specific contract.

The [over-aligned record model](lean/AbiLean/SysvOveralignedRecords.lean)
composes two stack-passed 64-byte scalar records with declared alignments
of 16, 32 or 64 bytes. It proves that 54 representatives preserve the
record alignments and the relative placement of both records and the
trailing parameters for any prior count of spilled integers. The same
state applies to a register return with six preceding integer parameters
and to a hidden-result return with five. Native replay observes both call
forms. Other record shapes and alignment ranges have separate coverage.

The [aligned result model](lean/AbiLean/SysvAlignedResults.lean) covers
caller-provided storage for a 64-byte MEMORY result at alignments 16, 32
and 64. A replacement accepts every original result buffer exactly when
the new alignment is at most the old alignment. Lean proves that 12 of
21 address cases suffice to retain the alignment pair and its outcome
for every old-valid pointer. The native receipt keeps this result
precondition separate from the placement of explicit stack arguments.

The [flexible row model](lean/AbiLean/SysvFlexibleRows.lean) fixes an
eight-byte record prefix and four-byte unsigned elements. A changed row
width preserves the address of a common column in row zero. In any later
row the address stays equal exactly when the widths agree. The 28 minimum
representatives retain the ordered width pair and the same-address or
moved outcome across 96 sampled cases. These claims concern reads within
allocated tail storage. The exact byte offsets remain parameters of the
indexed-address rule.

The [flexible callback model](lean/AbiLean/SysvFlexibleCallbacks.lean)
keeps every pointer slot at the same offset and compares the SysV
argument and result carriers of the stored callback. It proves four
minimal representatives for the two independent change decisions in
the 16 ordered scalar signature pairs. Native replay observes both
register banks, and L2 tracks the declared callback signature.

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

The [Linux x86-64 expansion plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
orders the remaining work and defines the exit test for each stage. The
next data experiment follows a GOT reference to an exported object and a
local relocated pointer. Existing call, data and C++ rules still need to
be connected to the same placed execution.

### Next rules worth formalising

For the field-offset pilot, the missing observations include consumer
allocation, access width and the effect of unknown extraction evidence.
Use the existing [layout and call proofs](#sysv-amd64-call-boundary-scope)
when specifying those operations. An invalid access requires its own
outcome and cannot be assigned a fabricated return value.

## Field-offset pilot

[Run the independent field-offset checks and review the rollout plan](OFFSET_PILOT.md).
