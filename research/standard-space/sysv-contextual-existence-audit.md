# Does at least one previously working scenario break?

The compatibility question here is existential. A compatible replacement must
preserve every previously working scenario in the supported contract. A single
admissible scenario that works with the release and breaks with the replacement
refutes that guarantee. Impact on a specific deployment requires knowing
whether it uses that scenario. The qualifier “supported” matters when a caller
relies on behavior the public contract leaves unspecified.

This audit uses the 42 conditional rows from the [boundary table](sysv-boundary-evidence.csv).
A proof below fixes a **chosen** caller and loader context. It does not infer
that context for an existing deployment. The provider behavior or binding is
derived from the named artifacts and C++/ELF rules. These are reviewed static
derivations for the exact fixtures, separate from the automated checker. An
open static derivation means the native witness is established and this audit
has not proved it from the artifacts. The audit does not assert impossibility.

## Results

`python -m abiforge.run.sysv_contextual_checks --auto` now reports an
`existential_verdict` alongside the scoped verdicts. It reports `BREAKING`
when a supported route is witnessed and `UNKNOWN` when no such route has
been established. A deployment contract does not supply witnesses to this
verdict.

- `--public-header ROLE OLD_HEADER NEW_HEADER` lets the checker derive a
  direct public C++ cross-cast from paired headers, compile databases and
  exported RTTI, without a wrapper or a supplied client. This proof accepts
  the supported direct-leaf, default-initialized factory shape.
  The same input also proves the supported single-slot guard retry route
  when the public initializer can throw and both guarded return paths close.
  For public exceptions with closed throw and RAII paths, it can prove a
  type-selective catch changes or a cleanup callback runs before unwinding.
- `--probe-load ROLE` executes a fresh `dlopen` with eager resolution in
  each staged build. It can establish a failed loader admission for a newly
  needed DSO or a matching versioned resolution failure when the release
  loads under the same setup. Enable it for trusted build artifacts only.
- `--static-load ROLE` models eager ELF admission before constructors in
  an explicitly closed scope. Pass the complete released dependency graph,
  including glibc and the linker, as `--component` or `--load-runtime` pairs.
  The checker verifies the release's mandatory dependencies, version needs
  and strong relocated imports. It can prove the missing `DT_NEEDED` case
  and both direct and transitive unresolved versioned calls. It declines
  when release closure is incomplete or a replacement definition could
  satisfy the reference. The result applies to the declared scope.
- `--probe-public CHECK ROLE` uses `--public-header ROLE OLD_HEADER NEW_HEADER`
  to compile a fresh caller and runs it against both staged builds. The 31
  adapters cover nested VTT dispatch, weak versioned guard resolution,
  exception retention and destruction thread, placement cleanup and virtual
  deletion, TLS callback and initializer lifecycle, and cross-DSO TLS
  membership and ordering. They also cover guard publication, both waiter
  counts on initializer failure, cross-slot reentry, exception and TLS
  retention across last close, namespace close and reload, and GNU-unique
  lookup retention. Two more probes exercise the first lazy PLT call after
  loading the global competitor, with and without an ELF symbol version.
  The paired consumer and fallback artifacts must be identical for those
  probes. Paired-header routes also cover common-namespace template statics,
  weak and mixed guard binding, competitor load order, TLS scope promotion,
  TLS binding through a separate namespace, and retry of a versioned lazy
  initializer with a waiting caller. The namespace close route takes the paired anchor DSO
  as an additional component. Each adapter defines a supported interface and
  the admitted observations. Other interfaces or observations remain unknown.
  These probes execute provider code and are opt-in for trusted artifacts.
- The native replay checks release observations against the supported
  fixture baseline before certifying a breaking route. Its per-class
  `BREAKING` answers cover the fixture pairs and their exercised contexts.
  The replay now requires a checker-established breaking route for all 38
  original classes. A route can use static evidence, or execute fresh
  opt-in code against both builds and their paired components. The paired
  ELF files for the fallback fixture must include the dependent that names
  the required version, as well as the provider.

### Original audit baseline

- All 42 rows have a reproduced native counterexample. The 38 contextual
  fixtures replayed 77 controls with fixed provider hashes, and the four
  additional cases replayed with fresh probes from the repository. The enum
  case was also repeated in both C and C++.
- The table gives a static derivation for 21 of the exact pairs and records the
  unproved step for the other 21.
