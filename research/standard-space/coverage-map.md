# Coverage map for replacement of a Linux x86-64 shared library

The map enumerates all 40 local obligations and 12 nominated interactions in the [P0 specification inventory](../../docs/contribute/plans/abiforge-abi-inventory.md). Each row describes the consumer operation and the distinction an experiment must preserve. Rows are test requirements. Their presence does not certify a pass. The inventory fixes the reference ABI and lists the normative sources and draft profile.

| ID | Frozen-client observation | Required distinction or control |
|---|---|---|
| L1 | Exchange signed, unsigned and enum boundary values in both directions. | Pin size, encoding and sign extension. |
| L2 | Read adjacent tagged fields before and after insert/remove/reorder. | Hold total size fixed in a swap control. |
| L3 | Read packed and straddling bit-fields from each side. | Cross and stay within allocation-unit boundaries. |
| L4 | Read active union members and aligned or overlapping subobjects. | Keep one unaffected member and measure offsets. |
| A1 | Read an inner and an outer sentinel after nested growth. | Vary nesting depth or bound it explicitly. |
| A2 | Read array elements zero and one after element growth. | Separate element offset from stride. |
| A3 | Read the same member in different array elements. | Hold stride fixed while moving the member and vice versa. |
| A4 | Embed a changed tail-padded record before a sentinel. | Test changes absorbed by padding and rounding thresholds. |
| C1 | Receive distinct integer and FP payloads by value. | Vary aggregate register classes at the same size. |
| C2 | Read returned payload and inspect hidden result storage. | Exercise direct, mixed-register and indirect returns. |
| C3 | Observe aggregate and following scalar after register exhaustion. | Cross each register-bank boundary and check stack alignment. |
| C4 | Consume promoted arguments and following sentinels via va_arg. | Vary overflow-area and register-save paths. |
| H1 | Compare old-client base conversion to provider subobject address. | Change primary and secondary positions independently. |
| H2 | Read derived payload around reused base tail padding. | Include empty and nonempty bases and equal-size controls. |
| H3 | Locate a shared virtual base via both sides of a diamond. | Check addresses during and after construction. |
| H4 | Call with a converted base pointer and inspect receiver identity. | Exercise upcast and reverse adjustment on valid objects. |
| V1 | Call named virtuals from frozen base and derived clients. | Vary insertion, swap and append, including direction. |
| V2 | Call secondary-base overrides that read derived state. | Check both selected slot and adjusted receiver. |
| V3 | Compare nonnull and null covariant returns to provider truth. | Separate provider thunk from client-side cast. |
| V4 | Observe dispatch during construction and after completion. | Isolate a construction-table change with steady-state control. |
| M1 | Load a frozen consumer importing the old mangled name. | Check actual imported spelling and binding failure. |
| M2 | Invoke template or inline namespace exports. | Contrast client-local and provider-owned instantiation. |
| M3 | Apply a data-member pointer to provider-owned storage. | Exercise null, cross-DSO transfer and base conversion. |
| M4 | Invoke a member-function pointer on a tagged receiver. | Cross virtual/nonvirtual, null inspection and secondary-base adjustment. |
| R1 | Invoke construction and destruction through each exposed variant. | Distinguish complete/base and deleting destructor entries. |
| R2 | Exchange values across a triviality transition. | Check invisible references and copy/destruction counts. |
| R3 | Allocate and delete numbered elements across the boundary. | Observe count, reverse destruction order and deallocation address. |
| R4 | Initialize shared local statics from multiple DSOs. | Count construction and teardown including retry after exception. |
| E1 | Observe type identity across DSOs under different bindings. | Check identity, cast and handler outcomes separately. |
| E2 | Cross-cast via public and inaccessible paths. | Include null, valid and ambiguous cases. |
| E3 | Throw in provider and match handlers in frozen client. | Track exact/base/catch-all selection. |
| E4 | Unwind across both modules and count cleanup sequence. | Distinguish handler change from skipped/duplicate cleanup. |
| S1 | Import old function and data symbols with frozen relocations. | Cover visibility, binding and kind changes. |
| S2 | Load a client requesting a concrete symbol version. | Check retained, replaced and absent version definitions. |
| S3 | Resolve a direct and transitive needed library. | Record selected provider and failure stage. |
| S4 | Call through interposed, weak and coalesced definitions. | Check identity and selected implementation under load orders. |
| D1 | Read/write exported objects at old size and alignment. | Use valid bounded observations and direction-specific controls. |
| D2 | Observe per-thread identity and values through imported TLS. | Exercise applicable TLS relocations and late loading. |
| D3 | Run against a runtime below and above the required floor. | Verify exact version lookup failure and success. |
| D4 | Transfer a standard-library value across the interface. | Compare representation and mangled-name effects independently. |
| L2×C1 | Move fields while keeping aggregate size fixed. | Observe actual register classes and payload. |
| L3×C1 | Pack an otherwise register-passed aggregate. | Verify transition to memory and following argument. |
| C1×C3 | Pass a mixed aggregate at register exhaustion. | One-factor controls show when rollback occurs. |
| R2×C1 | Change call triviality for a fixed-layout argument. | Observe payload and independent following argument. |
| H1×V2 | Move secondary base and invoke override. | Distinguish wrong receiver from wrong target. |
| H3×V4 | Dispatch during construction through virtual base. | Verify complete-object call remains stable. |
| H3×E2 | Change one path of a diamond and cross-cast. | Verify target identity/null and unaffected path. |
| V3×C2 | Swap result bases and call through frozen virtual interface. | Compare null and nonnull adjusted pointer with provider address. |
| M1×S1 | Change mangled identity while retaining unrelated exports. | Record unresolved import and unchanged sibling. |
| E1×S4 | Vary typeinfo binding across providers. | Record loader identity and resulting cast/handler separately. |
| R3×A2 | Change element stride at cross-DSO array destruction. | Observe count, element addresses and release pointer. |
| D4×M1 | Change library representation with and without an ABI tag. | Separate load failure from a bound call with wrong payload. |

