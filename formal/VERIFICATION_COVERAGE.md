# Proof coverage and verification campaigns

**What fraction of C and C++ is proved?** There is no established
denominator for all source programs, client contracts or SysV executions.
The project has exact results for specified input languages and separate
counts for edit schedules, real fixtures and checker comparisons. A point
in one of those schedules can have a model answer while the proof connecting
its source or machine semantics to that answer is still missing.

## Which claim is closed

Fix the old client, target and runtime, deployment options, legal inputs
and observation. Require the old release to satisfy the contract. A loss
occurs when the new release violates that same contract. For a source
contract hold the **source** fixed and rebuild. For a binary contract hold
the **executable bytes** fixed. For a behavior contract specify which
values, refusals or nonterminating executions are permitted.

| Layer | Quantified result and proof entry point | Remaining boundary |
| --- | --- | --- |
| Projection | [SysvProjection.factors_iff](lean/AbiLean/SysvProjection.lean) characterizes exactly when equal projections force equal verdicts. A simulation with progress relates hidden steps, contacts and terminal results. | Construct the simulation and prove its domain and progress for each new semantics. An unobserved infinite loop defeats finite-prefix reasoning. |
| General SysV contact model | [SysvBoundary](lean/AbiLean/SysvBoundary.lean) locates the first differing contact in a finite comparison. Inputs and histories can vary without a fixed length bound. | Contacts are already expressed in the model. A different contact need not violate a client contract. The [boundary audit](../research/standard-space/sysv-boundary.md) maps native cases to this vocabulary. |
| ELF admission and eager binding | [RelayFiles.parseApp_iff](lean/AbiLean/RelayImages.lean) and [RelayContract.binding_complete](lean/AbiLean/RelayContract.lean) cover the declared byte profile, transitive dependencies, strong versions and eager JUMP_SLOT requests, including calls between DSOs. | Eligible files are supplied. Search policy, alternate hash formats, weak lookup and initialization have no general translation here. |
| Placed calls and returns | [RelayFiles.runs_at_iff](lean/AbiLean/RelayDeployment.lean) equates graph observations and absolute instruction runs at every admitted placement and relocation order. [RelayContract.placed_replacement](lean/AbiLean/RelayLocal.lean) gives exact local evidence for a lost pair. | Two call sites, an immutable record, tail transfers, one saved return address. The machine and the dynamic linker are modeled. Their implementation on Linux is tested. |
| Data replacement | [DataAgreement.domain_iff](lean/AbiLean/DataAgreement.lean) characterizes the raw inputs. [DataRun.all_orders](lean/AbiLean/DataRun.lean) connects the RELA record and global lookup to placed execution. [DataContract.loss and unique](lean/AbiLean/DataContract.lean) classify loss of a successful return pair. | [Fixed function providers](DATA_RELOCATION.md), one versioned pointer, one nonnegative relative addend, initialized data and disjoint eight-byte writes. Access faults are treated in the next row. |
| Page access after binding | [PageCertificate](lean/AbiLean/PageCertificate.lean) characterizes the supported inputs by unique graph or machine outcomes. It proves exact witnesses for a lost return pair or exit at independent placements. [PageAlternatives](lean/AbiLean/PageAlternatives.lean) compares sets across policies. | [Four-page profile](PAGE_ACCESS.md), one relocated pointer and one word, including unaligned and zero-filled bytes. Two page choices after binding. Linux mapping, signal behavior and changes to permissions are tested externally. COPY, TLS, concurrent mutation and recovery remain open. |
| Two reads from shared data | [AliasCertificate](lean/AbiLean/AliasCertificate.lean) connects raw inputs, lookup refusal and placed execution to unique events. [AliasReach](lean/AbiLean/AliasReach.lean) lifts joint byte constraints to reachable file replacements. [AliasProbes](lean/AbiLean/AliasProbes.lean) gives a two-mode criterion for preservation of possible events. | [One owner](SHARED_READS.md), two versioned imports and six disjoint writes. Realizing every coherent pair at given offsets needs an editable file-backed seed there. Zero-fill is included in the necessary condition. Fixed reader code, snapshot lookup and immutable data exclude competing definitions and mutations between calls. |
| Directory search and competing definitions | [OwnerCertificate](lean/AbiLean/OwnerCertificate.lean) proves coverage and projection for every admitted search, policy and placement. [OwnerLocal](lean/AbiLean/OwnerLocal.lean) locates the first changed byte. [OwnerSearch](lean/AbiLean/OwnerSearch.lean) compares entire rows across directory orders. | [One required data library and at most one earlier leaf](OWNER_SELECTION.md). A frozen directory map, exact versions, eager lookup and one post-binding policy shared by both leaves. A present file outside the grammar can leave the input unsupported. General glibc search remains open. The following row addresses repeated reads. |
| Current memory during relocation | [LiveTrace](lean/LiveTrace.lean) proves input coverage and two-way correspondence of traced execution and the inspector. [LiveExact](lean/AbiLean/LiveExact.lean) characterizes preservation of raw metadata under all write prefixes. [LiveCertificate](lean/AbiLean/LiveCertificate.lean) transfers the loss equivalences. | [Same owner profile](LIVE_RELOCATION.md) with an additional local range check for the placement-independent result. Fixed mappings and eager lookup. A changed raw byte need not affect the client. The ordering evidence on glibc is at object and binding level. |
| Startup and captured memory | [PhaseCertificate](lean/AbiLean/PhaseCertificate.lean) proves coverage and loss equivalences with dynamic adjustments in caller memory. [PhaseProof.verify_iff](lean/AbiLean/PhaseProof.lean) relates a raw capture to a complete ready trace, every file-backed byte and a report. [PhaseLimits](lean/AbiLean/PhaseLimits.lean) characterizes all possible orders given the same bytes. | [Selected images and placed addresses](LOADER_PHASES.md). The cache policy is a model parameter. A capture cannot identify the actual loader schedule, validate an earlier refusal or authenticate its own origin. |
| Ordered startup and RELRO | [SealClosed](lean/SealClosed.lean) proves exactly ten sequences of address-free loading marks. [SealSharp](lean/SealSharp.lean) proves seven first differences under an explicit trace contract. [SealNames](lean/AbiLean/SealNames.lean) relates diagnostic bytes, placement and syscall offsets to execution. | [One effective GNU_RELRO page per selected object](STARTUP_EVENTS.md), after successful discovery. The raw search prefix and numerical trace extraction are external. Binding-to-store intervals are protocol assumptions. The marks omit the returned values. |
| Search through return | [DiscoverExecution.through_exit](lean/DiscoverExact.lean) joins the diagnostic and syscall streams to the same mappings, relocation writes and modeled registers before exit. [DiscoverClosed](lean/DiscoverClosed.lean) proves exactly 26 views. [DiscoverMemory](lean/AbiLean/DiscoverMemory.lean) proves DSO segment agreement across common writes. | [Two installation directories](DISCOVERY.md), two private mappings from the same descriptor per DSO and no BSS. The filtered trace, environment and association with immutable file bytes are trusted. [A collision](lean/DiscoverAmbiguity.lean) demonstrates what the logs omit. |
| Retained DSO evidence | [OriginClosed.through_stop](lean/OriginClosed.lean) follows the descriptor, both mappings and the same stores through refusal or return. [OriginUnique](lean/AbiLean/OriginUnique.lean) proves report uniqueness at fixed host and preload given the annotated trace and the selected provider's bytes. | [24 exact views](ORIGIN.md#coverage-denominator) with a provider. Acquisition, authentication and kernel semantics remain trusted. [OriginLimit](lean/OriginLimit.lean) proves an exact counterexample when candidate and alleged sample can both change. |
| Repeated local opens | [TimedSuite.complete_iff](lean/AbiLean/TimedSuite.lean) reduces preservation of every successful finite history to eleven probes. [TimedBasis.exact_iff](lean/AbiLean/TimedBasis.lean) connects them to observed prefixes. | [Seven obligations](TIMED.md) apply to the archived baseline and all are present. This contract assumes the two-reader state and update rules. The general loader translation is open. |
| Edits between relocation decisions | [TimedClosed.through_binding](lean/TimedClosed.lean) derives termination and a unique first difference in stores or stop for a selected DSO after initial cache setup. | A decode failure is unsupported. The schedule of glibc's individual reads, the initial cache and the subsequent client outcome require separate evidence. |
| Ordinary files and intermediate reads | [LifetimeClosed.through_stop](lean/LifetimeClosed.lean) proves a smallest set of backing offsets after the same ordered stores. [LifetimeInterval.verified](lean/AbiLean/LifetimeInterval.lean) proves the exact cause criterion for every pair of probes of the same address in any accepted log. | [Five reachable causes](LIFETIME.md#what-counts-as-a-change) of a net value change. Acquisition, timing, Linux private page semantics and observation of a hole remain trusted. No translation of arbitrary loader schedules. |
| Whole deployments | [PhaseRefinement](lean/AbiLean/PhaseRefinement.lean) preserves the relocation trace in both directions on the startup domain. [PhaseChoices](lean/AbiLean/PhaseChoices.lean) characterizes loss of a guarantee by one bad choice and loss of a possibility by witnesses for every new choice. [PhaseTotal](lean/PhaseTotal.lean) constructs a verifying model stream for each achievable return. | Nonempty sets of admitted alternatives with a fixed client. No mixing outcomes from different calls or deployments. Infinite sets may require infinitely many witness obligations. |
| Nondeterminism and divergence | [RelayAlternatives.placed_complete](lean/AbiLean/RelayLocal.lean) covers families of whole deployments, including cycles before and after the first return. [ReturnLimits.no_exact_certificates](lean/AbiLean/ReturnLimits.lean) rules out a complete finite-certificate verifier expressible in the unbounded language for loss of eventual return. | The relay graph has finitely many targets. The negative theorem on unbounded programs needs the translation and verifier assumptions of `transfer` to apply elsewhere. Thread interleavings, fairness and signals are separate obligations. |
| C and common SysV data and calls | [Recursive aggregate classification](lean/AbiLean/SysvAggregateClassification.lean), [call allocation](lean/AbiLean/SysvCallAllocation.lean), [variadic consumption](lean/AbiLean/SysvVariadicCursor.lean) and [pointer conversions](lean/AbiLean/PointerConversion.lean) prove rules for their admitted types and states. | Join these classifiers to actual calling sequences, including spills, pointers, object bounds and result buffers. See the [composition inventory](README.md#sysv-amd64-call-boundary-scope). |
| Itanium C++ ABI | Separate models cover [invisible arguments](lean/AbiLean/SysvCxxInvisibleCall.lean), [member pointers](lean/AbiLean/SysvCxxMemberPointers.lean), [construction tables](lean/AbiLean/SysvCxxVttLifetime.lean) and [typed catches and cleanup](lean/AbiLean/SysvCxxExceptions.lean). | Link emitted tables, thunks, RTTI, exception metadata and object lifetimes to a common loader and machine. An extern C function compiled as C++ exercises no virtual dispatch. |
| Versioned DSO-owned object | [ExportLink.returns_iff](lean/AbiLean/ExportLink.lean) covers source layout, GLOB_DAT and bounds on the old offset in new storage. [ExportBoundary.complete](lean/AbiLean/ExportBoundary.lean) proves six explanations over four axes. [19 measured scenarios](EXPORTED_OBJECT.md) exercise the profile, including a read past a symbol with no numeric change. |
| Matched builds to a frozen call | [RecordAgreement.accepted and complete](lean/AbiLean/RecordAgreement.lean) relate LP64 field paths, stored bytes and two matched ELF builds to source, availability, rebuilt and frozen observations. [RecordFamily](lean/AbiLean/RecordFamily.lean) gives exact position test counts for type-correct initializer trees. | [Record replacement](RECORD_REPLACEMENT.md) uses all-int records and an eight-byte executable-owned object. The library receives its address. Compiler and packer provenance, mixed scalar layout and the opposite ownership direction remain open. |
| Direct reads from source files | [HeaderCheck.complete](lean/AbiLean/HeaderCheck.lean) characterizes both losses from bytes and locates five possible causes. [HeaderSuite.complete](lean/AbiLean/HeaderSuite.lean) reduces all old-valid clients to one finite family per old header. | [Restricted source rules](HEADER_SOURCE.md), one include and local declaration macro, nested integer fields and no resource bounds. Native agreement on 26 pairs is evidence about the compilers. General compiler conformance and emitted ABI layout remain open. |
| Source API and rebuilt behavior | [SourceProjection](lean/AbiLean/SourceProjection.lean) separates failure to rebuild from changed reads over elaborated names and public aggregates at arbitrary finite depth. [CompatibilityProjection](lean/AbiLean/CompatibilityProjection.lean) combines that source fragment with a terminating binary read under an explicit restoration premise. | Beyond the direct-read grammar, translation from raw C/C++ tokens, macros, overload sets and template instantiations remains open. |
| Production checker | [Independent claim verification](CLAIM_VERIFICATION.md) and compiler replays test extraction and verdicts on selected artifacts. | For each evidence level prove the requested diagnostic factors through its observations, then connect extraction, matching and policy. A kernel proof about a model does not verify the Python implementation. |

### What the finite numbers mean

* The [direct-reader client](NEEDED_GRAPH.md) has a sharp bound of 28
  observations. [Forwarding DSOs](RELAY_GRAPH.md) admit six additional
  loop outcomes. For a fixed supported caller the bound is 34. A real
  executable attains it. These are two overlapping profiles.
* The seven relay witnesses identify the first lost obligation against
  a successful pair. Three concern binding and four concern the calls.
  A different observation, such as a single exit byte, has different
  equivalence classes. The [literal certificate](lean/RelaySharp.lean)
  proves irredundancy only with those witness meanings.
* [Replacing only the data owner](DATA_RELOCATION.md) changes the
  observation space. One 32-bit word can vary. The other return stays
  fixed. Counting the three distinct binding errors gives upper bounds of
  **2³² + 3** full observations and **19** with only the exit byte after
  success. [DataSharp](lean/DataSharp.lean) proves both bounds tight on
  one fixed host by constructing the entire 32-bit range from four
  editable bytes. [Seven local witnesses](lean/DataRealized.lean) classify a
  lost pair for this profile. The four return witnesses are byte positions,
  distinct from the relay categories. The counts cannot be added together.
* Under [page policies](PAGE_ACCESS.md), a lost pair has 17 local causes
  and a lost exit has 14. Retaining the fault site, first denied byte
  index and reason while hiding its address gives exact minima of
  **2³² + 13** or **29** individual cases on this host. If one installation
  can be exercised under every policy, [PageMinimum](lean/PageMinimum.lean)
  proves the respective minima are **2³² + 3** and **19** installations,
  including absence. Keeping the relative address gives an upper bound
  of **2³² + 9,219** detailed events. [Two files](lean/PageRealized.lean)
  show why the address can matter.
* With [two pointer readers](SHARED_READS.md), a distance of `d` bytes
  permits exactly `2^(8*(4 + min(4,d)))` successful pairs given an
  editable seed. [The pinned host](lean/AliasSharp.lean) attains every
  overlap width. Its catalogs require **30** first witnesses for loss of
  the pair or **23** for loss of a successful exit, with the given witness
  meanings. Hiding fault addresses while keeping the first result on a
  second fault gives an exact minimum of **2⁶⁴ + 8 × 2³² + 14** individual
  installation and mode combinations to exhibit every view. To compare
  two supported installations for equality of possible **full** events,
  [two controlled modes](lean/AliasRealized.lean) suffice and one can fail.
  This last result uses both words and precise faults, including addresses.
* With [competing providers](OWNER_SELECTION.md), the 30 and 23
  diagnoses remain necessary and sufficient for the same two contracts
  after a successful baseline. [OwnerMinimum](lean/OwnerMinimum.lean)
  embeds the earlier examples, so these counts overlap the previous row.
  When equal offsets select distinct editable images, all 2⁶⁴ pairs
  become attainable. For fixed inputs, one open-page report with
  providers and offsets, or two event-only probes, reconstructs the nine
  policy observations at the respective level of detail. Even all nine
  events can [hide address sharing](lean/OwnerRealized.lean). These
  results concern observations of admitted binaries. They give no
  coverage fraction for source programs or arbitrary Linux deployments.
* With [live metadata reads](LIVE_RELOCATION.md), seven or nine decodes
  include the final stop check for a complete six- or eight-write tape.
  Missing definitions leave two or three committed writes. The
  [guarded minimum proof](lean/LiveMinimum.lean) retains both earlier
  catalogs and all 2⁶⁴ pairs. The 100 measured deployments include the
  earlier 96 plus four boundary cases. The 488 stores checked against
  Lean are reconstructed from ELF and observed loader decisions at fixed
  model addresses. They are not additional independent test cases.
* [Startup and capture](LOADER_PHASES.md) take the 60 successfully
  linked configurations from those same 100 deployments. Four builds
  produced 276 image observations. The Lean CLI checked all 1,082,048
  file-backed bytes, including 1,140 dynamic updates and 432 relocated
  words at the measured load bases. BSS and page permissions are outside
  this capture. The [last-writer test](lean/AbiLean/PhaseLast.lean)
  handles an ordered list of reads, which the final bytes alone cannot
  supply. The [30 and 23 diagnoses](lean/PhaseMinimum.lean) still apply
  on the narrower startup domain. The source registry is unchanged.
* [Ordered traces](STARTUP_EVENTS.md) revisit all 100 configurations
  in fresh processes, including 40 pre-entry refusals. The recorded
  events include 308 successful protection calls on selected objects.
  The 488 relocation words are inferred. The protocols admit one, two
  or four hidden store lists per configuration. For an arbitrary set of
  deployments, [ten representatives](lean/AbiLean/SealFamilies.lean)
  suffice for every property of the ordered marks. This bound does not
  apply to the result pair. The seven first-difference labels describe
  a different contract from the 30 pair and 23 exit diagnoses.
* [Discovery and mapping](DISCOVERY.md) cover 37 configurations in
  each of four builds, including a preload supplying neither requested
  name when the required owner lacks the left one. Across 148 traces
  there were 528 DSO images, 1,056 file mappings and 72 early refusals.
  The 26 views refine the earlier ten. The [seven labels](lean/DiscoverMismatch.lean)
  now check preload presence and directory before the binding marks.
  A separate two-file experiment obtained different pairs with
  `exit(123)` and the same accepted log. [DiscoverIdentity](lean/DiscoverIdentity.lean)
  characterizes additional evidence sufficient for that choice.
* For the [disjoint provider](DISCOVERY.md#how-much-information-remains-missing)
  the same accepted evidence admits 2⁵⁶ pairs with only the parent status
  checked or 2³² with the full exit argument checked. The sharp measurement
  costs are 56 and 32 bits for recovering the entire pair on the edited
  files. [DiscoverWindows](lean/AbiLean/DiscoverWindows.lean) gives a
  separate minimality result for direct comparisons of file bytes at
  fixed placements and common writes. The 36 additional overflow checks
  test both kinds of arithmetic, independently of the 148 deployments.
* [Immutable open files](lean/AbiLean/DiscoverHandles.lean) model
  atomic publication and descriptor reuse. An existing mapping keeps
  its original backing bytes. [The pinned example](lean/DiscoverRename.lean)
  proves that substituting a later path snapshot can give a different
  pair on an accepted receipt. Obtaining the original bytes from the
  process and validating their lifetime remains an external obligation.
* [Retained object evidence](ORIGIN.md) checks **24 of 24** modeled
  views per build. Two of the 26 earlier views have no winning object.
  The 176 new captures comprise 112 returns and 64 refusals, with 616
  opened DSOs and 1,232 file mappings. The [set comparison](lean/OriginMatrix.lean)
  checks complete ordered marks. These overlapping experiments add no
  new edit classes to the source registry. For a pinned accepted trace,
  independently fixing the winning key's bytes reduces the possible
  return pairs from 2³² to one. A seal mask and a name alone cannot do so.
* [Replacement losses](lean/AbiLean/OriginLoss.lean) have a necessary
  and sufficient unique local witness for two accepted receipts with a
  successful baseline. The word contract distinguishes three refusals and
  eight first unequal byte positions. The exit contract distinguishes the
  three refusals and a changed combined status. All 11 and all 4 labels
  occurred in each build. Comparing against the same baseline, 40 of
  44 cases changed the pair or refused, while 30 failed the exit contract.
* [Private mappings](LIFETIME.md) exercise all **five** local effects.
  In 1,472 same-address comparisons, 264 changed and 272 returned to
  the starting value after a change. The other 936 were stable. These
  are overlapping intervals within four histories. They add no source
  edit classes. [LifetimeGap](lean/AbiLean/LifetimeGap.lean) proves
  an exact 32-bit ambiguity even given both endpoint snapshots.
  [LifetimeStream](lean/AbiLean/LifetimeStream.lean) rules out complete
  finite action-prefix evidence for next-probe failure on unrestricted
  legal schedules. A separately established deadline recovers a bound.
* [Repeated opens](TIMED.md) have two denominators. The 24 distinct
  logs across four builds exhibit all six first-answer labels. They
  also contain all seven successful prefixes needed for the archived
  family. A theorem reduces unbounded finite schedules to these tests
  under this contract. [TimedClient](lean/AbiLean/TimedClient.lean)
  extends this to successful infinite paths including branching clients
  and unbounded client silence. Loader commands remain atomic.
  Independently, 16 Linux runs show why dropping
  the write probe from the general suite can miss a difference.
* A finite list of parameterized causes can describe infinitely many
  failures. It provides neither a universal finite test suite nor a
  decision procedure for every behavior. See `finite_requests_do_not_bound_tests`
  and `SourceProjection.no_uniform_suite`. [The projection criterion](SYSV_PROJECTION.md)
  explains how to disprove a proposed summary with a collision.

## Exact domain for local explanations

[CoverageMaximum.maximal_iff](lean/AbiLean/CoverageMaximum.lean)
characterizes the largest domain for a fixed translation and observation
policy. It requires extraction, both inclusions of observations and
relative closure of the target traces. [CoverageBranching](lean/AbiLean/CoverageBranching.lean)
derives closure from finitely many successors per visible event with
every infinite path admitted. [CoverageFrontier](lean/AbiLean/CoverageFrontier.lean)
exhibits a missing infinite behavior with no finite separating prefix.
[The general contract](COVERAGE_BOUNDARY.md) distinguishes this boundary
from the information needed for one verdict and from finite testability.

The current registry has 2,345 rows without a generator in 64 classes.
The [schedule audit](../research/standard-space/sysv-special-members.md#reconciliation-after-the-first-instantiation-measurement)
documents the move to admissible language contexts, including the valid
combinations replaced by the covering search. No known language conflict
remains in the schedule. Passing every remaining row would cover the
22,437 scheduled variants. The search selects factors at strength one
or two and supplies no upper bound for arbitrary programs.

## What would establish full coverage

Choose a domain independently of the checker. For example, include an old
consumer's permitted deployments and replacements, even those for which
extraction returns no result. Specify how to compare the outcomes for that
consumer. Cover every input by a family with an explicit membership rule.
Families can overlap. Account for changes that interact across families.

[CoverageCheck](lean/CoverageCheck.lean) proves the following facts.

* `global_iff` gives a necessary and sufficient condition for a single
  exact predicate of the available evidence. Whenever two cases give
  the same evidence they must have the same verdict. This must hold
  **across** families too. `diagonal_is_insufficient` gives a counterexample
  to checking each family in isolation with its own predicate.
* `checked_iff` transfers correctness for the **same** extractor and
  finite list of reasons to the whole domain if the families cover it.
  Every input must yield evidence, with a reason present exactly when
  the contract fails. `blind_spot` rules out this claim for a single
  unsupported in-scope input. Existence of a logical predicate alone
  does not give an algorithm.
* `Sample.interval` and `Sample.endpoints` give tight bounds for recall
  on an independently selected finite corpus with at least one known
  regression. Let H be known regressions flagged and M known regressions
  missed. Among the cases with unknown ground truth, let A be flagged
  and B unflagged. Recall lies between `H/(H+M+B)` and
  `(H+A)/(H+M+A)`. Both endpoints are possible if the unknown labels
  can vary independently. An unsupported input without a positive
  finding counts as unflagged. This measures missed breaks. False
  positives and unsupported cases need their own counts.

These theorems leave the external domain and its cover as obligations.
The [P0 draft](../docs/contribute/plans/abiforge-abi-inventory.md) starts
with 40 ABI families and 12 interactions. No family has a certificate
for its full P0 scope. The source API needs a separate inventory per
language edition and compilation context. A registry row is a scheduled
example. A passing receipt alone cannot be used as M without independent
ground truth.

## Registry coverage

The following unweighted counts use the tracked plan and saved receipts.
A basis class has a representative edit. A variant adds a type, position,
scope, spelling or standard. A computed outcome is a row of the Lean
export. A recorded pass is a measured variant outside the receipt's open
set. These units measure different things. Neither a basis row nor a pass
certifies a whole source class.

<!-- proof-coverage:begin -->

| Language | Basis classes | Basis edits | Scheduled variants | Generated | Lean outcomes | Recorded passes | Open comparisons | Schedule conflicts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| C | 98 | 113 | 3,863 | 3,572 | 3,572 (92.5%) | 3,572 | 0 | 0 |
| C++ | 313 | 367 | 18,574 | 16,520 | 16,520 (88.9%) | 16,520 | 0 | 0 |
| Union | 405 | 480 | 22,437 | 20,092 | 20,092 (89.5%) | 20,092 | 0 | 0 |

* **Single edits.** The registry has 405 classes.
  960 recorded edit/backend comparisons accompany the basis.
* **All scheduled variants of a class.** 341 of 405 classes
  have a model outcome for every scheduled variant.
  In 341 classes every variant also has a recorded pass.
* **Generator backlog.** Of 2,345 variants without a generator,
  0 conflict with the baseline or declaration context and
  2,345 have no recorded schedule conflict.
  0 generated variants lack a Lean outcome and
  0 lack a recorded comparison.
* **Interacting pairs.** Of 36,075 registered class pairs,
  13,601 have composable edits,
  13,601 have model outcomes and
  4,663 meet the paired checker criterion.
* **SysV boundary.** 208 fixtures map to 30 primary slots
  across 7 operations. The split is 150 artifact-diagnostic, 15 binary, 42 conditional, 1 header.
* **Original two-build audit.** Of 186 fixtures,
  36 use ELF alone,
  112 use other artifact profiles and
  38 require external context.

<!-- proof-coverage:end -->

Generated means that a renderer exists for the scheduled variant.
For a class pair, generation requires two edits that meet and compose.
The checker criterion requires a passing cell on both header backends
and no failing measured cell for that pair. Unmeasured pairs and
disagreements both require work. Counts here mix source and binary
outcomes. The separate [SysV ledger](../research/standard-space/sysv-obligations.csv)
tracks ABI rule families and the scope of their proofs.

C and C++ share some basis classes. Union counts each class once. The
percentage divides computed outcomes by the scheduled variants in that
row. The schedule conflict column applies [space.infeasible](../abiforge/model/space.py)
to the baseline GCC profile for the variant's construct, edit, language
and standard. Some rows scheduled for C require C++ features. Keep them
in the published denominator until the two registries agree and the
factor coverage of the revised plan has been checked. For example, a C row requiring template syntax is a scheduling conflict.
A C23 comparison of a fixed-base enumeration and its
underlying type in a callback signature reached the compiler and exposed
a disagreement. Triage the type-compatibility rule independently of the
schedule.

The [basis](fixtures/api_basis.csv), [variant outcomes](fixtures/api_variants.csv),
[pair criterion](../abiforge/pairs.py) and [SysV evidence](../research/standard-space/sysv-boundary-evidence.csv)
are the inputs to this accounting. The two-build audit is a subset
of the boundary inventory. The counts are unweighted even for pairs that
the survey never observed together. Regenerate with
`python -m formal.experiments.proof_coverage --write` from the repository
root and verify with `--check`. To inspect open rows use
`python -m abiforge.run.api_variants report`. The
[expansion plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
lists the next proof obligations.

## Independent checker campaigns

Each row counts against a fixed total. The first group follows from the code,
and [a test](../tests/test_verification_coverage.py) keeps it current. The
second records runs with GCC 13.3, Clang 18.1 and CastXML 0.8 on Linux x86-64,
December 2026. "Before" is `main` at `9e13632417`.

## Declared scope

| Item | Before | Now |
|---|---:|---:|
| Finding kinds in total | 479 | 512 |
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

## Limits of the independent campaigns

- Subtract the independent rules from the total in [declared scope](#declared-scope)
  to count the uncovered kinds. They include `type_removed` and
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