- On the original 38 pairs `--auto` gives an unspecified verdict of `unknown`.
  The ordinary checker reports `BREAKING` on three of the four added pairs
  using only the artifact evidence. It detects the changed enum value (DWARF),
  removed RTTI export (ELF), and public libstdc++ dual-ABI change (ELF).
  For the added dependency it reports `needed_added` and `UNCONFIRMED`.
  The stock RTTI and libstdc++ findings establish a public ABI break. The
  corresponding identity and capacity routes are derived separately below.

Results in the trace column are the concrete observations of the selected
native probe. A result vector includes its control markers as defined by the
fixture. The proofs only need one differing contractual observation.

| Class | One previously working scenario | Observed release → replacement | Static derivation on the paired builds, or open step |
| --- | --- | --- | --- |
| `cxx-local-nested-vtt-routes` | construct-M-as-base-of-D | `"20,30,40"` → `"10,30,40"` | **L0 + fixture source + Itanium VTT rules.** Call public `exercise(1, observe)`, where the observer virtually calls `phase()`. The paired local VTTs place the edited entry in the sub-VTT for M inside D. During L construction the callback takes the address point from that entry, which changes from L-in-M construction dispatch to the V table. The existing Lean route model yields 20 to 10 at that contact. |
| `template-static-namespace-sharing` | weak-unique-same | `[0, 1, 17, 17, 59, 59]` → `[0, 0, 17, 17, 41, 59]` | **Native checker route.** Static obligation: Prove that the symbol reaches both instantiated statics in the chosen common loader namespace and that the public path exposes the same-cell versus separate-cell result. |
| `hidden-static-guard-exception-retry` | seal-throws | `[-1, 73, 73, 2]` → `[-1, -1, -1, 1]` | **L4.** In a fresh process call the public `cached` twice with an initializer that throws once and then returns 73. The old initializer throws through the guard, so C++ retries it. The new initializer completes with -1 and caches it. |
| `hidden-static-guard-concurrent-publication` | bypass-overlap | `[73, 73, 73, 1, 0, 0]` → `[73, -1, 73, 1, -1, 1]` | **Native checker route.** Static obligation: Prove that the chosen schedule enters the altered guard before the initializing thread publishes the result. |
| `hidden-static-guard-abort-with-waiter` | seal-throws | `[-1, 73, 73, 2, 1, 0, 1]` → `[-1, -1, -1, 1, 0, 0, 0]` | **Native checker route.** Static obligation: Prove a feasible schedule with the waiter in the guard when the first initializer throws. |
| `hidden-static-guard-repeated-abort-with-waiters` | seal-2-failures | `[-1, -1, 1, 73, 1, 73, 3, 2, 2]` → `[-1, -1, 0, -1, 0, -1, 1, 0, 2]` | **Native checker route.** Static obligation: Prove a feasible two-waiter schedule through two initializer failures and the later successful retry. |
| `hidden-static-guard-cross-slot-reentry` | global-peer-0 | `[0, 1, 100, 71, 100, 71, 1, 1, 1, 1]` → `[0, 1, 100, -1, 100, 71, 1, 0, 1, 0]` | **Native checker route.** Static obligation: Prove the callback reaches the peer slot while the shared barrier is active. |
| `weak-static-guard-load-scope` | local/load-left/left-first | `[0, 0, 1, 17, 17, 17, 1, 0, 0, 0]` → `[0, 0, 0, 17, 17, 29, 1, 1, 0, 1]` | **Native checker route.** Static obligation: Prove the first provider is locally visible and trace both guard relocations to the cells used by the public operations. |
| `mixed-static-guard-load-scope` | local/load-left/left-first | `[0, 0, 1, 17, 17, 17, 1, 0, 0, 0, 1, 0, 0]` → `[0, 0, 0, 17, 17, 29, 1, 1, 0, 1, 0, 0, 1]` | **Native checker route.** Static obligation: Resolve the mixed unique and weak relocations in the chosen local scope and prove the two observable cells. |
| `static-guard-third-provider-preemption` | global/load-left/left-first/guards/third | `[1, 0, 0, 17, 17, 29, 1, 1, 0, 1, 0, 0, 1]` → `[1, 0, 0, 17, 17, 0, 1, 0, 0, 1, 1, 2, 2]` | **Native checker route.** Static obligation: Resolve the guard and corresponding storage separately with the third provider in the global search scope before relocation. |
| `static-guard-late-third-provider-preemption` | global/load-left/left-first/guards/third/between | `[1, 0, 0, 17, 17, 29, 1, 1, 0, 1, 0, 0, 1, 2]` → `[1, 0, 0, 17, 17, 41, 1, 0, 0, 2, 0, 0, 2, 2]` | **Native checker route.** Static obligation: Prove which relocations are already fixed and which can see the provider inserted between the two loads. |
| `static-guard-late-plt-initializer-preemption` | lazy-cold/global | `[1, 0, 0, 0, 1, 0, 0, 2, -1, 17, 17]` → `[1, 0, 0, 0, 2, 0, 0, 2, -1, 41, 41]` | **Native checker route.** Static obligation: Prove that the first lazy binding takes place on the observed initializer path after the global competitor enters the scope. |
| `static-guard-versioned-late-plt-preemption` | matching-global-lazy-cold | `[1, 0, 0, 0, 1, 0, 0, 2, -1, 17, 17]` → `[1, 0, 0, 0, 2, 0, 0, 2, -1, 41, 41]` | **Native checker route.** Static obligation: Prove the versioned first-binding winner in the selected search order. |
| `static-guard-concurrent-versioned-plt-retry` | dual-global-lazy-cold-throws | `[1, 0, 0, 1, 1, 0, 0, 2, -1, 17, 2, 1, 1, 17, 17, 1]` → `[1, 0, 0, 2, 2, 0, 0, 2, -1, 41, 2, 1, 1, 41, 41, 2]` | **Native checker route.** Static obligation: Prove the synchronized failure leaves a waiter and an unresolved slot for the retry that observes the new winner. |
| `static-guard-needed-version-symbol-resolution` | hole-lazy-none | `[0, [1, 0, 17, 1, 0]]` → `[127, [1, 3, -1, -1, 0]]` | **L0 + L4.** Choose a fresh namespace with the consumer and its needed provider, leaving the rescue DSO unloaded. The consumer source reaches its strong PLT call to `guard_seed@SEED_1`. The release defines it; the replacement keeps the version node but exports the function only at `SEED_2`. The same relocation therefore fails. |
| `static-guard-unversioned-needed-fallback` | consumer-with-SEED_1-need | `[0, [1, 0, 17, 1, 0]]` → `[5, [0, 1, -1, -1, -1]]` | **L0 + paired load closure.** Both the static and native checker establish admission failure when a dependent DSO in the compared components carries the strong `SEED_1` need. With only the provider pair, the checker has the condition and leaves the verdict unknown. |
| `static-guard-transitive-version-needs-only-provider` | no-global-definition | `[0, "loaded 0\ncalled 17 1\n"]` → `[127, "loaded 0\n"]` | **L0 + L4.** Choose a fresh scope without a rescue definition. The consumer reaches the retained fallback, whose source always calls its strong PLT reference to `aux_seed@AUX_1`. The needed auxiliary provider still advertises the node after replacement, but its implementation moved to `AUX_2`, so the call cannot resolve. |
| `static-guard-weak-import-with-version-need` | removed/weak-need-weak-import/none | `[0, [1, 0, 17, 1]]` → `[0, [1, 0, 91, -1]]` | **L0 + L4.** Load a fresh consumer with its needed provider and no rescue. The relocation is a weak reference to `guard_seed@SEED_1`, and the version need is weak. The old provider supplies the function. The replacement does not, so the source takes its explicit null-reference fallback and returns 91 instead of 17. |
| `static-guard-namespace-sharing` | local-same-left-first | `[0, 1, 17, 17, 17, 1, 0]` → `[0, 1, 17, 29, 29, 1, 1]` | **Native checker route.** Static obligation: Prove how localization splits guard state while the published accessors still return the same storage, which the second initialization overwrites. |
| `template-static-gnu-unique-lookup-retention` | weak-lookup | `[17, 1, 43]` → `[17, 0, 17]` | **Native checker route.** Static obligation: Prove the unique lookup pins the release before its last close and the host holds no other reference to either provider. |
| `hidden-dynamic-cast` | target-Right | `[22]` → `[0]` | **L2 + L4 + ELF RTTI.** The public header declares polymorphic `Root` and `Right`. Their RTTI is exported by both DSOs. Direct `entry()` returns a public `Root` subobject of `Channel3` in the release and of `Channel1` in the replacement. Only `Channel3` has a public `Right` base. An ordinary cross-cast succeeds only in the release. |
| `hidden-exception-selection` | only-Failure-accepted | `[17]` → `[0]` | **L2 + L4 + ELF RTTI.** Call the public `entry` with a no-op hook. The public, unrelated types `Failure` and `Alternative` both have RTTI. The literal branch passes true to the throwing helper in the release and false in the replacement. A `Failure` catch followed by a fallback catch distinguishes them. |
| `hidden-unwind-cleanup` | unwinding-required | `[17, 1, 71, 1]` → `[17, 1, 71, 0]` | **L2 + L4.** Pass a no-throw hook that records `std::uncaught_exceptions()` in an initially non-unwinding thread. The release destroys its guard during propagation of `Failure`. The replacement destroys it on normal block exit before throwing the same type, so the recorded count changes from 1 to 0. |
| `hidden-exception-retention` | selector-0 | `[0]` → `[1]` | **L2 + L4 + libstdc++ exception lifetime.** Call public `entry(0, destroy)`, catch the exception, save one last caller-owned exception pointer and then release it. The release only rethrows and has no retained reference. The replacement also stores the pointer in slot 0 until public `drain(0)`. The destructor callback after caller release is immediate only in the old route. |
| `hidden-exception-destruction-thread` | worker-and-main-drain-separately | `[1, 1]` → `[2, 3]` | **L2 + L4 + libstdc++ exception lifetime.** Catch the public Failure and move the last caller-owned pointer to a worker. Let the worker release it, join the worker, then call public `drain(false)` on the main thread. Only the replacement holds another reference until that drain. The final destructor callback thus runs on the worker in the release and on the main thread in the replacement. |
| `hidden-exception-provider-unload` | ordinary-open | `"1 1\n"` → `"0 0\n"` | **Native checker route.** Static obligation: Prove that the live exception reaches the last close with no separate host or loader pin. |
| `hidden-placement-cleanup` | placement-object | `[321, 0]` → `[21, 0]` | **L2 + L4.** Call `make_placement`, invoke virtual destruction through the unqualified destructor expression on its returned pointer, then read public `trace` before `drain`. The release runs cleanup event 3 for the placement object. Mode 1 in the replacement skips it while events 2 and 1 remain. |
| `hidden-virtual-deallocation` | owned-object | `[3214, 24]` → `[3215, 24]` | **L2 + L4.** Use public `make_owned` and virtual `delete`, then read public `trace` before `drain`. The same sized deallocation route records event 4 and frees immediately in the release. Mode 2 records 5 and retains the pointer until `drain`. |
| `hidden-tls-thread-exit-callback` | callback-registered | `[17, 1, 1]` → `[17, 0, 1]` | **L2 + L4.** On a fresh worker call public `tls_step` with a non-null counting callback and join. Both implementations touch the same nontrivial thread-local state. Its release destructor calls the callback once, while the replacement disables that call using its fixed delivery flag. |
| `tls-initializer-weak-first-access` | weak-read-first | `[83]` → `[0]` | **L0 + L4 + GCC external TLS protocol.** Use the public declaration from a fresh thread compiled with an external weak TLS initialization hook. The release exports and runs the hook before the read. The replacement retains the zero-initialized storage and local initializer but drops the hook export. With no alternate definition and before `own_tls`, the read yields zero instead of 83. |
| `elf-tls-weak-version-need-lifecycle` | TLS_INIT_1-only | `[83, 1]` → `[83, 0]` | **L0 + L4.** In a fresh worker invoke the retained `TLS_INIT_1` hook without using `TLS_INIT_2`. The release hook touches the nontrivial registration object. The replacement hook only initializes the integer. Join the worker and read the exported destruction count. |
| `elf-tls-dlopen-scope-and-promotion` | early | `[1, 1, 1, 17, 17, 59, 59]` → `[1, 1, 0, 17, 29, 41, 59]` | **Native checker route.** Static obligation: Resolve both TLS addresses after early promotion and prove the observed read is through the affected bindings. |
| `elf-tls-dlmopen-namespace-isolation` | new-shared | `[0, 1, 1, 17, 17, 59, 59, 1, 17, 17, 59, 59]` → `[0, 1, 0, 17, 29, 41, 59, 0, 17, 29, 41, 59]` | **Native checker route.** Static obligation: Prove the glibc lookup winners for both DSOs in the selected shared link namespace. |
| `hidden-tls-pending-dlclose` | last-reference-dropped-while-alive | `"1 0 0 1 0 0\n"` → `"0 0 0 0 0 0\n"` | **Native checker route.** Static obligation: Prove the worker holds a pending registration while the final loader reference drops and that residency differs at the observation point. |
| `hidden-tls-dlmopen-close-and-reload` | ordinary-open | `[0, 0, 1, 0, 0, 1, 0, 1, 1, 0]` → `[0, 0, 0, 2, 2, 0, 2, 0, 0, 2]` | **Native checker route.** Static obligation: Prove which libc and TLS teardown list retain the provider across last close, join, and reload in the new namespace. |
| `hidden-tls-two-worker-close-and-reload` | first-first-with-null-second-callback | `"0 1 1 1 1 1 1 1 1 0 0\n"` → `"0 1 1 1 1 0 1 0 1 0 0\n"` | **Native checker route.** Static obligation: Prove the ordered worker exits, the omitted second callback, and the provider residency at the intermediate reload. |
| `hidden-cross-dso-tls-destructor-membership` | callback-on-both-dsos | `"0 2 21 0\n0 2 21 0\n"` → `"0 1 2 0\n0 1 2 0\n"` | **L2 + L4 + L5.** On a fresh worker call the public left registrar with the public right registrar and a common callback. The release initializes both nontrivial TLS objects. The replacement disables the left registration. After joining, the release reports callbacks 2 and 1, while the replacement reports only 2. |
| `hidden-cross-dso-tls-destructor-order` | no-prior-initialization | `"0 2 21 0\n0 2 21 0\n"` → `"0 2 12 0\n0 2 12 0\n"` | **L2 + L4 + L5.** Use those same public registrars on a fresh worker. Both objects are initialized once. The left source moves its registration from before to after the right call. Destruction reverses initialization on that thread, so the callback order is 2,1 in the release and 1,2 in the replacement. |
| `dependency-dso-unavailable` | omit the newly needed DSO | exit 0 → loader exit 127 | **L0 + chosen loader closure.** Choose a loader namespace containing the old required dependencies and omit the newly required `libboundary_dep.so` from its search scope. The replacement adds a mandatory `DT_NEEDED` edge to that soname and must fail admission in that scope. |
| `compiled-enum-value` | send the old enumerator 1 | accepted → rejected (C and C++) | **L1 or L2 + L4.** Compile the call with the old public enumerator value 1. Both provider bodies compare the argument to their own `valid`; the replacement compiles that comparison against 2. The old input is accepted only by the old body. |
| `cross-dso-rtti-identity` | observe the coalesced host RTTI address | same → distinct RTTI address | **L0 + L4 + chosen lookup scope.** Choose a host that exports the old public `_ZTI3Key` and loads the provider in that lookup scope. The release returns the address through a preemptible relocation. The replacement returns its own local RTTI object for the same type. Compare the public function result with the host RTTI address. |
| `glibcxx-string-capacity` | supply the old 8-byte storage | constructed → rejected as too small | **L0 instructions + source contract.** Call public `construct` with a valid aligned 8-byte buffer. The two compiled bodies compare capacity against 7 and 31 respectively before constructing. With normal allocation available the old call succeeds, while the replacement rejects it. The checker also reports the independent public dual-ABI change. |

## Reproduction

The first 38 labels and trace values come from the native replay in
[`tests/sysv_contextual_replay.py`](../../tests/sysv_contextual_replay.py).
The four additional cases are
[`tests/test_sysv_boundary_witnesses.py`](../../tests/test_sysv_boundary_witnesses.py).
Build both sides and the fresh probes with the toolchains of the respective
fixtures. Retain the same context within each old/new comparison.

```sh
python -m tests.sysv_contextual_replay \
  --root "$RUNNER_TEMP/cxx-guard-evidence" \
  --root "$RUNNER_TEMP/elf-evidence" \
  --root "$RUNNER_TEMP/vtt-dispatch" \
  --output "$RUNNER_TEMP/sysv-contextual-controls.json"
python -m pytest tests/test_sysv_boundary_witnesses.py \
  -k 'dependency_admission or compiled_enum_value or rtti_identity or glibcxx_string'
```