## Evidence from this audit

Run `bash research/standard-space/covariant/replay.sh` on Linux x86-64. GCC 14.2, C++17: baseline and optimization control produced 1/1/1; swapping result-class bases produced 1/1/0. Both the nonnull covariant call through Source and its null control survived. The old client's direct conversion of Item* to Right* disagreed with the provider's address. This supplies a positive H1/H4 witness and a compatible V3×C2 control. A mutation that independently breaks covariant result adjustment is still open. The [member-pointer probe](member-pointers/README.md) supplies scoped M3/M4 evidence. Neither replay measures checker verdicts.

Other evidence entry points: [argument placement and returns](README.md), [construction dispatch, casts and exceptions](followup/cpp/README.md), [loader and ownership experiments](../onedal-coverage/scenario-basis.md). For each cell track independent expectation, exact fixture, compiler, control, observed client result, checker verdict, evidence mode and attribution. Missing receipts remain unverified.

## From P0 to language coverage

Build a separate clause crosswalk per C/C++ revision and compatibility direction. For source clients include preprocessing and conditional declarations, parsing, lookup and ADL, overload selection and conversions, templates/deduction/constraints, initialization and aggregates, constant evaluation, exceptions and special members, ODR/linkage and modules. For each classify old/new compile, selected entity, resulting constant/type and link/runtime outcome as applicable. A compiling source client can silently bind to a different overload.

Parameterize the binary map per target (SysV AMD64, AArch64 PCS, Windows MS ABI and others) and object format/loader. Treat standard-library ABI, producer/consumer compiler and language-mode transitions as explicit profiles. Add dependency graphs, dual providers, plugins and platform/API extensions where in scope. Generate new interactions from shared ABI facts or decisions: when one rule can change another rule's outcome, record the dependency and design a distinguishing composed test. Pairwise sampling alone cannot certify higher-order interactions.

Publish a denominator only for a bounded grammar or a justified equivalence partition with stated exclusions. Require a breaking or preserving expectation as applicable, an identity control and a boundary control; run the frozen client and checker separately. Prove any reduction preserves the claimed observation before extending beyond the finite tested domain. The number of remaining language-wide scenarios is open.

## Bounds on the interaction inventory

Unit: a set of distinct P0 family IDs, for one target ABI and one replacement direction. The 40 families supply exactly 780 unordered pairs and 9,880 unordered triples before feasibility filtering. Repeated occurrences of one family, participant roles, client operations, rules within a family and configuration differences are outside this counting model. With at most two families there are 820 singleton-or-pair entries. At order three the corresponding ceiling is 10,700. With arbitrary order it is 2^40 − 1 nonempty subsets. None of these counts bounds concrete programs or witnessed ABI failures.

### Additional candidates for screening

The original 12 edges remain the baseline. These six previously unlisted pairs have concrete admission tests. A pair is nominated here until its joint effect is demonstrated.

| Candidate | Composition to try | What would justify a distinct interaction |
|---|---|---|
| L1×C4 | Change enum representation across a variadic call | Show promotion or transport changes the frozen reader's value; retain a promoted-int control and only use matching va_arg types within each version. |
| A2×D1 | Export an array whose element stride changes | Distinguish a wrong read at index one from a change in total exported object size; check index zero separately. |
| H4×M4 | Convert a secondary-base member-function pointer, then invoke it across the DSO | Show wrong receiver with stable method identity; compare a direct call and an unconverted member pointer. |
| H3×V2 | Move a virtual base used by an adjusting thunk | Check selected override and receiver address independently; compare complete object and secondary-base calls. |
| V2×R1 | Delete through a secondary base | Check complete-object address sent to deallocation and destructor count; compare ordinary virtual dispatch and primary-base deletion. |
| M2×S2 | Change a template export name and its ELF symbol version | Freeze imports of the old name/version. Exercise all four combinations and record whether the second factor adds a distinct failure or merely duplicates failed lookup. |

The expanded shortlist contains 18/780 pair labels; 762 pairs remain outside it. That is a screening backlog. Many pairs may be independent or inapplicable. As a three-way challenge, try L3×C1×C3: packing changes the aggregate classification, register pressure forces fallback, and the classification change may disappear under exhaustion. Run the full eight combinations and observe payload placement and subsequent arguments. Mark this as a hypothesis until measured.

