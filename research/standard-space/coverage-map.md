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

Run `bash research/standard-space/covariant/replay.sh` on Linux x86-64. GCC 14.2, C++17: baseline and optimization control produced 1/1/1; swapping result-class bases produced 1/1/0. Both the nonnull covariant call through Source and its null control survived. The old client's direct conversion of Item* to Right* disagreed with the provider's address. This supplies a positive H1 witness (the client compares the converted address without calling through it) and a compatible V3×C2 control. The synthetic thunk bypass below separately exercises result adjustment. The [member-pointer probe](member-pointers/README.md) supplies scoped M3/M4 evidence. Neither replay measures checker verdicts.

Other evidence entry points: [argument placement and returns](README.md), [construction dispatch, casts and exceptions](followup/cpp/README.md), [loader and ownership experiments](../onedal-coverage/scenario-basis.md). For each cell track independent expectation, exact fixture, compiler, control, observed client result, checker verdict, evidence mode and attribution. Missing receipts remain unverified.

### Exhaustive directed transitions for the A2/A3 address projection

Run `python -m abiforge.run.linux_map_layout receipt.json --std c++17 --cc g++`
on Linux x86-64, or select the default C17/GCC profile. In each run both
sides use the same compiler and dialect. The exported array contains seven
records. A tag can be signed or unsigned, its byte offset is 0 or 1, and
the record stride is 2, 3 or 4 bytes. For these 12 states the receipt
requires all 144 ordered replacements exactly once, including 12 identities.
The campaign checks compiled sizes and offsets, the executable's GOT import,
four frozen-client values per transition, and the checker result.

For a fixed array base, index `i` selects the tag byte at `i * stride + offset`.
Equal offsets and strides preserve this address for every valid index.
Conversely, equality at index zero forces equal offsets and equality at
one then forces equal strides. These two factors exhaust this address
observation. The four partitions are 24 preserved, 24 offset-only, 48
stride-only and 48 joint changes. A sign change can preserve every address
while breaking the field type contract. The receipt therefore reports the
address projection separately from the full checker verdict. Other record
grammars, bit-fields, loader mechanisms and mixed toolchains are outside
this enumeration. Map family labels retain their sampled status.

## Measured single-factor coverage

