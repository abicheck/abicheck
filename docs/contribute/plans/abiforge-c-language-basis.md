---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Measuring coverage of C compatibility rules

**Status** — proposed research and implementation branches. The first deliverable
is an auditable list of gaps for one C edition. No language-wide completeness
claim or change to checker policy follows from this plan.

## Problem and scope

A C client can stop compiling when a macro disappears even though every
export stays intact. An unchanged C declaration can conceal a different
calling convention in the provider. A frozen Rust client can encounter
the same binary break without exercising a C translation unit. Credit
each observation to the contract it actually tests.

ABIForge already has three starting points.

* The [formal language experiments](abiforge-formal-language-scenarios.md)
  distinguish direct C calls from assigning a function to a callback slot.
* `abiforge/model/compiler_c_dialects.py` models a particular GCC driver's
  language modes, inline behavior and option precedence.
* `abiforge/model/c_abi_l2_inventory.py` records target obligations, witnesses
  and open subcases for native glibc Linux, little-endian SysV AMD64 LP64.
  Reuse that profile for the first [binary experiments](abiforge-abi-inventory.md).

None of these inventories enumerates C language rules independently of
the implemented cases. The C++ Annex A index in `abiforge/run/single_factors.py`
has a separate edition and grammar domain.

## Which profiles add new evidence?

The Linux x86-64 glibc L2 registry has witnesses for all 13 tracked
subcases across eight obligations after the ADR-094 call policy change.
That closes the current list. It does not bound C by those examples.
Keep the release gate on stripped ELF plus matching public headers and
the actual flags. Track each target, evidence level and consumer separately.

Start with these small differential tests before multiplying the build matrix.
The observations below are local probes. Only the L2 inventory counts towards
the existing CI gate.

1. **Audit L2 on the same build.** Build with GCC at `-O2 -gdwarf-5`,
   retain matching debug information, and compare again after
   `strip --strip-debug`. In a by-value `struct Pair { int tag, value; }`,
   reverse the fields and keep `get(p)` returning `p.value`. A frozen caller
   passing `{29, 17}` sees 29 instead of 17. Matching headers found the
   break at L2. Reusing the old header on both sides produced `NO_CHANGE`
   at L2. Adding DWARF recovered `BREAKING` with the stale header.
   Sample records, bit-fields, packing and flag-dependent typedefs with
   matching, missing and stale headers. Require build identity for detached
   debug files. A missing debug type gives no evidence of compatibility.
2. **Exercise ILP32 on x86.** On glibc 2.41, compile
   `struct index { int id; off_t off; time_t timestamp; }` and call
   `stat(".",&info)` with default flags, then `-D_FILE_OFFSET_BITS=64`,
   then also `-D_TIME_BITS=64`. On i386 under QEMU the record occupied
   12, 16 and 20 bytes, and the imports were `stat`, `stat64` and
   `__stat64_time64`. Check layout and dynamic symbol versions separately.
   Preserve the x86-64 control, where all sizes were 24 bytes and the
   second build still switched the import to `stat64`.
3. **Add AArch64 for call rules.** Cross-compile and run frozen clients
   with QEMU user mode and a target sysroot for dynamic tests. Start with
   homogeneous floating-point aggregates, indirect returns and varargs.
   A Clang 19 freestanding probe linked an unchanged object calling
   `keep(3.0, 17)` to old `int keep(double unused, int x)` and new
   `int keep(int x)` providers, both returning `x`. All old pairs returned
   17. The new pair retained 17 on x86-64 and AArch64, and lost it on
   i386. This measures one machine call. Each ABI needs its own proof
   before changing any verdict. Confirm hardware-specific claims natively.
4. **Add x86-64 musl for libc contracts.** Keep each old/new pair on its
   own loader and sysroot. The same flag probe on musl 1.2.5 kept a
   24-byte record and an unversioned `stat` import in all three builds.
   Test feature exposure, callback typedefs and loader behavior. Carry
   glibc symbol-version tests only where applicable.