| Candidate | Composition to try | Required observation |
|---|---|---|
| L3×C1×C3 | Vary packing, aggregate field class and argument register pressure. | Measure the aggregate payload and following argument at an assembly entry point in all eight combinations. |

### Turning the ceiling into an execution budget

For a bounded fragment with N admissible interface states and one fixed consumer context, at most N(N−1) ordered nonidentity replacements exist; include N more for identity controls. For a family subset S with finite local state counts n_i and frozen outside context, N is at most the product of the n_i. Sum per-fragment bounds for a conservative budget and deduplicate shared builds. Example: three independent binary predicates yield eight states, 56 directed nonidentity transitions and eight identity controls, before feasibility pruning. A three-factor eight-corner experiment and an exhaustive 64-transition sweep answer different questions.

For unrestricted C/C++, field counts and nesting depths have no common finite bound in the source model. For example an array of k records can first expose a stride error at different offsets as k and the accessed index vary. Whether these observations collapse to one scenario depends on the equivalence criterion. To certify a bounded denominator publish the grammar/depth bounds, ABI and dialect, consumer operations, observables and equivalence relation; enumerate admissible transitions and justify any reduction. No measured global numerical ceiling follows from this inventory.

## Replaying the map against L2

From the repository root with the development dependencies installed, run:

```sh
PYTHONPATH=. python research/standard-space/map-cells.py registry.json
PYTHONPATH=. python research/standard-space/packed_pressure.py pressure.json
python -m abiforge.run.linux_map_layout layout.json
PYTHONPATH=. python research/standard-space/member-pointers/checker.py members.json
PYTHONPATH=. python research/standard-space/followup/cpp/map_checker.py cpp.json
```

Each command accepts `--backend clang` or `--backend castxml`. The registry report includes every map label and lists related observed cells by seed, with the client signals, verdict, classification and attributed findings. Each of the 40 individual obligations has a related registry edit. The cxx_linux_map seed exercises both register banks around exhaustion, data and virtual member pointers, array destruction, and exception matching with cleanup on both sides. The 19 joint obligations have dedicated probe assignments. A related edit alone leaves the required client operation and control open.

The array generator enumerates all 144 directed transitions among twelve C17 declarations varying signedness, member offset and element stride (2, 3 or 4 bytes). A frozen executable reads elements zero through three through an ELF GOT import. The report checks each result against independently computed byte positions and checks each changed ABI property against a finding on the record or exported array. The member-pointer and C++ reports pair frozen client outputs with scanner findings for field and slot reordering, construction-table selection, cross-casts and exception handlers.

The L3×C1×C3 probe captures the two payloads and the following argument at an assembly entry point for all eight packing, field-type and integer-register-pressure combinations. With six prior integer arguments, both naturally aligned and packed aggregates go on the stack. With an empty register bank, packing moves the aggregate from registers to memory. The scanner compares 32 directed pairs holding the caller pressure context fixed. Runtime location measurements use matched declarations at each corner.

Run `PYTHONPATH=. python research/standard-space/array-delete/checker.py deletion.json` for R3×A2. The frozen client deletes three provider-allocated elements. After growth the destructor sees byte offsets 16, 8, 0 while a matched client sees 32, 16, 0. Both release the original allocation and call the destructor three times. The member-pointer probe now exercises H4×M4 with a converted nonvirtual member. Swapping bases changes its receiver address while a direct call still agrees with the provider. The exception probe separately records the order of two provider cleanups, one client cleanup and the selected handler.

For M2×S2, run `PYTHONPATH=. python research/standard-space/versioned-template/checker.py versions.json`. The old executable imports the concrete template specialization at VER_1. Renaming it preserves the version node but fails symbol binding. Removing VER_1 fails version lookup, including when the template was also renamed. A separately frozen sibling importing from BASE remains callable in all four cases.

The shared-guard probe makes a function-local static throw on its first initialization. Provider and plugin then share one successful initialization and teardown. With hidden inline linkage they acquire distinct objects, verified by address, constructor attempts and teardown count. The TLS probe creates two threads before loading the provider, verifies global-dynamic and initial-exec relocations with readelf, and exchanges independent thread values. Replacing TLS with one shared object changes both identity and the final observed values. Run the `checker.py` entry points in `shared-guard` and `tls` with a JSON output path.


The map reader requires a unique ID, operation and control for every row. The runner compares these IDs to its probe assignments and fails on an unmapped new row or a stale assignment. CI publishes the full JSON as `linux-x86-64-map-castxml` and `linux-x86-64-map-clang`. Use `--silent-inventory` to replay the historical silent-client list alongside the map. Each registry cell records its classification, including cases where the registered clients did not distinguish the change.

The covariant probe preserves the null and adjusted virtual return while a direct cast fails. The variadic probe uses a producer-supplied type discriminator so that every va_arg is valid. The runtime-floor probe uses a private versioned runtime and an unchanged two-library dependency chain. The results apply to the specified libstdc++, loader, compilers and language modes.