The [current inventory](single-factors/README.md#current-grammar-inventory)
indexes evidence for each Annex A grammar head in six C++ drafts.
The earlier single-factor campaign measured typed imports, separately
compiled clients and individual compiler switches. Its denominators and
checker disagreements are recorded per profile, independently of the P0
family ledger. In that C++23 campaign, 35 of 351 grammar heads had a
direct witness, including client contexts. All 35 observed broken
parameter imports have a checker finding on the imported symbol in both profiles.
Four constant-evaluation clients verify one declaration change on both profiles.
Four integer-literal productions share one representative per value under the
[fixed-int template argument rule](single-factors/README.md#scoped-reduction-of-literal-spellings-n4950).
All four remain independent obligations outside that rule's domain.

The [two coverage metrics](single-factors/README.md#two-coverage-metrics)
therefore use different denominators. The earlier N4950 campaign had a
witness or scoped rule for 39 of 351 heads (312 open at that stage).
Within the literal rule, each of the two measured compiler profiles requires
256 representatives for 1,024 reference cells. The global number of required
generator scenarios remains open.

### Scoped reductions in the single-factor generator

| Change | Source acceptance and typed calls | Binary linkage and layout | Generator action |
|---|---|---|---|
| GCC 14.2 diagnostic-color aliases | Equivalent to canonical argument | Equivalent | Follow alias to representative |
| GCC 14.2 color, line wrapping, caret and option-name formatting | Irrelevant in the direct-driver fixture | Irrelevant | Use unchanged producer |
| Additional fresh names in the generated declaration `void f(int name);` | Same callable function type | Same linked name and calling convention | Keep the existing rename control |
| Optimization levels, warning policy, macros and unreviewed arguments | Open unless independently established | Retain measured effect, observed equality or unknown | Keep scheduled trials |

These reductions apply to the named fixtures. Diagnostic text and debug names
are outside their contract. Revisit the option rules on compiler changes or if
build tooling consumes diagnostics. Revisit the rename rule for macros, default
arguments, dependent expressions or arbitrary user headers. The compiler
inventory keeps unreviewed spellings. No empirical equality authorizes pruning.
The [reference run and scope](single-factors/README.md#reduction-audit) specify
how to replay the planned variants.

The [six-axis configuration experiment](single-factors/README.md#factorial-configuration-experiment)
exercises all 64 combinations before selecting eight representative builds.
It keeps optimization and RTTI together for a macro-dependent exported
function and records which axes changed each observation.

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

The expanded shortlist, including the two runtime observations below, contains 20/780 pair labels; 760 pairs remain outside it. That is a screening backlog. Many pairs may be independent or inapplicable. As a three-way challenge, try L3×C1×C3 with a bit-field crossing an allocation-unit boundary: packing changes the aggregate classification, register pressure forces fallback, and the classification change may disappear under exhaustion. Run the full eight combinations and observe payload placement and subsequent arguments. Mark this as a hypothesis until measured.

| Candidate | Composition to try | Required observation |
|---|---|---|
| L3×C1×C3 | Cross bit-field allocation-unit boundaries and vary aggregate field class and argument register pressure. | Measure the aggregate payload and following argument at an assembly entry point in all eight combinations. |

| Candidate | Composition to try | Required observation |
|---|---|---|
| R4×S4 | Split local-static storage across DSOs during initialization retry. | Count attempts and compare object identity across both libraries. |
| D2×S4 | Split TLS binding across DSOs. | Observe same-thread writes across libraries and independent values across threads. |

### Turning the ceiling into an execution budget

For a bounded fragment with N admissible interface states and one fixed consumer context, at most N(N−1) ordered nonidentity replacements exist; include N more for identity controls. For a family subset S with finite local state counts n_i and frozen outside context, N is at most the product of the n_i. Sum per-fragment bounds for a conservative budget and deduplicate shared builds. Example: three independent binary predicates yield eight states, 56 directed nonidentity transitions and eight identity controls, before feasibility pruning. A three-factor eight-corner experiment and an exhaustive 64-transition sweep answer different questions.

For unrestricted C/C++, field counts and nesting depths have no common finite bound in the source model. For example an array of k records can first expose a stride error at different offsets as k and the accessed index vary. Whether these observations collapse to one scenario depends on the equivalence criterion. To certify a bounded denominator publish the grammar/depth bounds, ABI and dialect, consumer operations, observables and equivalence relation; enumerate admissible transitions and justify any reduction. No measured global numerical ceiling follows from this inventory.

## Evidence ledger and implementation handoff

61 scoped requirements (40 local, 20 pairs, one triple). An open cell means no result indexed in this review. A linked receipt applies only to its fixture and profile. Several rows may share an experiment. Archived checker outcomes describe their recorded revisions.

| Ledger ID | Frozen-client failure | Control or partial evidence | Checker explanation |
|---|---|---|---|
| L1 | open | [signed and unsigned enum endpoints preserved across flag changes](enum-certificate/signed_promotions.py) | [Code size change compared with measured underlying width](enum-certificate/checker.py) |
| L2 | [frozen pair](followup/matrix/results.json) | paired preserving edit in same matrix | per-mode verdict and member attribution in matrix |
| L3 | [frozen tag read](packed_pressure.py) | matching layout reads 0xad | field offset change on Item |
| L4 | open | open | open |
| A1 | open | open | open |
| A2 | open | open | open |
| A3 | open | open | open |
| A4 | open | open | open |
| C1 | open | open | open |
| C2 | open | open | open |
| C3 | open | open | open |
| C4 | open | open | open |
| H1 | [old direct cast](covariant/replay.sh) | optimized provider | open |
| H2 | open | open | open |
| H3 | open | open | open |
| H4 | open | [address comparison only](covariant/replay.sh); call through the converted base pointer and inspect the receiver to close this row | open |
| V1 | [frozen pair](followup/matrix/results.json) | paired preserving edit in same matrix | per-mode verdict and member attribution in matrix |
| V2 | open | open | open |
| V3 | [synthetic thunk bypass](covariant/replay.sh) | null return and swapped-provider virtual call | open |
| V4 | [VTT entry](followup/cpp/checker.json) | identity | archived DWARF NO_CHANGE despite client difference |
| M1 | open | open | open |
| M2 | open | open | open |
| M3 | [member access](member-pointers/probe.py) and [converted data-member pointer replay](#converted-member-pointers-across-a-base-reorder) | unconverted pointer, null, unrelated same-named class and optimized provider | base changes on `api::D` list the affected export `read_field` |
| M4 | [member access](member-pointers/probe.py) | optimized provider | open |
| R1 | open | open | open |
| R2 | open | open | open |
| R3 | open | open | open |
| R4 | open | open | open |
| E1 | open | open | open |
| E2 | open | open | open |
| E3 | open | open | open |
| E4 | open | open | open |
| S1 | open | open | open |
| S2 | open | open | open |
| S3 | open | open | open |
| S4 | open | open | open |
| D1 | open | open | open |
| D2 | open | open | open |
| D3 | open | open | open |
| D4 | open | open | open |
| L2×C1 | open | open | open |
| L3×C1 | [frozen bit-field read](packed_pressure.py) | natural and packed providers | directed L2 comparisons |
| C1×C3 | open | open | open |
| R2×C1 | open | open | open |
| H1×V2 | [frozen pair](followup/matrix/results.json) | paired preserving edit in same matrix | per-mode verdict and member attribution in matrix |
| H3×V4 | [VTT entry](followup/cpp/checker.json) | identity | archived DWARF NO_CHANGE despite client difference |
| H3×E2 | open | open | open |
| V3×C2 | [synthetic thunk bypass](covariant/replay.sh) | null return and swapped-provider virtual call | open |
| M1×S1 | open | open | open |
| E1×S4 | open | open | open |
| R3×A2 | open | open | open |
| D4×M1 | open | open | open |
| L1×C4 | open | open | open |
| A2×D1 | [stride at index one](audit_interactions.py) | longer array and index zero | open |
| H4×M4 | [converted member-function pointer replay](#converted-member-pointers-across-a-base-reorder) | same-layout replacements, direct call, unconverted pointer, same-named unrelated class and [optimized provider](audit_interactions.py) | base changes on `api::D` list `invoke` for the method parameter |
| H3×V2 | open | open | open |
| V2×R1 | open | [base moves; one destructor, correct release address](audit_interactions.py) | open |
| M2×S2 | [four name/version combinations](versioned-template/replay.sh) | stable BASE-version sibling in all four | open |
| R4×S4 | [split local-static identity and retry count](shared-runtime/replay.sh) | default and optimized provider | [static storage export removal](shared-runtime/checker.py) |
| D2×S4 | [split TLS writes across DSOs in each thread](shared-runtime/replay.sh) | optimized provider and isolation across threads | [TLS export removal](shared-runtime/checker.py) |
| L3×C1×C3 | [frozen bit-field read and assembly capture](packed_pressure.py) | natural/packed, integer/floating, free/exhausted GP bank | 32 directed L2 comparisons |

### Measurements and acceptance criteria

Replay `python research/standard-space/audit_interactions.py` and `bash research/standard-space/covariant/replay.sh`. Linux x86-64, GCC/G++ 14.2. Experimental scripts live under research. These rows do not modify generator policy or checker verdicts.

| Obligation | Measurement | Requirement for generator and checker sessions |
|---|---|---|
| H4×M4 | Swapping nonvirtual bases preserved the direct method result 23; the same nonvirtual method reached through the old converted pointer returned 11. | Generate old-side conversion and DSO-side invocation separately. Attribute risk to changed B offset on D and its use in the converted member pointer. |
| V3×C2 | Bypassing only the adjusting thunk in the generated vtable changed the nonnull result comparison from true to false. The null comparison and direct conversion still passed. | Preserve the synthetic-fault provenance. Distinguish result adjustment from the base-reorder fixture, where only the direct cast failed. Check both targets and adjustments where evidence supports them. |
| Ordinary-field placement proxy for L3×C1×C3 | Full factorial of payload type (char/double), packing and zero/eight leading doubles. The tag came from %dil in all four char cases and the natural double case with free SSE registers. Other three double cases read 8(%rsp). | This GCC assembly observation shows register exhaustion masks the packing effect on tag location. Repeat with packed and straddling bit-fields, a frozen client, and independent observations of the payload and following scalar. |
| V2×R1 | Deleting via a provider-returned base pointer after moving that base from secondary to primary still destroyed once and released the complete-object address. | Keep a preserving control even when layout changes. Still need an isolated deleting-thunk fault with wrong release address independently observed. |
| A2×D1 | Frozen reads at indices zero/one gave 11/23. Length-only growth preserved both; widening the element changed the second to 37. | Track storage extent and element stride independently. Attribute the wrong index-one read to element growth. The control applies to these reads only. |

To extend the denominator add a new row when a clause or public client path yields a distinguishable outcome under its stated profile. For a new architecture or language revision create a separate clause crosswalk. These counts cover the named P0 inventory; language-wide completeness and a minimal set of consumers remain open.

### Converted member pointers across a base reorder

The replay builds both orders of two nonvirtual bases on Linux x86-64 with
C++17 as the default.
Each order is compiled with independent `using` and `typedef` spellings for
the method pointer and the data-member pointer. The old executable converts
`&api::Base::read` and `&api::Base::value` to `api::D` member pointers and
passes the values to the replacement library. On a reordered replacement,
the base moves between offsets 0 and 4 bytes. Both converted pointers then
read 11 instead of 23. The direct call and both unconverted pointers keep
reading 23. The unrelated `control::D` pointers return 31 and 37, and the
null data-member pointer takes the same control path and returns 0.

abicheck keeps the base-offset and base-order findings on `api::D` and
attributes them to `invoke` and `read_field` in the JSON report. Clang
reads the declaration ID for a parameter alias. For a direct pointer
declarator it joins the owner name printed by Clang to an exact named class
or uses the class alias declaration's target ID. For example, the
`--direct` profile passes `int api::Owner::*` and the direct method-pointer
form through both qualified and globally anchored spellings. The parameter
owner resolves to `api::D` and a same-named `control::Owner` resolves to
`control::D`. CastXML reads the class from the method-type or offset-type node.
Clang 22 can retain the leading `::` in a direct data-member pointer's type
spelling. The comparison canonicalizes the owner when both sides supply
that evidence. Changes to the field type, the method's qualifier or the
resolved owner still produce parameter findings.
The old and new binary symbols are stable. Live and saved reports preserve
the exact attribution and omit the same-named control.

The `--indirect` profile passes the addresses of converted member-pointer
values. `invoke` uses `api::MethodSlot`, a named alias for a pointer to a
method-pointer value. `read_slot` declares `api::Field const*` directly.
Both still read 11 instead of 23 after the reorder. A null stored member
pointer and a null outer pointer both return 0. The live and saved findings
name `invoke`, `invoke_direct_slot`, `read_direct_slot` and `read_slot`.
Both direct forms change from 23 to 11 on reordered providers. CastXML
follows the resolved type nodes. Clang follows an alias declaration ID,
resolves a named member-pointer alias under one ordinary pointer at file
scope, or reads a direct declarator such as `int ::api::D::**`. A control
uses a namespace introduced by a using directive before a same-spelled
namespace is declared. Clang leaves the owner unresolved in that case.
The checker declines two added pointer layers in this profile.

The `--references` profile passes both converted values through lvalue
references and rvalue references. The five affected exports are `invoke`,
`invoke_rref`, `read_direct_lref`, `read_lref` and `read_rref`. All five change from 23 to 11 on
reordered providers. The unconverted base and unrelated owner still return 23
and 31 through lvalue references. A reference bound to a null data-member pointer
returns 0 through either reference category. CastXML follows the reference type
node. Clang follows the parameter alias ID for `api::MethodLRef` and
`api::FieldRRef`, or resolves the file-scope spelling `api::PM&&`,
`api::Field const&` or `int ::api::D::*&`. The mixed reference-to-pointer
control remains unattributed. More deeply wrapped declarators and dependent
or anonymous owners require separate evidence. Replacing a reference alias in an
export with its spelled-out reference type leaves the compiled type and the
client observations equal. The base-layout schedule varies `using` versus
`typedef` with a fixed alias name at the export.

The runtime result is scoped to this nonvirtual Itanium C++ ABI fixture
with mixed class definitions.
The replay passed with Clang 19, Clang 22 and GCC 14, each checked through
the Clang and CastXML header readers. The indirect and reference profiles' full and reduced
observations matched in all 18 tested compiler, standard and reader configurations
across C++17, C++20 and C++23.

The [Lean model](../../formal/lean/AbiLean/MemberPointerBaseAdjustment.lean)
preserves the ordered base offsets, eight, ten or eleven client values and the
affected export identities. Four ordered layout pairs are necessary and
sufficient under these observations. Each declarator profile checks all 64
transitions across eight releases against the four exported rows. The
reduced replay compiles only the two releases used by those four rows. The direct
profile varies the method and field qualifications independently. The alias,
indirect and reference profiles vary their `using` and `typedef` spellings
independently. The proof preserves the distinct affected export names for each
fixed profile. The standard is fixed within each replay.

```sh
python -m abiforge.run.member_pointer_base_adjustment full.json --backend clang
python -m abiforge.run.member_pointer_base_adjustment compact.json --backend castxml --reduced
python -m abiforge.run.member_pointer_base_adjustment direct.json --backend clang --direct
python -m abiforge.run.member_pointer_base_adjustment indirect.json --backend clang --indirect
python -m abiforge.run.member_pointer_base_adjustment references.json --backend castxml --references --std c++23
```

### Equivalent spellings of a member-pointer reference

The reference-alias replay compares three spellings on stable ELF exports.
It uses the whole parameter alias `api::FieldArgument`, a reference around the
member-pointer alias `api::Field const&`, and a fully spelled declarator
`int ::api::D::*const &`. A frozen executable imports seventeen compared exports. The
compiler checks their exact function types, and the frozen client produces
the same values through all three spellings whenever the effective types
agree. The other transitions compare the declarations and report the changed
export identities without running a mismatched call.

Clang follows the parameter's alias ID, resolves an earlier named member-pointer
alias under a reference, or recognizes a simple fully spelled declarator at
file scope. The last path checks the owner against visible named records.
It accepts builtin leaves and named record or enum leaves visible through
ordinary namespace paths. This includes scalar fields, array elements and
simple method results and arguments, each optionally through one pointer
or lvalue or rvalue reference. One nesting level of free-function pointer
arguments or results is supported when the callback itself has simple leaves. It retains
element cv-qualification, an unknown outer bound and positive fixed bounds in order.
CastXML uses its structural reference kind and Clang's complete type joined to the same
export parameter, which preserves the method qualifiers the XML can omit.
Clang counts ordinary pointer levels separately from `::*` and distinguishes
the outer reference from a method ref-qualifier. Live and saved comparisons
retain the field type, method owner, outer reference category, method
ref-qualifier and exception specification findings. The array controls retain
element type, owner, extent, dimension order and rank on stable record layouts.
For the same six initial elements, `[2][3]` and `[3][2]` return 37 and 31 at
`[1][0]` in matched calls. The `[6]` and `[2][3]` control returns 41 from the
same flat position with both types, and the checker still reports the rank
change. The bound control crosses `[]` with `[2]` and independently adds
an inner `[3]`. In C++20 and C++23 the frozen client passes the address of
a matching member, returning 23 for the one-dimensional form and 41 for
the two-dimensional form, whether the outer bound is written or unknown.
In C++17 the fixture passes a null member pointer and verifies the result 0.
The named-element controls change the namespace of an equal-size,
equal-alignment record or scoped enum and independently vary the extent.
The two record types have the same unqualified name and different marker
values. The two enum types have the same underlying type and values. The
checker retains the exact qualified identities in both cases. A name
introduced by a using directive before a same-named record is declared
never acquires the later record's identity.
The scalar control switches between two const record fields of the same
size and alignment. For the method control, the result changes between the
two record types, and a by-value argument independently changes between the
two scoped enums. An `int` and a second record argument stay fixed. The direct
form uses a top-level `const` on the enum argument, which the function type
erases. Matched calls return 41 in all four method states. The checker still
reports the precise type pair for each actual change. A later shadow of an
argument's record has the same guard as a later shadow of an array element.
Another method crosses all four transport modes of an argument of the same
record type. The pointer, lvalue reference and rvalue reference point to
const data. Top-level const in the direct pointer argument spelling is
erased by the function type. The frozen client observes 23 with a real
record in the value and reference modes. The pointer mode records the
sum 34 from calls with a real record and a null pointer. The
companion method crosses record identity in its result with pointer
versus rvalue reference, holding its lvalue reference argument fixed. It
returns the member marker 23 or 31. A pointer in either part of the
prototype leaves the exported parameter's outer pointer depth unchanged.
The callback control calls a function from the frozen client. It crosses
`int` and `long` in the callback signature with potentially throwing and
`noexcept` forms. The receiver passes 17 in the `int` state and 8589934609
in the `long` state. It passes a named record by const reference in both,
and catches the requested exception on the throwing path. The raw spelling
also uses top-level const on the callback pointer and an explicit noexcept
literal. The exported call returns a distinct marker in each matching state, and
the outer method's qualifiers and pointer depth remain stable.
The companion method receives a fixed selector callback and returns a
function from the provider. The frozen client calls the returned function
and catches the exception on the throwing path. The returned function's
integer argument type and exception specification vary independently. The
method's own `const & noexcept` and outer parameter reference kind stay
fixed. The star in the grouped return declarator belongs to the callback,
and the outer parameter has pointer depth zero.
The reference-returning method holds the callback arguments fixed and
varies the returned function reference between lvalue and rvalue, paired
with a potentially throwing or noexcept function type. The method's own
`const & noexcept` and the outer lvalue reference stay fixed. The frozen
client calls through the address of the referenced function and observes
the exception path. Both reference categories have the same runtime
markers. Their exact declared types and C++ linkage still differ.
The method taking a function reference also varies that reference's
category and the referenced function's exception specification. Its
neighboring integer arguments, method qualifiers and outer reference
stay fixed. The library calls the frozen client's function twice and
catches the requested exception. The result distinguishes the two
exception paths for either reference category. The exact types and C++
symbols distinguish all four variants.
One transport control crosses a by-value member-function pointer and a
const lvalue reference to that pointer with the nested callback's
exception specification. The inner callback remains an lvalue reference.
A top-level const on the by-value spelling is erased in the parameter
type. Both transport forms have zero ordinary pointer layers. The frozen
client uses a matching provider for each transport, invokes a nonnull
method pointer and observes both exception paths. C++ linkage distinguishes
all four signatures, including transport changes with identical results
for matching clients.
The by-value array-member control crosses two same-named records of
equal size and alignment with extents two and three. Top-level const on
the member-pointer value is erased. The element's const qualification
remains part of the type. The frozen client passes a real member pointer
to each matching provider and the provider reads the last element.
The outer parameter remains a member pointer with depth zero.
The by-value control for non-array data members crosses two same-named record
types of equal size and alignment with two same-named owning classes
in different namespaces. Top-level const on the member-pointer value
is erased. The field remains const-qualified in both spellings. The
frozen client passes a compatible pointer to each matching provider,
which reads a distinct marker in each state.
The outer-pointer control preserves one ordinary pointer around a
data-member pointer. It independently varies the nominal field type
and owning class. Const qualification on the inner member pointer
survives all three spellings. The direct declaration also spells
top-level const on the outer pointer, which is erased from the
parameter type. The frozen client passes the address of a real
member pointer, and the provider dereferences it to read the
selected member.
Snapshots without the optional type evidence need a new extraction to gain it.

The [Lean model](../../formal/lean/AbiLean/MemberPointerReferenceAliases.lean)
compares two independent state bits across the three spellings on each
release. One changes the scalar and array element types, selects the nominal
array element, selects the outer bound of the bound control and changes the
method result. The other changes array shape, owners, outer reference
category and method qualifiers, and selects the method argument type.
The two function-pointer callback controls use the first bit for argument width and the second
for the exception specification. The two function-reference controls
use the first bit for their inner reference category and the second for
the referenced function's exception specification. The transport control
uses the first bit for the outer transport and the second for the
callback's exception specification.
Both bits reach the one-dimensional array control, the bound control, each
named-array control and the method signature. Each has four combinations.
The Lean model witnesses all four method edit masks and proves that a
schedule covering the exact observations must include a joint result and
argument edit. The four shapes of the inner argument already require all
16 ordered type pairs under the exact-type observation. The four result
types also require 16 pairs under the same observation.
Each of the five callback controls has four types and requires 16
endpoint pairs when the exact types are observed in isolation.
The by-value array-member control also distinguishes four exact types
and needs 16 directed endpoint pairs. Its two axes are the nominal
element type and the fixed array extent.
The non-array control needs 16 directed endpoint pairs for
its four types, selected independently by the field type and owning class.
The outer-pointer control also needs 16 directed endpoint pairs for
its four exact types with the inner const qualification held fixed.
Sixteen of 144 ordered comparisons are
necessary and sufficient to preserve the exact old and new parameter types,
changed exports and available runtime observations. The theorem holds for
both the null and the non-null client profiles. The full and compact
observations match in all 18 tested configurations across GCC 14, Clang 19,
Clang 22, C++17, C++20, C++23 and both
header readers on Linux x86-64. Independently varying the controls that share
a state bit, dependent bounds and leaf types, alias lookup for named
leaves, further grouping inside a callback, more callback nesting, and
deeper indirection around the member pointer require separate evidence.
Other by-value member-pointer shapes have separate coverage obligations,
including the runtime use of an unknown outer array bound.

The compiler stays fixed within each schedule. In a separate C++20 probe
with identical sources, swapping Clang 19 and GCC 14 providers preserved
frozen-client values and parameter findings in both directions. The
Clang-to-GCC comparison still reported the removed ELF constructor symbol
`_ZN3api1DC2Ev`. The full ABI observation therefore distinguishes this
mixed-compiler transition.

```sh
python -m abiforge.run.member_pointer_reference_aliases full.json --backend clang
python -m abiforge.run.member_pointer_reference_aliases compact.json --backend castxml --reduced
cd formal/lean
lake env lean --run MemberPointerReferenceAliasesVerify.lean ../../full.json ../../compact.json
```

### Inner const on a pointer to a data-member pointer

The [AbiForge replay](../../abiforge/run/member_pointer_qualifier_aliases.py)
varies the inner const qualification of one ordinary pointer to a
data-member pointer in a C-linkage parameter. It runs separately with a
scalar member and with a rank-one array member of fixed extent two. Each
type has three spellings. The first uses an alias for the whole parameter,
the second uses an alias for the member pointer and the third spells the
declarator directly with additional top-level const on the outer pointer.
The compiler checks the exact function pointer type for every release.
Changing the inner const in either direction makes the old typed C++ client
fail recompilation. Adding const still allows direct calls with the old
argument type and reports `PARAM_POINTEE_QUALIFIER_ADDED` and
`COMPATIBLE_WITH_RISK`. Removing const rejects the old argument at a direct
call and reports `PARAM_POINTEE_QUALIFIER_CHANGED` and `API_BREAK`.
The frozen executable imports the same C-linkage symbol and reads 23 from
either provider. Both header readers report the exact old and new types, and
spelling-only edits report `NO_CHANGE`. The CLI regression checks each
direction with live and saved snapshots.
In the array control, the same class and library export are used while
the selected array member changes from extent two to extent three and
gains inner const. The old source call is rejected and both readers report
`FUNC_PARAMS_CHANGED` with the two exact bounds.

The [stored comparison regression](../../tests/test_function_signature_cutover.py)
also covers an older producer's kind for completely spelled by-value
member pointers. The old Clang reader recorded `VALUE` for grouped
declarators where the current reader records `POINTER`. An unchanged
declarator of a supported type compares equal in both directions. A
different method return type, an array bound change and a switch to an
outer reference still report a changed parameter.

The [Lean model](../../formal/lean/AbiLean/MemberPointerQualifierAliases.lean)
reduces the 36 ordered spelling and type pairs to four for each fixed
member shape. It proves that
keeping one spelling per ordered type pair preserves the model's exact
types, findings, verdict, both recompilation results and frozen client value.
The two directed qualifier edits and two identity controls are all needed
when exact old and new types are part of the observation. The full and
compact replays check the model against GCC 14, Clang 19 and Clang 22 in
C++17, C++20 and C++23 with both header readers on Linux x86-64. The
scope holds the field type and owner fixed within each schedule, uses C
linkage and varies const on the member pointer. Higher array ranks and
the symbol observation for C++ linkage require separate replays.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --array-member
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --array-member --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Const on a method and on the pointer that designates it

For a C-linkage parameter with one ordinary pointer around a member-function
pointer, the replay varies const on the member-pointer value and on the
method receiver independently. Both methods take an `int` and return an
`int`. Each of the four exact parameter types is built with a whole-type
alias, a member-pointer alias and a direct declarator. The direct form also
puts const on the outer pointer to check that function parameter adjustment
erases it.

With the method receiver held fixed, adding const to the member-pointer
value preserves a direct source call and reports `COMPATIBLE_WITH_RISK`.
Removing it rejects the old direct call and reports `API_BREAK`. An old
function-pointer binding fails to compile in both directions. The frozen
client uses the same method type and prints 23 on the replacement library.
A change to the method receiver rejects both old source clients and reports
`FUNC_PARAMS_CHANGED` with the exact types, including when the member-pointer
value qualifier also changes. The replay omits frozen execution for these
pairs because they would pass a member pointer of a different method type.
The receipt records that omitted observation as an empty list.

The [Lean model](../../formal/lean/AbiLean/MemberMethodPointerQualifierAliases.lean)
reduces 144 ordered spelling and type pairs to 16. All 16 exact ordered type
pairs are needed for this observation. The compiler replay checks the same
partition in 18 configurations on Linux x86-64 with GCC 14, Clang 19 and
Clang 22, C++17/20/23 and both header readers. The model holds the class,
argument, result and C linkage fixed. Deeper indirection, method
ref-qualifiers and exception specifications require separate evidence.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --method-member
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --method-member --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Const on a member-function pointer passed by reference

The method replay also runs with a fixed outer `&` or a fixed outer `&&`.
Its source client passes the old lvalue or casts the named argument back
to its old rvalue-reference type. In each category, adding const to the
member-pointer value preserves that direct call and the checker reports
`COMPATIBLE_WITH_RISK`. Removing const rejects the direct call and reports
`API_BREAK`. Both edits reject the old function-pointer binding. A change
to const on the receiver still reports `FUNC_PARAMS_CHANGED`, including
the joint edit. The frozen executable prints 23 for pairs whose receiver
types agree. As in the pointer replay, receiver edits have no runtime
observation.

In a separate category-change control, a const lvalue reference accepts
the old mutable rvalue, while the mutable rvalue reference rejects the
old const lvalue. Both transitions report `FUNC_PARAMS_CHANGED` with exact
types. Live and stored CLI comparisons exercise both directions.

An additional compiler control adds volatile to an already const member
pointer. The const lvalue reference loses binding to a temporary and
reports `API_BREAK`. The const rvalue reference preserves the direct
call and reports `COMPATIBLE_WITH_RISK`. This control is outside the
const-only reduction.

Lean proves the same reduction from 144 to 16 ordered pairs within each
reference category. It proves that the two categories have distinct exact
types for every pair of method and member-pointer qualifications. The
full and compact replays agree across the 18 Linux x86-64 configurations
above for each category. The sections below cover references to data-member
pointers separately. Mixed-category runtime calls are outside this replay.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases lvalue.json --cc g++ --std c++20 --backend clang --method-reference lvalue
python -m abiforge.run.member_pointer_qualifier_aliases rvalue.json --cc g++ --std c++20 --backend clang --method-reference rvalue --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../lvalue.json ../../rvalue.json
```

### Const on an array-member pointer passed by reference

The array-member replay varies the member-pointer value's const and the
array extent independently. It holds the owner, C linkage and nominal
element type `const element::Record` fixed, and chooses extent 2 or 3.
It builds each exact type as a whole-type alias, a member-pointer alias
and a direct declarator. The replay runs separately with `&` and `&&`.

For each category and extent, adding const to the member-pointer value
preserves the old direct source call and reports `COMPATIBLE_WITH_RISK`.
Removing const rejects the direct call and reports `API_BREAK`. Both
directions reject the old function-pointer binding. The frozen client
prints 23 with either qualification when the old and new extents agree.
A bound edit rejects both old source clients and reports
`FUNC_PARAMS_CHANGED` with the exact types, including when the
member-pointer qualification also changes. The receipt omits the frozen
call for a bound edit because it would pass a different member type.

Separate live and saved CLI controls report the exact types on a change
between a const lvalue reference and a mutable rvalue reference. The const
lvalue reference accepts the old mutable rvalue in the compiler control.
Adding volatile to an already const pointer loses temporary binding for
`&`, which reports `API_BREAK`. The same edit on `&&` preserves the
direct call and reports `COMPATIBLE_WITH_RISK`.

The [Lean model](../../formal/lean/AbiLean/ArrayMemberPointerReferenceQualifiers.lean)
proves that preserving the exact types and observations requires 16
ordered pairs out of 144 for each reference category. Full and compact
replays agree in each category across 18 Linux x86-64 configurations
using GCC 14, Clang 19 and Clang 22, C++17/20/23 and both header readers.
Each replay uses the same compiler, standard and reader for both releases.
The category and volatile controls are outside that reduction, as are
changes to the element qualification and other ranks and bounds.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --array-reference lvalue
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --array-reference lvalue --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Const on a scalar data-member pointer passed by reference

For a fixed outer `&` or `&&`, the replay independently changes const on
the member-pointer value and selects the nominal field type
`const element::Record` or `const element::Other`. Both records have the
same member layout. The owning class, its two fields and the C-linkage
export are fixed. Each type has three spellings with a whole-type alias,
a member-pointer alias and a fully written declarator.

Adding const to the pointer value preserves the direct source call and
reports `COMPATIBLE_WITH_RISK`. Removing const rejects that call and reports
`API_BREAK`. The old function-pointer binding fails to compile in both
directions. The frozen executable prints 23 when the field types agree.
A nominal field-type edit rejects both old source clients and reports
`FUNC_PARAMS_CHANGED` with the exact types, including when const on the
pointer value also changes. The replay omits frozen execution for such an
edit because the old pointer designates a different member type.
The source graph keeps the owner and field type as separate dependencies
in a directly written declarator.

Separate compiler controls test changing reference category, adding volatile
to an already const pointer value, and changing const on the field type of
a mutable lvalue reference to a member pointer. That last edit rejects the
old direct call in both directions and reports a source break through both
direct and aliased spellings.

The [Lean model](../../formal/lean/AbiLean/ScalarMemberPointerReferenceQualifiers.lean)
establishes 16 necessary and sufficient ordered pairs out of 144 for
each reference category. Both replays agree in the 18 Linux x86-64
configurations per category using GCC 14, Clang 19 and Clang 22,
C++17/20/23 and the Clang and CastXML readers. Each comparison uses the
same compiler, standard and reader on both sides. The separate controls,
changes to the owner and deeper wrappers are outside this reduction.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --scalar-reference lvalue
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --scalar-reference lvalue --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Known and unknown outer bounds on a referenced array-member pointer

This replay fixes the owner, C linkage, element type
`const element::Record` and inner extent 3. It independently changes the
outer bound between `[2]` and `[]` and the const qualification of the
member-pointer value. Each exact type has three spellings. The replay runs
separately for `&` and `&&`.

The old function-pointer binding rejects every bound edit. Both readers
report `FUNC_PARAMS_CHANGED` with the exact types, including on an edit
that also changes const. The old direct source call always rejects
`[][3]` to `[2][3]`. It accepts `[2][3]` to `[][3]` in the cases below.

| Compiler and standard | Old direct call with `&` | Old direct call with `&&` |
|---|---|---|
| GCC 14, C++17/20/23 | Accepts if the pointer value keeps or gains const, or stays mutable. | Same |
| Clang 19/22, C++17 | Rejects | Rejects |
| Clang 19/22, C++20/23 | Accepts if the new pointer value is const. | Accepts for all four qualification pairs. |

The frozen client runs when the old and new bounds agree. It prints 23
when it passes a real member pointer. For an unknown bound in C++17 it
passes a null pointer and prints 0, so building that executable exercises
neither compiler's conversion from a known bound. The receipt omits frozen
execution across a bound edit. Each comparison holds the compiler, reader
and dialect fixed.

The [Lean model](../../formal/lean/AbiLean/UnknownArrayMemberPointerReference.lean)
proves that 16 ordered pairs are necessary and sufficient for the 144
spelling and type pairs within a configuration. It also provides explicit
counterexamples to merging the GCC and Clang direct-call observations or
merging the Clang C++17 and C++20 observations. Full and compact replays
agree in 36 Linux x86-64 configurations across GCC 14, Clang 19/22,
C++17/20/23, both readers and both reference categories.

Separate controls change the array element's qualification with the bound
held fixed. They exercise a mutable lvalue reference and references to a
const member-pointer value. The checker reports a source break when the
old direct call fails, and a risk when the reference can bind the converted
pointer but the old function-pointer type no longer binds. These controls
and combined changes to the bound and element qualification are outside
the Lean reduction.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --array-bound-reference lvalue
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --array-bound-reference lvalue --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Element const on an array-member pointer passed by value

This replay crosses the outer bound `[2]` or `[]` with the const
qualification of the array element. The inner bound is 3, the owning
class and its fields are fixed, and the export has C linkage. Each exact
parameter type is compiled through a whole-type alias, a const-qualified
member-pointer alias and a direct declarator with top-level const. The
compiler verifies the same adjusted function type through all three
spellings.

With the bound fixed, adding element const preserves the old direct
call and reports `COMPATIBLE_WITH_RISK`. Removing it rejects the old
direct call and reports `API_BREAK`. Both edits reject the old
function-pointer binding. A bound edit retains `FUNC_PARAMS_CHANGED`
and both exact endpoint types, including on a joint edit that adds or
removes element const.

GCC 14 accepts the direct conversion from `[2][3]` to `[][3]` in
C++17/20/23 when it preserves or adds element const. Clang 19/22
accepts those cases in C++20/23. Neither reader reports a separate
qualifier finding on a bound edit. The replay runs the frozen executable
only for the same adjusted parameter type on both sides. It prints 23
for a real member pointer and 0 for the C++17 unknown-bound null control.

The [Lean model](../../formal/lean/AbiLean/ArrayMemberPointerValueQualifiers.lean)
proves that 16 of 144 directed pairs are necessary and sufficient in
each of the 18 Linux x86-64 configurations using GCC 14, Clang 19/22,
C++17/20/23 and both header readers. It preserves the difference between
the C++17 compiler observations and proves that the modeled GCC and Clang
observations agree from C++20. The replay fixes each compiler, dialect and
reader across both releases.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --array-bound-value
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --array-bound-value --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Field const on a scalar data-member pointer passed by value

This replay independently selects the owning class, `api::D` or
`peer::D`, and the const qualification of the field type
`element::Record`. The two classes are unrelated and have the same
layout. Both declarations stay in every release, and the export has C
linkage. The compiler verifies the adjusted parameter type through a
whole-type alias, a member-pointer alias with top-level const and a
direct declarator with top-level const.

With the owner held fixed, adding const to the field type preserves
the old direct call and reports `COMPATIBLE_WITH_RISK`. Removing it
rejects the old direct call and reports `API_BREAK`. An old
function-pointer binding rejects both edits. Changing the owner
rejects both old source clients and reports `FUNC_PARAMS_CHANGED`
with both exact types, including when field const also changes. The
frozen client runs when the adjusted parameter types agree and prints 23.

The [Lean model](../../formal/lean/AbiLean/ScalarMemberPointerValueQualifiers.lean)
proves that 16 ordered pairs are necessary and sufficient for the 144
spelling and type pairs in each replay. The full and compact runs agree
across the 18 Linux x86-64 configurations using GCC 14, Clang 19/22,
C++17/20/23 and both header readers. The model holds the nominal field
type fixed and compares both releases within one compiler, dialect and
reader configuration.

```sh
python -m abiforge.run.member_pointer_qualifier_aliases full.json --cc g++ --std c++20 --backend clang --scalar-value
python -m abiforge.run.member_pointer_qualifier_aliases compact.json --cc g++ --std c++20 --backend clang --scalar-value --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

### Pointer-valued fields selected by data-member pointers

The export takes a pointer to a data member by value or by mutable
lvalue reference. The first replay independently changes the owning class
(`api::D` or `peer::D`) and the field's pointee (`first::Item` or
`second::Item`). The owning classes are unrelated and have equal
layouts. The two pointee types also have equal layouts. Every release
keeps all four named types and uses C linkage for the export.

For each exact type the compiler confirms three equivalent declarations:
a whole-parameter alias, a member-pointer alias and a direct declarator.
The by-value alias and direct forms also exercise the erasure of
top-level const on a parameter. Changing either name rejects the old
function-pointer binding and the old direct call. Both readers report
`FUNC_PARAMS_CHANGED` with the exact old and new types, including when
both names change together. Clang and CastXML both record zero ordinary
pointer levels around the member pointer. The frozen client runs on
identical adjusted types and reads the value 23 through the selected field.

The [Lean model](../../formal/lean/AbiLean/PointerValuedMemberFields.lean)
proves that 16 of 144 ordered comparisons suffice and that each ordered
exact-type pair is necessary to replay the complete observation. The
full and compact runs agree in 36 Linux x86-64 profiles, covering GCC 14,
Clang 19/22, C++17/20/23 and both header readers for each transport.
The proof operates within one profile.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend clang --transport lvalue
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend clang --transport lvalue --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

The second replay fixes the owner at `api::D` and independently selects
one or two ordinary pointer levels in the field and the namespace of its
ultimate pointee. A depth change, a namespace change and the joint edit
all reject the two old source clients and produce `FUNC_PARAMS_CHANGED`
with the exact types. Both readers keep the outer parameter pointer
depth at zero, including with a two-level field. The frozen client
follows the selected field's pointer chain and reads 23 for equal types.
The same Lean model establishes the 16-pair minimum for this projection.
The full and compact schedules agree in 36 additional profiles over the
same compilers, dialects, readers and parameter transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport value --vary-field-depth
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport value --vary-field-depth --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

The third replay fixes the owning class and pointee name and varies
const on the field pointer and its pointee independently. For a
by-value parameter or a const lvalue reference, adding pointee const
requires a const field pointer in the new type. A mutable lvalue
reference rejects every field qualification edit. Removing either
const also rejects the old direct call in each transport. An old
function-pointer binding rejects every edit.

Both readers report `PARAM_POINTEE_QUALIFIER_ADDED` and
`COMPATIBLE_WITH_RISK` when the old direct call survives a change.
They report `PARAM_POINTEE_QUALIFIER_CHANGED` and `API_BREAK` when it
fails. The Lean model preserves the two client results and the exact
diagnostic in the 16 retained pairs. Full and compact runs agree in 54
Linux x86-64 profiles with the same compilers, dialects and readers,
across all three transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport const-lvalue --vary-field-qualification
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport const-lvalue --vary-field-qualification --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

The fourth replay selects a field that stores a function pointer. It
holds the owning class and callback result fixed and independently
changes the callback's argument between two equally laid out,
same-named records and its `noexcept` specification. Direct declarations
write `noexcept(true)` or `noexcept(false)` and the compiler confirms
their equivalence to the corresponding alias types.

Changing either part of the callback type rejects both old source
clients for by-value and mutable lvalue-reference parameters.
Removing `noexcept` still changes the type of the selected data member.
Both readers retain the qualified argument type, exception
specification and owner. The checker reports `FUNC_PARAMS_CHANGED`
for each edit and the frozen client calls through the field and reads
23 for equal types. The Lean model proves the 16-pair minimum in each
of the 36 Linux x86-64 profiles over the same compilers, dialects and
readers for these two transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-callback-field
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-callback-field --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

The fifth replay puts the C export in `published`. In this scope
`first::Item` names the local record and `::first::Item` names a
different global record of the same layout. The member-pointer owner
stays at global `api::D` even though `published::api::D` also exists.
Clang prints the member-pointer class with its declaration path, while
the argument can keep its relative spelling. Both readers retain the
actual owner and argument identities. The replay checks argument and
`noexcept` edits independently and together for both transports.

An explicitly anchored argument remains resolved in the presence of
a local using-directive. The readers leave the exact member-pointer
type unrecorded when a relative name also has a competing lexical binding.
Clang 22 can omit an unnamed namespace when printing the member-pointer
owner. The direct lookup leaves that spelling unresolved when it could
refer to a same-named class in an unnamed namespace.
Within each of the 36 namespaced profiles, the Lean model proves the
same minimum of 16 ordered pairs for the exact types and observations.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

The namespaced replay also checks three explicit lookup routes. A namespace
alias, a type using-declaration, and a using-declaration through a chain of
namespace aliases all select one of the same two records. Both readers use
the compiler's declaration IDs to retain the selected type. The compact
schedule keeps the directly written declarator so each of its 16 pairs
still exercises lookup. Whole-parameter and member-pointer aliases supply
the equivalent spellings in the 144-pair replay. Lean verifies the same
exact transitions and observations for all three routes. The full and
compact schedules agree in all 108 profiles, with 36 compiler, standard,
reader and transport configurations for each lookup route.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup chained-import
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup chained-import --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

Two further routes exercise a single earlier using-directive with no
competing lexical binding. The directive exposes either the record name
or a namespace alias used as the first component of a qualified argument.
Both readers join the nominated namespace by Clang's declaration ID and
report the retargeted callback argument. The compact schedule uses the
direct declarator in each pair. The full schedule also compiles equivalent
parameter and member-pointer aliases with fixed qualified argument types.
The full and compact schedules agree in 72 profiles, with 36 compiler,
standard, reader and transport configurations per route.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup directive-alias
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup directive-alias --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Multiple and transitive using-directives

Three routes exercise two active directives, a transitive
nomination, and both together. Both readers follow prior nominations by
their declaration IDs and keep the argument identity when they find one
distinct binding at the first namespace level reached by lookup. A
compiler-backed check also exercises two paths to the same declaration, a
namespace cycle and a nomination added after the function declaration.
Distinct candidates at the same winning level and implicit namespace
bindings leave the inferred type unresolved.

The replay keeps the lookup route fixed on both sides and varies the
callback argument and `noexcept` independently and together. Lean proves
that the 16 directly written pairs preserve the exact type pair, finding,
source client results and frozen client output. The full 144-pair replay
checks those observations across the three spellings. The two schedules
agree in 108 Linux x86-64 profiles across GCC 14, Clang 19 and 22,
C++17/20/23, both readers and the value and mutable lvalue-reference transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup multiple-transitive-directives
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup multiple-transitive-directives --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Priority of competing namespace declarations

For ordinary unqualified lookup, a lexical declaration contributes at its
own namespace. A using-directive contributes the nominated declarations
at the nearest namespace that encloses both the directive and the
nominated namespace. Transitive nominations use the original directive's
scope. Both readers resolve the first component at the deepest level
that supplies a candidate. A qualified tail is resolved only within the
selected prefix. [C++ unqualified lookup](https://eel.is/c++draft/basic.lookup.unqual)

The three replays exercise a nearer direct nomination, a nearer lexical
namespace alias, and a nearer nomination reached through a relay. The
argument uses the selected namespace alias in each case. A type
using-declaration can also introduce a public name. Clang 22 reported
`TYPE_ADDED` for the additional public `Item` in that spelling control,
which requires a separate public-surface observation.
Those routes retain the two exact type bits for the callback argument and
`noexcept`. Lean proves the 16-pair minimum for each fixed route and
proves that adding a strictly farther binding preserves the nearest
bindings. The 144-pair and 16-pair schedules agree in 108 Linux x86-64
profiles across C++17/20/23, GCC 14, Clang 19 and 22, both readers and the
value and mutable lvalue-reference transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup ranked-transitive
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup ranked-transitive --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Qualified lookup through using-directives

Within an ordinary namespace, a visible direct declaration ends that
branch of qualified lookup. Otherwise the readers follow earlier
using-directives inside the namespace. They keep a type when the search
supplies one declaration and leave distinct candidates and implicit
namespace bindings unresolved. [C++ qualified namespace lookup](https://eel.is/c++draft/namespace.qual)

Three routes exercise direct and transitive nominations and a direct
namespace alias that hides a competing nomination inside the reached
namespace. The argument can be relative or globally qualified. A
compiler-backed control supplies the same declaration by two paths,
including a cycle, and adds a competing directive after the declaration.
Lean proves that changing the nominees behind a direct binding preserves
that branch's result and that repeating a nominee preserves candidate
membership. The fixed-route schedule keeps 16 exact callback type pairs
out of 144 spelled pairs. The two schedules agree in 108 Linux x86-64
profiles across C++17/20/23, GCC 14, Clang 19 and 22, both readers and
the value and mutable lvalue-reference transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup qualified-shadow
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup qualified-shadow --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

Joint edits to depth and owner, interactions between depth and const,
field depths beyond two, switching the lookup route between releases,
and other transports or qualifiers require separate replays. Lookup
through implicit namespaces requires a separate model and evidence.

#### Callback argument aliases declared in classes

The Clang and CastXML readers resolve a qualified callback argument to an
earlier type declaration in an ordinary class. They follow the alias's
Clang AST record identity and retain the target's full name. The replay
covers a direct `using` alias, a globally qualified class `typedef` and a
two-alias chain inside a nested class. When a same-named record is the
callback argument, the checker uses the public alias's qualified identity
before deciding whether the export finding is redundant.

Each fixed route crosses the argument target with the callback's
`noexcept` specification, which is part of the function type from C++17.
Lean proves that 16 pairs are necessary and sufficient to preserve the
ordered exact types, with one representative per type pair for the export
finding, overall verdict and the source and frozen-client observations.
The 144-pair replay checks three declaration
spellings per side, with the public alias present in each. A change to the
alias can produce an independent finding. The replay checks the overall
verdict and the findings on `read_slot`. The two schedules agree in 108
Linux x86-64 profiles across GCC 14, Clang 19 and 22, C++17/20/23, both
readers and the value and mutable lvalue-reference transports.

A C++20 control changes a direct
`using` to a same-scope `typedef` in both directions. Both readers report
no change and the frozen client still prints 23.
Moving the alias to the nested class preserves the exported function
type and the frozen result. Both readers report the removal of the old
public alias. That move requires a separate public-surface scenario.
Dependent class members and cv qualification on the callback argument
itself need separate evidence.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup nested-class-alias
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup nested-class-alias --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Inherited callback argument aliases

For an ordinary namespace-scope class with one identifiable base, the
readers record the base at the class definition point. Qualified lookup
follows that chain until it reaches the first direct declaration. A
direct non-type declaration blocks the search. A class
`using Base::Item` declaration carries the selected target's Clang
declaration ID and resolves an otherwise competing pair of base names.

The replay covers one inherited alias, an alias inherited through two
classes with relative and globally anchored base names, and a change
from `using Base::Item` to `using Rival::Item`. In the last route both
base aliases keep their original targets and the export still spells
`Selected::Item`. The compiler and checker observe the changed argument
type. The fixed-route reduction keeps 16 of the 144 ordered pairs per
profile. The Lean model drops an empty link in a single-base chain and
keeps the selected local declaration regardless of the base candidates.
The full and compact schedules agree across 108 Linux x86-64 profiles
covering GCC 14, Clang 19 and 22, C++17/20/23, both readers and the value
and mutable lvalue-reference transports.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup base-using-alias
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup base-using-alias --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### One inherited type declaration across multiple bases

Both readers follow the known bases of a namespace-scope class at its
definition point. A direct declaration ends lookup on that branch. The
readers recover the exact callback argument when every relevant branch
is resolved and all nonempty branches reach the same type declaration.
This includes a base with an empty lookup result and a declaration
reached by two paths in either a nonvirtual or a virtual diamond.
[C++ member name lookup](https://eel.is/c++draft/class.member.lookup)

The three fixed routes vary the target of the same inherited alias and
the callback's `noexcept` specification. Lean proves that an empty
branch, a repeat of a known branch, or a permutation of the resolved
branches preserves the unique declaration. The ordered exact type pairs
still require 16 of the 144 comparisons. The checker verdict and client
observations keep the base graph and its order fixed within each replay.
The full and compact schedules agree across 108 Linux x86-64 profiles
covering GCC 14, Clang 19 and 22, C++17/20/23, both readers and the value
and mutable lvalue-reference transports.

A separate C++20 comparison changes the diamond from nonvirtual to
virtual and back with the alias target held fixed. The export's exact
parameter type and frozen result are preserved. Both readers report
the change to the public bases of `Left` and `Right`, so cross-diamond
edits have their own layout scenario.

The standard merges type declarations by their designated type. In a
C++20 probe where each of two bases declares its own `using Item = First`,
GCC 14 rejects the derived lookup as ambiguous. Clang 19 and 22 accept
it. Merging distinct aliases with the same target needs separate evidence.
Dependent bases also need separate replays.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup virtual-class-diamond
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup virtual-class-diamond --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### A derived declaration hiding a shared virtual base

The readers retain the virtual flag recorded for each resolved base.
When class lookup reaches competing type declarations, it can choose an
overriding declaration if every path to a competing declaration enters
a shared virtual ancestor of the overriding class. That path can
continue through nonvirtual bases inside the shared subobject. A separate
nonvirtual occurrence outside the shared subobject prevents this
reduction. The class definition order narrows the search for an overriding
class. The ancestry check supplies the evidence for the chosen binding.
[C++ member name lookup](https://eel.is/c++draft/class.member.lookup)

Three fixed routes cover a virtual diamond, a virtual base reached
through a nonvirtual relay on the overriding side, and a declaration
inside a common virtual subobject. Each route varies the overriding alias
target and the callback's `noexcept` specification. Lean proves that
removing candidates inside shared virtual ancestors preserves the selected
declaration and that an occurrence outside those ancestors survives. It
also proves that paths reaching the same class can share a lookup state
when they agree on whether they entered a shared virtual ancestor.
The exact type-pair schedule still requires 16 of the 144 comparisons
per route. The compiler control keeps
the same declarations and changes one virtual edge to a nonvirtual
edge. GCC and Clang accept both base orders with the shared virtual
subobject and reject lookup when a competing branch has its own
nonvirtual subobject.
The full and compact schedules agree across 108 Linux x86-64 profiles
covering GCC 14, Clang 19 and 22, C++17/20/23, both readers and the value
and mutable lvalue-reference transports.

The replay covers one overriding class. More general dominance sets and
unresolved or dependent base specifiers need separate evidence.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup contained-virtual-base-dominance
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup contained-virtual-base-dominance --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Base specifiers named through a type alias

When Clang supplies an alias declaration ID in a base specifier, both
readers follow the alias's type nodes to the record ID and require that
record's complete definition at the point of inheritance. This resolves
an alias declared against a forward declaration and avoids binding a
relative desugared spelling to a same-named class in the derived class's
namespace. A base specifier ignores cv qualification of the designated
class. [C++ direct base classes](https://eel.is/c++draft/class.derived)

Three fixed routes cover a `using` alias retargeted between two complete
bases, a chain involving a forward declaration and a cv-qualified
`typedef`, and a retargeted alias selecting the overriding branch above
a shared virtual base. The compiler and checker preserve the exact type
of `Selected::Item` in each build. A change to that type is visible even
when the export and the base specifier keep the same written names.
An alias or target that cannot be resolved by ID leaves the edge unknown.

Lean proves that the alias, qualification, elaboration and parentheses
wrappers preserve the record identity. Within each fixed route the
argument target and `noexcept` still give 16 ordered exact type pairs
out of 144 spelling pairs. The full and compact schedules agree across
108 Linux x86-64 profiles covering GCC 14, Clang 19 and 22, C++17/20/23,
both readers and the value and mutable lvalue-reference transports.

A separate C++20 control changes only the cv qualification on the
public alias. Both readers preserve the exact parameter and frozen-client
result and report the type alias change. Dependent bases need their own
replays.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup aliased-virtual-dominance
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup aliased-virtual-dominance --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Class aliases used as lookup qualifiers

The type designated by the qualifier supplies the lookup context for
`Selected::Item`. Both readers follow the AST record ID when the visible
qualifier is a class alias. A terminal type alias retains its own identity
and type information. The lookup respects the declaration point of the
class members and retains the selected namespace or inherited binding.
An unresolved record ID leaves the lookup unknown. [Qualified lookup in N4950](https://timsong-cpp.github.io/cppwp/n4950/basic.lookup.qual.general)

The three routes cover a retargeted `const` class alias, a `using`
declaration that imports a chain through a `volatile` typedef to a
forward-declared class, and a `const volatile` alias inherited from one
of two bases. The second route has a same-named class in the caller's
namespace. The third keeps a separate `Owner` alias nested in the other
base. Compilers assert the exact callback parameter, including its
`noexcept` state. Both readers detect the retargeted argument on the
stable C export. A separate C++20 control adds `const` to the qualifier's
alias in both directions. It preserves the callback parameter and the
frozen client and retains the typedef change.

Lean proves that the supported alias wrappers preserve a lookup that
uses the record identity. Each fixed route needs 16 ordered exact type
pairs out of the 144 reference spelling pairs. The full and compact
schedules agree across 60 Linux x86-64 profiles. The lvalue-reference
replays cross GCC 14, Clang 19 and 22, C++17/20/23, both header readers,
and the three routes. Six value-transport profiles use Clang 22 and
C++20. Dependent qualifiers and lookup through inline or unnamed
namespaces require separate evidence.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup chained-class-alias-qualifier
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup chained-class-alias-qualifier --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Instantiated alias templates used through a named qualifier

An alias template specialization designates the type obtained by
substitution in its defining type. In `using Selected = Pick<T>`, Clang's
typed AST places the substituted type after the template arguments. Both
readers follow that type to the ordinary class declaration when looking
up `Selected::Item`. A record-valued template argument by itself provides
no evidence of the class that `Selected` designates. [N4950 alias templates](https://timsong-cpp.github.io/cppwp/n4950/temp.alias)

The three routes retarget an alias template with a fixed argument, pass a
new argument through an imported two-link alias chain, and select the
result through a class template's explicit specializations. Each route
holds the C export and its direct parameter spelling fixed when changing
the callback's argument. A separate control changes an ignored template
argument and keeps the substituted class fixed. The compiler's exact type,
the absence of an export finding and the frozen client agree for that
control in both directions.

For a fixed class member lookup, Lean proves that two instantiated aliases
with the same resolved record identity give the same result and that an
unresolved substitution provides no member lookup. Within each fixed route,
the exact callback argument and `noexcept` states require 16 ordered pairs
out of 144 spelling pairs. The schedules agree across 60 Linux x86-64
profiles. The lvalue-reference runs cross GCC 14, Clang 19 and 22,
C++17/20/23, both readers and the three routes. The six value-transport
runs use Clang 22 and C++20. This replay covers nondependent uses with an
ordinary named alias and a resolved ordinary class target. Direct
`Pick<T>::Item` spellings with only a parameter type string, dependent
qualifiers require separate evidence. Lookup in a concrete class template
specialization has its own replay below.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup specialized-alias-template-qualifier
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup specialized-alias-template-qualifier --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Direct member aliases of a concrete class template specialization

When `Selected` names `Box<T>`, Clang provides the ID of the concrete
specialization in the typed alias. Both readers follow that ID to its
completed definition and use a direct member alias such as `Selected::Item`
to recover the callback argument's record type. If Clang provides an
earlier ID, the reader follows the `previousDecl` chain and uses the
definition only once it is visible. A specialization's completeness
affects member lookup and can cause implicit instantiation. [N4950 implicit instantiation](https://timsong-cpp.github.io/cppwp/n4950/temp.inst)

The reference replays select an implicitly instantiated primary template,
one of two forward-declared explicit specializations, or a specialization
nominated by an imported alias template. The implicit routes instantiate
the selected class in each release so the spelling of the callback
parameter cannot itself change which member declarations are emitted.
The compiler checks the exact callback type while the checker compares
the stable C export. A separate control compares aliases through the
forward declaration and the definition of the same specialization. The
exact callback type and frozen-client result agree in both directions,
and the checker reports no finding on the export.

Lean proves that linked IDs reach the same member at any given lookup
point, and that the member is unavailable before the completed definition.
Each fixed route needs 16 ordered exact type pairs from the 144 reference
spelling pairs. The schedules agree across 60 Linux x86-64 profiles. The
lvalue-reference runs cross GCC 14, Clang 19 and 22, C++17/20/23, both
readers and the three routes. The six value-transport runs use Clang 22 and
C++20. The replay covers direct aliases of unqualified ordinary record
types in completed namespace-scope specializations. Qualified template-ids
with only a type string require separate evidence.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup forward-specialization-qualifier
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup forward-specialization-qualifier --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Inherited member aliases of a concrete class template specialization

Once a named qualifier identifies a completed specialization, both readers
can resolve a callback argument alias in ordinary bases. An inherited
lookup uses the existing class lookup graph when each direct base has a
compiler-linked alias ID or a globally anchored spelling. A using-declaration
in the specialization uses Clang's resolved target declaration ID and takes
priority over the inherited candidates. Shared virtual base subobjects obey
the same dominance rule as in ordinary classes. [N4950 member lookup](https://timsong-cpp.github.io/cppwp/n4950/class.member.lookup)

The reference schedule tests three routes. A forward-declared explicit
specialization inherits an alias from a base named through another alias.
A dependent using-declaration selects one of two competing aliases during
implicit instantiation. An implicit specialization inherits a declaration
that hides an alias in a shared virtual base. A same-named decoy checks the
base identity in the first route. Separate controls change a base spelling
or replace a dependent using-declaration with a direct import of the same
declaration. The exact argument type and the frozen-client result agree in
both directions, and the checker reports no finding on the export.
Removing the using-declaration makes `Item` ambiguous in the compiler
controls. Making one path use a non-virtual base creates a distinct
subobject and also makes `Item` ambiguous.

The Lean model proves that a direct binding masks the bases and that
starting traversal at a specialization's base edge preserves the state
used for virtual dominance. Each fixed route has four exact parameter
types. Its 16 ordered exact type pairs are necessary and sufficient for
the schedule's observation, compared with 144 ordered spelling pairs. Four
pairs preserve the exact type and twelve change it.
The lvalue-reference matrix crosses GCC 14, Clang 19 and 22, C++17/20/23,
both readers and the three routes on Linux x86-64. The six by-value profiles
use Clang 22 and C++20 with both readers and all three routes.
Alias members with top-level cv-qualification and base types known only by
a relative spelling are outside this replay. The next section records the
separate cases for bases that are themselves class template specializations.

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup inherited-specialization-member
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup inherited-specialization-member --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Member aliases from concrete template base specializations

A class using-declaration can select one of two types named `Item` from
different instantiations of the same base template. Both readers follow
the selected declaration ID in Clang's using shadow. Clang 19 embeds a
typedef type referring to that ID, and Clang 22 embeds the selected alias
declaration. The reader requires agreement with the ID before using
either form. [N4950 using-declaration](https://timsong-cpp.github.io/cppwp/n4950/namespace.udecl)

The replays select between implicit instantiations, select between explicit
base specializations previously named through forward declarations, and
inherit through a single base specifier named by a type alias to a
specialization. The selected members alias ordinary, cv-unqualified record
types. In the single-base route the compiler's alias ID identifies the
concrete base and the checker searches that definition. Controls remove
the import to show ambiguity, change the using qualifier while keeping the
selected declaration, and add an equivalent alias for the base specifier.
A Clang 22 control with both readers names the base specialization before
its definition and checks the same callback type and frozen-client result.

Lean verifies selection by matching declaration identity and the minimum
schedule of 16 ordered exact type pairs per fixed route. The reference
schedule has 144 ordered spelling pairs. The Linux x86-64 lvalue matrix
crosses GCC 14, Clang 19 and 22, C++17/20/23, both readers and all three
routes. The six by-value profiles use C++20 and Clang 22 with both readers
and all three routes. Each replay checks the exact types, the frozen-client
observations and the checker findings. General multiple-base inheritance
without a compiler-resolved import and bases known only by a template-id
type string remain outside this replay. [Lean model](../../formal/lean/AbiLean/PointerValuedMemberFields.lean)

```sh
python -m abiforge.run.pointer_valued_member_fields full.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup import-from-template-base
python -m abiforge.run.pointer_valued_member_fields compact.json --cc g++ --std c++20 --backend castxml --transport lvalue --vary-namespaced-callback-field --callback-lookup import-from-template-base --reduced
cd formal/lean
lake env lean --run MemberPointerQualifierAliasesVerify.lean ../../full.json ../../compact.json
```

#### Direct base identity and virtuality

Both header readers retain the qualified record identity, order, virtuality
and access of fully resolved ordinary direct bases. The checker compares
these identities when both snapshots carry them. A one-to-one correspondence
with the old spelling retains that spelling in the report. Older snapshots
and unresolved base lists retain their original evidence. The new facts
persist in the optional declarations extension.

The replay selects one of two `Base` classes in different namespaces and
varies whether the base is virtual. Each state has three spellings: the
direct name, `Selected`, and a `const`-qualified `Selected` alias. The
compiler confirms the selected base with `__is_base_of` and checks whether
a static downcast is permitted. The frozen client runs on identity- and
virtuality-preserving pairs. The checker detects a real base replacement
with unchanged alias spelling, detects a virtuality change, and keeps
base findings empty for pure respelling. The alias declaration itself can
still contribute a typedef change.

Lean proves that 16 of the 144 ordered pairs retain the exact base identity
and virtuality before and after each transition, its base findings, and
the observation of the frozen client. The full and compact schedules agree
across 36 Linux x86-64 profiles with GCC 14, Clang 19 and 22, both header
readers, and C++11, 14, 17, 20, 23 and the implemented C++26 draft modes.
Both cross-edits of identity and virtuality stay scheduled. A separate pair
reorders two same-named bases and narrows access to one. It checks the first
subobject address and whether a direct upcast is permitted. The certificate
concerns the single-base replay. Template or unresolved bases and arbitrary
layout or call effects require separate evidence.

```sh
python -m abiforge.run.base_alias_layout full.json --cc g++ --std c++20 --backend castxml
python -m abiforge.run.base_alias_layout compact.json --cc g++ --std c++20 --backend castxml --reduced
cd formal/lean
lake env lean --run BaseAliasLayoutVerify.lean ../../full.json ../../compact.json
```

### Public aliases to callback-valued data members

Clang and CastXML retain the canonical signature of a public alias to a
callback-valued data member. A spelling change between a qualified record
and a namespace alias keeps the type. Retargeting that namespace alias
changes the type even when the public alias's written declarator is the
same. The comparison uses canonical signatures when both snapshots have
them. Older snapshots retain their written-type comparison.

The replay edits the argument record and the callback's `noexcept`
independently and together. Its four declaration profiles use `using` or
`typedef`, with the member pointer unqualified or const-qualified. Each
profile exercises all 64 ordered pairs of two exact type bits and a spelling
bit. Lean proves that 16 pairs suffice to preserve the exact before and
after types and the `TYPEDEF_BASE_CHANGED` finding. The compact schedule
uses the namespace alias on both sides to exercise retargeting even when
the written type stays the same. The two schedules agree in 72 Linux x86-64
profiles across GCC 14, Clang 19 and 22, C++17/20/23, and both readers.
Changes to the declaration form or outer qualification between releases
are separate profiles to replay.
A separate C++20 regression checks `Prototype* Owner::*` in both readers
when `Prototype` is a named function type.

```sh
python -m abiforge.run.nested_callable_aliases full.json --cc g++ --std c++20 --backend castxml --member-callback-fields
python -m abiforge.run.nested_callable_aliases compact.json --cc g++ --std c++20 --backend castxml --member-callback-fields --reduced
cd formal/lean
lake env lean --run MemberCallbackAliasVerify.lean ../../full.json ../../compact.json
```

## Loader and C++ runtime crosswalk

GCC 14.2, Linux x86-64. Replay both scripts with bash. These are contracts for the two-DSO client that requires shared state. A library exposing only private state can intentionally choose different visibility.

* **R4×S4 (initialization guard and binding).** The client forces the first initialization through A to throw, retries through B, then returns through A. With default visibility in both libraries there are two total attempts, one successful initialization and one address. Hiding implementation symbols only in B leaves both public accessors and the value 17 intact but produces three attempts and two addresses. Generator: capture attempt count and address identity separately. Checker: identify the participating coalesced storage and guard where evidence permits. This fixture changes both together.
* **D2×S4 (TLS and binding).** A writes 11 in the main thread and 23 in a second thread. With shared TLS, B observes each thread's value. With hidden provider storage, B observes zero in both threads. The worker initially sees zero and the main thread retains 11 in every build. Generator: test both same-thread identity across DSOs and cross-thread isolation. Checker: distinguish per-DSO duplication from an accidental process-wide singleton.
* **M2×S2 (template export and version).** Independently change the exported instantiation from int to long and the version definition from V1 to V2. Changing the name alone fails lookup of the original mangled symbol. With V1 absent, glibc reports missing V1 for either spelling, masking the symbol change. A separate frozen client importing the BASE sibling passes all four libraries. Generator: retain the two loader failure stages. Checker: record both changed facts in the combined cell.

## Proving overlap, uniqueness and coverage

The [closed layout fragment](../../formal/FRAGMENT.md) is the existing Lean precedent. Its abstract bijection and class-key equivalence coexist with exhaustive empirical checks of particular compilers and checker versions. Apply this pattern per fragment.

**Scenario semantics.** Fix an admissible domain U of directed old/new builds, a consumer operation, and an observation function O. A family label denotes a predicate on U. For labels A and B test satisfiability of A∧B, A∧¬B and B∧¬A under the same domain constraints. The first supplies an overlap witness; the latter two separate predicates. Both differences empty proves extensional equivalence in U. Disjoint nonempty labels can still be redundant for an observation objective. To reduce executions instead partition by O(u)=O(v); publish a representative per nonempty class. To claim a class key K is exact prove K(u)=K(v) iff O(u)=O(v), and that every admissible input maps to an executed representative. A passing finite sample cannot discharge a universal obligation over unbounded inputs. Use Lean for inductive proofs or finite decision procedures; bounded SAT/SMT counterexamples are concrete tests and unsatisfiability is relative to the encoding.

**Measured option-aware example.** Replay [profile_partition.py](profile_partition.py). For a char followed by an unscoped enum, cross maximum enumerator 255/256, explicit short-enum on/off, natural layout/pack=1, and O0/O2 in C++17. GCC 14.2 x86-64 matched the independent arithmetic model in all 16 compiled states. Their 256 ordered transitions including identities partition into 25 exact old/new representation classes, or four change masks for (enum width, member offset, record alignment, extent). Offset-change and alignment-change denote identical sets (136 transitions). Width-change and offset-change overlap on 96 transitions; 64 have only width change of these two and 40 only offset change. Masks 0000/0111/1001/1111 have multiplicities 56/40/64/96. Source enumerator values, client behavior and diagnostics are outside this projection. No 256 client binaries were executed. Optimization can be quotiented only within this observation/domain. For width one packing is invisible; at width two packing changes the offset. Preserve such conditional effects.

**Build profiles.** Record independently for old producer, replacement producer and frozen consumer: target triple, data model, compiler/version, dialect/extensions, ordered flags and per-TU overrides, ABI version, standard library and runtime/loader/linker identity. Keep preprocessing macros, packing/enum flags, exceptions/RTTI, visibility, optimization/LTO and relevant environment in the replay recipe. Separate the options supplied from effective ABI facts. Treat a missing flag as unknown when defaults cannot be recovered. Classify a profile axis as equivalent only under a stated projection and evidence; sample same-compiler controls, mixed toolchains and one-sided flag transitions. Validate feasibility and keep compilation rejection separate from a binary mismatch.

**Standards roadmap.** For each published edition maintain stable clause/subrule IDs, normative requirement, preconditions, implementation-defined and unspecified branches, source versus ABI observable, and predecessor/successor links across editions. Record undefined inputs and explicit exclusions. Separate language conformance from the platform ABI and toolchain realization. Close a fragment by reviewing the clause-to-model translation, proving generator soundness/coverage and the observational partition, and validating model predictions against independent compilers, clients and checker evidence lanes. Compose fragments only after mapping shared assumptions and interaction obligations. A claim for an edition requires a reviewed complete crosswalk and justified composition; no such edition-wide certificate is available here.

## First option-aware certificate across edition modes

[Lean 4.15.0 certificate](enum-certificate/EnumProfiles.lean) and [compiler/client replay](enum-certificate/replay.py). Run `lean EnumProfiles.lean` and `python replay.py g++ clang++` from the certificate directory on little-endian x86-64 Linux. The finite model has four binary axes: maximum enumerator 255/256, short enums off/on, natural layout/pack=1, O0/O2. The source is an unscoped unfixed enum with marker 17 following one char in a two-field record. The observation consists of enum width, member offset, record alignment and size. Lean checks both directions of key equivalence, witnesses all five classes, lifts equivalence to ordered transitions (25 exact classes), and checks exhaustiveness and realizability of the four change masks. Its read theorem covers every consumer/provider flag pair: a decoder reads 17 iff the offsets agree. Encoding uses one nonzero byte at the producer offset in an eight-byte zeroed buffer. Distinct offsets can give zero or a shifted nonzero value; width differences alone can be invisible for this marker.

| Clause family | Source obligation | Implementation/profile obligation | Boundary |
|---|---|---|---|
| dcl.enum | Unscoped enum without a fixed underlying type must represent the declared enumerators. | Validate the actual width selected at the 255/256 boundary. | Language rules alone do not select the exact GCC/Clang widths. |
| class.mem / class.mem.general | Two declared nonstatic members with common access, char before Code. | Measure offset, alignment and extent under both packing modes. | Padding size and ABI layout require separate evidence. |
| expr.sizeof and offsetof | Query complete object sizes and the member offset on the eligible record. | Use the producer's measured facts and independently compiled consumer offsets. | Alignment uses compiler __alignof__ across legacy modes. |
| basic.types / byte copying | Copy a valid marker representation to bounded storage and decode bytes into an unsigned integer. | Check little-endian integer interpretation and all observed values. | This wire probe avoids dereferencing incompatible cross-version C++ object types. |

Edition traceability starts with working-draft anchors [N3337](https://timsong-cpp.github.io/cppwp/n3337/dcl.enum), [N4659](https://timsong-cpp.github.io/cppwp/n4659/dcl.enum), [N4861](https://timsong-cpp.github.io/cppwp/n4861/dcl.enum) and [N4950](https://timsong-cpp.github.io/cppwp/n4950/dcl.enum). These are reference points, not an audited equivalence of published editions. Revision-specific paragraph comparison and changes outside this shared source subset remain open.

**Measured realization.** GCC 14.2.0 and Clang 19.1.7 each compiled 16 variants in C++98, 03, 11, 14, 17, 20 and 23 modes. The resulting 224 compiled consumers each loaded all 224 DSOs. All 50,176 provider fact tuples and decoded values matched the arithmetic oracle. The value histogram was 17: 23,520; 0: 21,168; 4,352: 2,352; 285,212,672: 3,136. Every same-profile baseline read 17. This checks one-sided and mixed compiler, dialect and flag transitions. Each consumer's same-profile DSO is its baseline; a third independently varied original provider was not needed for this baseline convention.

**What can be reused.** For representation-only requirements there are five representatives per side. For change-mask requirements four transitions suffice in the abstract model. For other marker values, signed values, actual enum argument transport, fixed or scoped enums, other pack caps, architecture profiles, diagnostics or abicheck findings, rederive the partition. The Lean proof is about the explicit model. The replay checks these particular compiler realizations separately. Neither promotes this fragment to language-wide completeness.

## Enum calls: one layout partition, three consumer operations

[L1, C1 and C4 replay](enum-certificate/calls.py) and [finite route theorem](enum-certificate/CallRoutes.lean). Same 224 profiles as the wire experiment, GCC 14.2 and Clang 19.1.7, Linux x86-64 SysV. Run `python calls.py g++ clang++` in the certificate directory. Run `lean -o EnumProfiles.olean EnumProfiles.lean` then `LEAN_PATH=. lean CallRoutes.lean` with Lean 4.15.0. These observations refine existing rows; they add no new family IDs.

| Consumer operation | Executed | Observed | Scope |
|---|---:|---|---|
| Direct enum argument plus trailing int | 50,176 mixed consumer/provider calls | marker 17 and trailing 91 preserved throughout | Only this nonnegative marker and these enum ranges. |
| Unscoped enum passed through ellipsis plus trailing int | 50,176 calls | Provider consumed both promoted ints correctly throughout | No scoped enum, wider promotion or register exhaustion. |
| Record by value plus trailing int | 10,976 equal-layout pairs | tag 65, enum 17 and trailing 91 preserved throughout | Unequal-layout aggregate calls were skipped. Output zero in those cells marks a skipped aggregate. |
| Assembly observer receiving that same record | 224 independently compiled callers | Took the integer register on 140 builds and the incoming stack slot on 84. Verified marker, tag and trailing argument location. | Single aggregate with no preceding arguments, little-endian, up to eight bytes. |

The arithmetic classification puts the record in memory exactly when its enum field is misaligned. Lean proves the decision is constant within each of the five layout classes and identifies exactly the two memory classes. It also exhibits different layouts with equal transport. Across ordered build pairs there were 10,976 equal layouts, 15,680 different layouts using the same route, and 23,520 different routes. These last two counts derive from the independently verified caller classifications; they are not observed cross-version aggregate failures.

**Generator handoff:** retain direct and promoted calls as controls even when enum width changes. For aggregates distinguish wrong lane from wrong bytes within a lane. To exercise incompatible routes deterministically, supply tagged values in controlled register and stack locations and check the replacement receiver. Vary markers separately before claiming payload-domain completeness.

**Checker handoff:** track enum representation, member offset and aggregate call classification as distinct facts; a layout difference alone cannot establish failure of the direct or variadic marker transfer. The Lean theorem concerns the finite classification model. Checker verdicts, arbitrary payloads and language-wide completeness remain open.

## Payload witnesses for crossed aggregate call classes

[Controlled calls](enum-certificate/payloads.py) and [finite proof](enum-certificate/PayloadClasses.lean) refine L1/C1 without adding another family label. For all 25 ordered pairs of the five layout representatives, the assembly bridge realizes the source route and zero-padded record bytes, sets the unused lane to a distinct tag, and supplies a trailing sentinel. The real C++17 provider reports tag, enum representation and whether the sentinel survived. This isolates callee behavior with deterministic machine inputs; naturally generated callers may leave unused lanes or padding unspecified. The previous caller-side assembly probe independently verified the live caller locations. This run uses one optimization setting (O2) and the common input domain 0 through 255.

GCC 14.2 and Clang 19.1.7 each matched the oracle on 6,400 calls. Seven ordered pairs preserve every input, including two cross-layout directions. Six preserve zero alone. Twelve disagree on route and fail every payload under the bridge sentinels. Lean 4.15.0 checked outcomePartition by native_decide over the bounded model. Reproduce with `python payloads.py g++ clang++`, then compile EnumProfiles.olean and CallRoutes.olean with Lean and run `LEAN_PATH=. lean PayloadClasses.lean`.

For binary pass/fail, one nonzero marker witnesses every failing class pair in this domain. To distinguish all three preservation predicates, zero plus any nonzero marker suffice and are minimal: a single Boolean observation has only two possible results. Exact diagnostic or numerical-value equivalence is a stronger target. The result depends on zero padding, fixed tag and sentinels, common payload range and SysV AMD64. Separately audit negative inputs, widening past 255, unspecified padding and argument register pressure before reusing this reduction there. Product checker judgments are unmeasured.

## Robustness to spare bytes and next certification gates

[SpareBytes.lean](enum-certificate/SpareBytes.lean) quantifies over every payload 0..255 and every assignment of bytes outside the source fields. For the same five layout representatives, fixed tag and unused-lane sentinels, universal preservation is equivalent to matching transport, equal enum offset, and destination enum width at most source width. Necessity uses a separating witness (17 with spare bytes 165); sufficiency follows for arbitrary byte assignments. The result covers the initialized assembly bridge and byte model, without making a claim about C++ evaluation of indeterminate values. After compiling CallRoutes.olean, check with LEAN_PATH=. lean SpareBytes.lean.

Run payloads.py with --fill 0 and --fill 165. GCC 14.2 and Clang 19.1.7 each matched all 6,400 outcomes per fill. Seven ordered pairs pass every payload at zero fill; six do at fill 165. The lost direction is packed 2-byte enum to packed 4-byte enum with unchanged offset and memory transport. The reverse preserves every common payload. For marker 17 the nonzero fill exposes all 19 non-universal pairs; this single test does not distinguish their causes.

Priorities for certifying a larger denominator:

1. For one published edition, pin the edition and draft correspondence and classify each relevant paragraph: modeled, out of scope with rationale, implementation-defined with a target parameter, or open. Require a second review of omissions and cross-references.
2. Split numeric representation into signed values, fixed underlying types and thresholds (255/256, 65535/65536), then cross with direct/aggregate/variadic operations. Retain rules about admissible payloads and promotion on each side. Require a counterexample or a proof before merging partitions.
3. Compose fragments only on explicit interfaces: layout feeds argument and return classification; register pressure and hidden return storage affect placement. Vary caller, old producer and replacement profiles independently. Test controls with common symbols and changed transport.
4. Track coverage per obligation and per profile in a machine-readable ledger: specification source, admissible domain, generator image, independent oracle, proof, compiler receipts and checker modes. Fail validation on missing IDs or invalid receipts; treat open cells as open. An edition-wide claim requires coverage of all in-scope clauses, justified exclusions and interaction composition.

## C++17 enum clause pilot and signed promotion boundaries

[Machine-readable obligations](enum-certificate/cpp17-obligations.json) distinguish experiment, model theorem and open work. Run [check_obligations.py](enum-certificate/check_obligations.py) to check evidence paths and list open IDs. The initial 13 entries are a reviewed-by-author pilot inventory; no claim of full clause or edition coverage follows from counting them.

[Runtime replay](enum-certificate/signed_promotions.py): C++17 x86-64 LP64, GCC 14.2 and Clang 19.1.7, -O2 and both short-enum settings. Twenty-two declarations include signed thresholds (-128/-129, -32768/-32769 and -2147483648/-2147483649), positive thresholds through UINT64_MAX, fixed bases, and scoped declarations. For each declaration cross all four client and provider profiles. Each executable verifies the replacement library ID. All 352 ordered substitutions preserve both endpoints on direct and ellipsis calls and the trailing ellipsis argument (1,408 endpoint calls). Unsigned return encoding permits comparison of negative and high unsigned values in the same harness. Endpoints and profiles are exhaustive for this workload; other input values, changes of declaration between sides and other target ABIs are separate obligations.

For instance, under short enums a minimum of -128 fits signed char, while -129 needs two bytes; both promote to int on these builds. At the positive 32-bit boundary, unfixed enumeration promotion changes from int to unsigned int despite the same four-byte storage. A fixed unsigned-int base with a maximum enumerator of 17 still promotes to unsigned int. Scoped cases use the enum itself at the ellipsis boundary and explicitly retrieve it as that type. [48 compile acceptance/rejection checks](enum-certificate/source_controls.py) exercise fixed-base overflow, implicit conversions and opaque declarations independently of runtime results.

[PromotionRanges.lean](enum-certificate/PromotionRanges.lean) proves for arbitrary interval bounds fitting signed or unsigned long on LP64 that the modeled C++17 unfixed promotion selects a containing type and every preceding candidate fails. The theorem starts with the enum value interval. Deriving that interval from all possible declarations, checking compiler-specific underlying types and independent review of the clause translation are distinct obligations. Reference draft: [dcl.enum](https://timsong-cpp.github.io/cppwp/n4659/dcl.enum), [conv.prom](https://timsong-cpp.github.io/cppwp/n4659/conv.prom), [expr.call](https://timsong-cpp.github.io/cppwp/n4659/expr.call). No checker verdicts were measured.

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

The ordinary-field proxy in packed_pressure.py captures the two payloads and the following argument at an assembly entry point for all eight packing, field-type and integer-register-pressure combinations. With six prior integer arguments, both naturally aligned and packed aggregates go on the stack. With all argument registers available, packing moves the aggregate from registers to memory. The scanner compares 32 directed pairs holding the caller pressure context fixed. Runtime location measurements use matched declarations at each corner.

Run `PYTHONPATH=. python research/standard-space/array-delete/checker.py deletion.json` for R3×A2. The frozen client deletes three provider-allocated elements. After growth the destructor sees byte offsets 16, 8, 0 while a matched client sees 32, 16, 0. Both release the original allocation and call the destructor three times. The member-pointer probe now exercises H4×M4 with a converted nonvirtual member. Swapping bases changes its receiver address while a direct call still agrees with the provider. The exception probe separately records the order of two provider cleanups, one client cleanup and the selected handler.

For M2×S2, run `PYTHONPATH=. python research/standard-space/versioned-template/checker.py versions.json`. The old executable imports the concrete template specialization at VER_1. Renaming it preserves the version node but fails symbol binding. Removing VER_1 fails version lookup, including when the template was also renamed. A separately frozen sibling importing from BASE remains callable in all four cases.

The shared-guard probe makes a function-local static throw on its first initialization. Provider and plugin then share one successful initialization and teardown. With hidden inline linkage they acquire distinct objects, verified by address, constructor attempts and teardown count. The TLS probe creates two threads before loading the provider, verifies global-dynamic and initial-exec relocations with readelf, and exchanges independent thread values. Replacing TLS with one shared object changes both identity and the final observed values. Run the `checker.py` entry points in `shared-guard` and `tls` with a JSON output path.


The map reader requires a unique ID, operation and control for every row. The runner compares these IDs to its probe assignments and fails on an unmapped new row or a stale assignment. CI publishes the full JSON as `linux-x86-64-map-castxml` and `linux-x86-64-map-clang`. Use `--silent-inventory` to replay the historical silent-client list alongside the map. Each registry cell records its classification, including cases where the registered clients did not distinguish the change.

The covariant probe preserves the null and adjusted virtual return while a direct cast fails. The variadic probe uses a producer-supplied type discriminator so that every va_arg is valid. The runtime-floor probe uses a private versioned runtime and an unchanged two-library dependency chain. The results apply to the specified libstdc++, loader, compilers and language modes.


Run `packed_pressure.py out.json --bitfields` to exercise all eight bit-field transport corners. The assembly entry captures the leading field, the straddling tag, the trailing field, the numeric payload and the following argument. Each frozen reader then reads the replacement provider’s tag. One direction masks four padding bits whose values the ABI leaves unspecified.

Run `shared-runtime/checker.py out.json` to pair the two-DSO observations with stripped ELF and public-header comparisons. In the hidden provider the guard, static storage and TLS variable disappear from dynamic exports. The scanner attributes variable removal to the static storage and TLS symbol. The optimized control preserves runtime sharing even when inlining removes the exported helper function.


The signed promotion pilot also runs the L2 scanner on each stripped provider with the public header and enum flags used for that build. Run `PYTHONPATH=. python research/standard-space/enum-certificate/checker.py enums.json --driver g++ --driver clang++ --backend castxml` from the repository root. For 22 declarations and four build profiles the receipt records 352 directed comparisons. Each frozen client checks the replacement ID, both enum endpoints on direct and variadic calls, and the variadic trailing argument. A changed underlying width requires a breaking size finding on Code even when all four endpoint calls preserve their values. Equal-width pairs in this workload require a NO_CHANGE verdict.

### Joint language and compiler-option reduction for a frozen import (M1)

The [binary-input replay](single-factors/binary-input-reduction.sh) crosses
two template argument values (16 and 17), decimal, octal, hexadecimal and binary notation,
and two GCC warning options (-Wall and -Wextra). Run it with Bash and the
repository's abicheck executable on PATH. On Linux x86-64 with GCC 14.2.0,
C++23, -O2 and -g0, the eight builds for each value produced byte-identical
shared objects, including the build ID. All sixteen cells were checked individually.

| Representative | Equivalent spellings and options | Frozen client | Binary-only checker exit |
|---|---|---|---|
| 16, -Wall | 16, 020, 0x10 or 0b10000 with either warning option | Returned success in all eight runs | 0 |
| 17, -Wall | 17, 021, 0x11 or 0b10001 with either warning option | Old import missing in all eight runs | 4 |

For this old library, fixed client, loader environment and binary-only
comparison, two representative pairs suffice for sixteen cells in both the
Forge client campaign and checker replay. Keep both values to exercise both
binding outcomes. Re-establish byte identity after any build change before
reusing results. Header acquisition, diagnostics and debug-enabled profiles
have different inputs and require separate evidence.

### Choosing a replay bound for the measured observation

| Fixture and observation | Full reference | Compact replay | Evidence retained |
|---|---:|---:|---|
| M1 literal and warning-option grid | 16 client runs and 16 checker comparisons | 2 of each | Both binding outcomes. All 16 providers are built and compared byte for byte within their expected value class. |
| A2/A3 frozen array client, per C17 or C++17 profile | 144 client runs | 72 | All four read values for each ordered replacement. All 144 header-aware checker comparisons still run. |
| Six-axis configuration grid, separate observations | 64 builds | 8 | Each observation covers its active-axis combinations separately. |
| Same grid, simultaneous observations | 64 builds | 32 | Every distinct triple of layout, joint symbol and dialect symbol. |

Run the M1 script with `--compact` to skip duplicate executions. A byte
mismatch within a class fails the replay. For the array campaign, pass
`--compact-clients` to the existing command above. Each frozen executable
uses its own results, and reuse requires identical provider bytes within the
same run. Each compact result names the executed provider state in
`client_provider`. Across both language profiles the full and compact receipts
agreed on all 288 rows, including expected and observed values, checker verdict
and finding attribution. Keeping all header comparisons captures signedness
changes even when the provider bytes coincide.

For the six-axis grid, run `configuration_grid.py output.csv --compact-joint`
from the single-factors directory with Python. The full GCC 14.2 x86-64 rerun
reproduced the committed 64 rows. The 32 triples are distinct, so any build
set covering every triple needs at least 32 rows. For an analysis reading
only ordered pairs of these triples, 4,096 ordered configuration pairs
project to 1,024 distinct ordered observations. This last count describes
offline comparisons of the recorded fields. Frozen-client behaviour and
header-aware checker findings require their own evidence. Refresh the full
reference when the fixture or compiler profile changes.

### Which language forms and driver flags can leave the API/ABI grid?

The [scalar parameter replay](single-factors/parameter_spelling_grid.py) fixes
GCC 14.2 x86-64, C++23, -O2, -g0, a direct compiler invocation, and a public
header containing a single non-template free-function declaration. The old
client takes the exact address as `int (*)(int)` and calls it across the DSO.

| Factor at that use site | Collapse to | Domain boundary |
|---|---|---|
| `int`, `signed`, `signed int`, `int signed` | One signed parameter type | Keep the unsigned type as a separate representative. |
| `unsigned`, `unsigned int`, `int unsigned` | One unsigned parameter type | The old signed function pointer fails to compile and its frozen import fails to bind. |
| Top-level `const` on the value parameter | Unqualified function parameter type | Qualifiers on a pointee or referred-to type remain significant. |
| Unused parameter name or omitted name | One declaration | References to the name in defaults, constraints, macros or definitions require separate analysis. |
| Column origin 0, column units byte/display, diagnostic location once/every-line | Default driver flags | These five concrete values format diagnostics. A workflow consuming diagnostic text has a different contract. |

The C++ rules for type specifiers and parameter adjustment establish why the
declarations produce the same function type within each class. The GCC options
control diagnostic presentation. GCC warning selection, error promotion,
preprocessor definitions and ABI-changing flags remain separate obligations.
[dcl.type.simple](https://timsong-cpp.github.io/cppwp/n4950/dcl.type.simple) ·
[dcl.fct](https://timsong-cpp.github.io/cppwp/n4950/dcl.fct) ·
[GCC diagnostic formatting](https://gcc.gnu.org/onlinedocs/gcc-14.2.0/gcc/Diagnostic-Message-Formatting-Options.html)

Crossing seven type spellings, two qualifiers, two naming choices and six
driver configurations gives 168 cells. The full replay tests compilation of
the old source client and execution of its frozen import for every cell,
and compares complete provider bytes within each type class. The compact
replay builds the two canonical declarations. Run both with
`python parameter_spelling_grid.py full.csv` and
`python parameter_spelling_grid.py compact.csv --compact` from the script
directory. These are Forge source/linkage obligations. Scanner interpretation
of source spellings is a separate checker test surface.

The same script accepts `--family array` and `--family function`. Each family
freezes its own client before changing the header and provider.

| Parameter forms in the public declaration | Full → selected with six driver configurations | Control retained |
|---|---:|---|
| `int *`, top-level const pointer, or array of int with omitted/3/17 bound | 48 → 3 | Pointer to const int (also spelled as an array parameter) and reference to a 3-element array give two further canonical types. |
| Pointer to function, parameter declared as a function, or top-level const callback pointer | 30 → 2 | Changing the callback's argument from int to long changes the enclosing function type and its import. |

Together the three disjoint fixture families schedule 7 representatives for
246 source and frozen-client cells. The [per-class receipt](single-factors/parameter-spelling-classes.csv) records the two client exit codes and population of each class. The compact modes skip generation of the
other cells. Keep the full replay when changing the grammar, toolchain or
observation. A reference-to-array parameter preserves the extent, and changing
an inner extent in a multidimensional array can change the adjusted pointee
type. The discarded-bound rule is confined to the outermost array parameter.

### Upper bound for exact checker-input reuse in the GCC option sweep

Run the single-factor C++23 GCC/CastXML sweep with
`--sweep-optimizers --audit-snapshot-inputs`. Each successful acquisition
records the public snapshot content digest, including provenance. The old
snapshot is fixed within each evidence lane. For each lane, count distinct
new digests among rows carrying its field in `option_trials`. A missing
header digest with a DWARF digest represents a fallback comparison.

The 253 scheduled cells yield 20 frozen-client replay classes. The audit
found 94 distinct header-backed documents for 94 comparisons and 159 distinct
DWARF documents for 159 fallback comparisons. Exact input identity therefore
removed zero checker comparisons. Equal client values or equal verdicts do
not establish equality of evidence. This run used CastXML without the
optional clang++ semantic enrichment.

### Lean-checked finite coverage of the five C++ parameter grids

The matrix family adds 36 cells and two representatives. The outer bound of
an array parameter disappears on adjustment. Inner extents 3 and 4 give
different pointer types. The exception family adds 24 cells and two
representatives. A potentially throwing callback and a nonthrowing callback
give different enclosing function types in C++23. Each full replay exercised
the old typed client, frozen import and byte comparison within each class.

With the three families above the measured bound is 306 → 11. Reproduce the
finite certificate on the same GCC profile with the repository's Lean 4.15.0
toolchain on PATH. From the single-factors directory run:

```bash
results=$(mktemp -d)
for family in scalar array function matrix exception indirect reference member method; do
  python parameter_spelling_grid.py "$results/params-$family-full.csv" --family "$family"
  python parameter_spelling_grid.py "$results/params-$family-compact.csv" --family "$family" --compact
  python parameter_spelling_grid.py "$results/params-$family-outcomes.csv" --family "$family" --outcomes
done
python check_parameter_receipts.py "$results"
```

The importer checks the exact inventory of cells against the generator.
The Lean kernel checks the two counts, inclusion of each selected row, and
the existence of a selected row with the same family, canonical parameter
and both observed exit codes for every full row. GCC, the loader and the
receipt importer are empirical or trusted inputs to this certificate.
General C++ semantics and checker verdicts lie outside its statement.


### Certificates for the upper-bound ledger

The indirect-pointer parameter family adds 42 cells and three representatives.
Parameter array adjustment and top-level pointer qualification preserve the
function type within each class. Qualification of the intermediate pointer
or the final int produces a different type. Six parameter families now total
348 cells and 14 selected cases with measured source and loader exits.

Run `bash research/standard-space/single-factors/replay_bounds.sh OUTPUT_DIR`
from the repository root with the project environment and Lean 4.15 on PATH.
The parameter and campaign checkers generate finite statements from the replay
receipts. The kernel checks counts, distinct cell identifiers, selected-row
membership and coverage for M1, the 20 provider classes, the joint grid,
each active-axis grid projection and both array client profiles. For the
253 checker comparisons it checks uniqueness within the header and fallback
lanes. The literal model checks that eight digits in each of four bases decode to
each of the 256 original values. The ordered-pair theorem lifts joint signature
coverage to the 4,096 → 1,024 pair projection. For literal spellings,
the separate GCC and Clang replay supplies its compiler correspondence.

The importers and the measurements are trusted inputs. In particular, the
option-client certificate reads the committed per-option reference observations.
The array importer separately checks all full and compact checker results.
These bounds count different operations and cannot be added.

### References and pointers to members under C++23

| New parameter family | Factors covered in the finite fixture | Full cells | Type representatives |
|---|---|---:|---:|
| Reference | Four cv combinations of int × lvalue/rvalue reference | 96 | 8 |
| Data member pointer | Two declaring classes × mutable/const member | 48 | 4 |
| Member function pointer | Two declaring classes × four method cv combinations × unqualified/lvalue/rvalue method × potentially throwing/nonthrowing | 576 | 48 |

Each canonical type has two declaration spellings and six diagnostic-option
configurations. For every build GCC checks the header declaration's exact
function type against its representative before seeing the provider definition.
The exported linkage name must also be unique among the family's representatives.
A typed source client and a frozen importing executable supply independent
observations. References bind a real int in the baseline. The member-pointer
clients pass null to a provider that accepts the parameter and returns 7.
This covers parameter type and import binding. Calling through a nonnull member
pointer, object adjustment and representation need the M3/M4 experiments.

For all nine families there are two compact schedules. Use `--compact` for
canonical-type coverage (1,068 → 74). Use `--outcomes` for fixed-client
source and loader exit codes within each family (1,068 → 18). Every family
has a compatible and a broken import, so two cases per family are necessary
for the latter observation. Run the full reference when changing the profile,
and use the type schedule for type-specific regressions. The Lean receipt
checks full-to-type and type-to-outcome coverage plus representative membership
using independently executed rows from each schedule. The overall reproduction
entry point is `replay_bounds.sh` above.

### Variadic callback parameters

Adding both a named int followed by an ellipsis and an ellipsis alone extends
the function family from 30 to 54 cells. The source client holds a pointer to
the original fixed-signature overload and the executable imports its mangled
name. Both variadic replacements reject that source assignment and fail the
frozen import. GCC verifies their defining types and distinct exported names.
Across nine families the type budget becomes 76 for 1,092 cells. The fixed-client
outcome budget remains 18. Calling a variadic target or reading its arguments
requires the separate C4 experiments.

### One enclosing C++ parameter declarator

AbiForge crosses the applicable fundamental payloads from the single-factor
campaign and five named type families with 16 forms. The single-factor
campaign handles `void` as an empty parameter list. Named payloads
cover a record, a union, an unscoped enum, a scoped enum and a class template
specialization. The forms cover direct values, pointers, references, adjusted
arrays, array references, callbacks, and data and function member pointers.
Each form has a fixed old `int` payload. An additional 17 boundary transitions
run in both directions where the edition permits them.

| Edition | Reference cells | Type-transition representatives | Scheduled with spelling controls |
| --- | ---: | ---: | ---: |
| C++11 / 14 | 1,062 | 414 | 430 |
| C++17 | 1,066 | 418 | 434 |
| C++20 / 23 | 1,109 | 434 | 450 |

A type-transition key fixes the enclosing form, old type and new type, with
a separate key for each directed boundary. By [dcl.fct] the spelling of an
unused parameter name, the top-level cv of a value parameter and the
outermost bound of an adjusted array disappear from the function type.
Changing one of these choices preserves the key in every payload context
admitted by the generator. Selecting one spelling per key therefore preserves
the exact type on both sides and the corresponding Itanium linkage identity.
The compact schedule also retains one independent respelling control for
each form. The Lean proof checks the selection argument for any
observation that factors through the ordered type pair. The compiler
checks that each generated spelling has the expected exact type and
that the transition preserves or replaces its ELF export as predicted.

The same syntactic token can change the type in a different position.
A cv qualifier on the value of a pointer is discarded, while a qualifier
on a referred-to pointer is retained. A matrix loses its outer extent
and keeps its inner extent. Callback ellipses, receiver cv/ref
qualification and C++17 callback `noexcept` qualify nested function types.
The retaining transitions also exercise member-array bounds and class owners
with the same unqualified name in different namespaces. These cases run
in both schedules.

The checker sees both C++ linkage and stable C linkage for each generated
signature. The C++ lane verifies a breaking finding on each removed export
and an absence of breaking findings for equivalent spellings. Stable C
linkage isolates the parameter evidence from mangling. The receipt asserts
an attributed type finding across the payload grid and checks the finding
kinds on the dedicated boundaries. Both frontends now report a nested ellipsis as a parameter
type change with no enclosing varargs change. CastXML supplies owner,
payload, member cv and wrappers from its XML. Ref qualification and
`noexcept` on nested function types are checked in Clang and listed as
unsupported for CastXML in this campaign. Other static diagnostics are
recorded separately, including any differences in dependency role.
The certificate covers this type and ELF export projection. Runtime
calling behavior, the full diagnostic report, arbitrary templates and
recursive combinations require their own contracts and witnesses.

Run both schedules for a frontend from the repository root.

```sh
python -m abiforge.run.parameter_interactions compact.json --std c++23 --backend castxml
python -m abiforge.run.parameter_interactions full.json --std c++23 --backend castxml --reference
```

Use `--backend clang` to check the Clang header lane and `--cc clang++`
to choose it as the provider compiler. The interval C++11 through C++23
uses the same editions as the single-factor campaign. The reusable proof
is in [ParameterInteractions.lean]. [dcl.fct]

[dcl.fct]: https://timsong-cpp.github.io/cppwp/n4950/dcl.fct
[ParameterInteractions.lean]: ../../formal/lean/AbiLean/ParameterInteractions.lean