The Linux L2 checklist also runs two separate hidden-contract families
with a frozen caller. For a tagged pointer and for an ellipsis, independently
change either or both of two selector cases. The same public prototype and
export can yield a preserved or a broken call. Lean checks the minimal
selector set and the verdict possible with partial observations.
See [the native replay](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#hidden-c-contracts-with-a-frozen-caller).
Keep these client-specific results separate from the eight ABI obligations.

The same job derives selector classes for `fcntl`, `setsockopt` and `prctl`
from their documented contracts before any build, replays the full and the
minimum schedules, and checks both against Lean. See
[selector classes](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#selector-classes-of-real-c-protocols).
Next candidates are protocols whose argument types depend on several values
(`PR_SET_MM`, `ioctl` families) and payloads with nested pointers. They stay
`unknown` until their contracts can be stated.

For **C API**, rebuild unchanged old consumers against each header set and
record compiler diagnostics separately from frozen binary execution.
For example, changing `GET(p)` to `GET(p, offset)` left the binary client
working but broke its source. Both L2 and L2 with DWARF returned
`NO_CHANGE`. With both source roots and compilation databases,
`compare --depth source` reported `public_macro_value_changed` and
`API_BREAK`. Keep a harmless spelling change and a private macro as
controls. Start with typed callback assignments, macros, designated
initializers, constants, inline functions and `_Generic` selection.
Include the dialect, feature macros and diagnostic flags in each case.
A source finding alone does not prove a client fails to compile.

Promote a profile when it distinguishes a previously indistinguishable
pair. For every rule track a failing witness, a compatible control,
unavailable evidence, false negatives and false positives. Keep the
cross-target probes outside the per-PR matrix until this yields a small
reviewed set. A reduction proof must preserve all these observations
for the specified domain.

## Branch C1 — establish the independent inventory

Start with C11 to reuse the existing qualifier proofs. Next add C17 and
C23, then backfill C99 and C90 including a separate amendment profile
for C95. Record the mapping to `abiforge/model/config.py` explicitly,
including C89 mode for the original ANSI dialect. Keep GNU extensions
in their own overlay. A driver accepting `-std=c2x` establishes only
that it accepted the option.

1. Create a source manifest under `research/standard-space/c/`. Pin document
   number, edition, corrigenda, retrieval location, digest and permitted
   redistribution. Candidate WG14 sources include N1256, N1570, N2176 and
   N3096. Review differences against the corresponding published ISO/IEC
   9899 editions before promoting draft coverage. If an edition lacks an
   accessible source, label it unindexed. Store identifiers and references
   when the text cannot be redistributed.
2. Index syntax alternatives, optional and repeated components and
   preprocessing productions. Check the syntax summary against the
   normative clauses. Independently index constraints, semantics and
   translation rules by clause, paragraph and local rule ID. Include
   conformance, execution environments, standard headers, conditional
   features and applicable normative annexes. Preserve clauses without
   syntax productions. Track split, merged, removed and new rules across
   editions.
3. For each rule record the affected consumer operations, applicability
   predicate, implementation choices and a reasoned disposition. Separate
   mandatory diagnostics, implementation-defined behavior, unspecified
   outcomes, undefined behavior and extensions. A previously valid client
   losing a precondition can be a contract break. Never treat a result
   from executing undefined behavior as its oracle.

**Acceptance.** A second reviewer reconciles clause and production IDs
against the pinned source, including exclusions. An offline test detects
missing alternatives, duplicate IDs, stale digests and unreviewed edition
deltas. Removing a generator leaves the denominator unchanged. A missing
source blocks an edition percentage. Publish a review backlog for all
undecided rules, including library or environment clauses outside the
first public-header profile.

## Branch C2 — connect rules to executable witnesses

After C1 fixes IDs, add a many-to-many mapping from rules to directed
edits, client operations, mechanisms and existing family/variant IDs.
Keep the single primary ABI group per family checked by
`abiforge/run/c_abi_l2_receipts.py`. One receipt can support several
rules only when its recorded observations distinguish each of them.
Start with `abiforge/model/client_contracts.py`, the formal C11 clients
and the array parameter, VLA and C23 declarator families.

For each profile run the unchanged source against both releases and
record the old object's binding and execution separately when applicable.
Capture both compile commands, resolved dialect and feature macros,
target, frontend, artifact digests and evidence actually obtained.
Compare GCC and Clang diagnostics separately from exit status. A required
diagnostic can accompany successful compilation. Distinguish a warning
promoted by policy from a change in language constraints.

| Pilot edit | Independent observation | Required control |
|---|---|---|
| Add pointee `const` to a parameter | Compare direct call legality and typed callback assignment | Top-level qualifier on the pointer parameter |
| Change the outer bound of an ordinary array parameter | Check the adjusted function type | Change an inner extent and isolate `static` minimum bounds |
| Change a public macro while keeping exports stable | Preprocess and check the client's constant expression | Different expansion with the same value |
| Switch ISO and GNU inline semantics | Inspect the emitted definition and frozen import | Hold the effective mode fixed with reordered switches |
| Move a field through nesting or packing | Measure offset and stride independently of the checker | Equal total size with a moved field and unchanged sibling |
| Migrate a non-prototype declaration across C17 and C23 | Check calls with arguments in both modes | Explicit `(void)` prototype and an extension-only run |

**Acceptance.** Each imported witness names its actual edition and
consumer language. Reject stale or wrong-target receipts. Keep baseline
failure, unavailable tools, disagreement, missing evidence and untested
interactions visible. Validate finding attribution and exact old/new
facts where observable. Keep foreign-client evidence linked to the same
binary mechanism without crediting C source coverage.

## Branch C3 — prove and challenge reductions

Start alongside C2 with the declarations in `AbiLean.LanguageScenarios`.
Prove which substitutions preserve direct calls and callback compatibility.
Extend to adjusted array parameters under explicit exclusions for VLA
evaluation and minimum-bound contracts. For nested objects state which
offset, stride and alignment facts survive embedding. Use the
[space reduction criteria](abiforge-space-reduction-research.md) for
each projection. A proof for addresses alone leaves by-value transport,
object bounds and instruction-level accesses open.

**Acceptance.** Select representatives before reading compiler outcomes.
Check the theorem, then compare full and selected schedules on a bounded
independent reference. Challenge the selection with deeper nesting,
qualifier loss, truncation of large extents and a deliberately ignored
inner bound. A lost discrepancy blocks pruning of checker tests. Record
a counterexample and refine the projection. Keep full controls for
unproved contexts and distinguish a sufficient schedule from one with
a checked lower bound.

## Integration gate

For each edition and profile report syntax alternatives accounted for,
reviewed semantic rules, applicable obligations with executable witnesses,
observed results, proved reductions and checker matches separately.
Report interactions with explicit bounds, beginning with dialect ×
prototype, inline × linkage and packing × by-value transport. Keep
unknown combinations in the backlog. Removing a rule, substituting an
unrelated frontend receipt or losing a negative control must fail the
corresponding audit. No aggregate across editions or target ABIs can
establish completeness for an unexamined profile.
