# ADR-095: A Header-Derived Layout Without Build-Flag Evidence Cannot Back a Padding-Dependent Compatible Verdict

**Date:** 2026-11-21
**Status:** Accepted (2026-11-21) — implemented; amended 2026-12-14 (D5), 2026-12-20 (D6) and 2026-12-27 (D7, D8). New risk kind `LAYOUT_BUILD_CONFIG_UNVERIFIED` (`compare/layout_build_config.py`), abiforge expectation rule `flag_invisible_layout` (`abiforge/model/expect.py`). Plan [abicheck-abiforge-completeness](../plans/abicheck-abiforge-completeness.md) §11.2, WS-2 A3.

Governed by: [ADR-028](028-source-build-evidence-pack.md) / [ADR-063](063-one-semantic-pipeline.md) (weaker evidence narrows conclusions), [ADR-064](064-canonical-gate-algorithm-and-exit-decision.md) (exit decision), [ADR-090](090-unresolved-surface-is-not-a-clean-verdict.md) (a clean claim needs type-level evidence), [ADR-093](093-declared-change-kind-relations-and-observability.md) (`observable_at`).

## Context

The primary Linux configuration is a stripped `.so` plus public headers (`{B,H}`, L2). Its record and enum layout comes from parsing the headers under the *default* layout configuration of the target. Some compile switches change layout without anything in the header saying so: `-fpack-struct=N`, `-fshort-enums`, `-mms-bitfields`, `-malign-double`. A stripped binary records none of them (no DWARF, no `DW_AT_producer`, no build data).

The stripped nightly lane (plan §11.2, WS-2 A3) showed the consequence. Built with `-fpack-struct=1`, `struct FC { int a; char b; }` grows to `{ int a; char b; char c; }`: the binary's `sizeof` goes 5 -> 6, a real break, but the header layout keeps 3 bytes of tail padding, so `c` reads as `TYPE_FIELD_ADDED_COMPATIBLE`, verdict `COMPATIBLE`, exit 0. The same holds for a field inserted into an interior hole, and for an enumerator that pushes a `-fshort-enums` enum from 1 to 2 bytes. Those are false-clean answers. `LAYOUT_UNVERIFIABLE` does not cover them: it fires only when layout evidence exists on one side.

## Decision

**D1. The class is "a compatible layout conclusion that holds only because of padding or enum width".** Most `{B,H}` layout conclusions do not depend on the unseen flags: a size change, an offset change, a removed field or a changed type reads as a break under any of them. The original two conclusions are *made true by* the default layout and false under a layout flag:

- a record (not a union) gained a named field and its header size is unchanged, so the field sits in padding that `-fpack-struct` removes;
- an enum with no fixed underlying type (not scoped, `int`/`unsigned int` underlying) has a value range whose `-fshort-enums` width (1, 2 or 4 bytes) changed while its header size is unchanged.

**D2. Trigger only on missing build-flag evidence, on both sides.** The signal fires when both snapshots read their layout from headers (`from_headers`), neither carries DWARF or other debug layout evidence (`debug_info_evidence(...).any`), neither was parsed with a build context (`parsed_with_build_context`, compile database), and neither header parse received a layout switch (`ast_compile_args` names none of `LAYOUT_FLAG_PREFIXES`). If any of these holds, the layout is not merely assumed and the existing detectors decide.

**D3. The signal is a finding, `LAYOUT_BUILD_CONFIG_UNVERIFIED`, with default verdict `COMPATIBLE_WITH_RISK`.** It names the record or enum and the reason. The pair cannot read as a clean `COMPATIBLE`. It is a `RISK_KINDS` member, so the exit code stays 0 under the default gate and it appears in every report format, as every risk finding does. Users who need a hard gate already have `--severity-risk error` / policy reclassification.

**D4. The ground truth follows the evidence.** In abiforge, a stripped `{B,H}` cell without build data or sources whose edit is benign under the default layout but a break under a layout flag owes, at the flagged build, the reduced-assurance kind (or the break itself, where the header parse did see the flag) and at least `COMPATIBLE_WITH_RISK`, judged `evidence-limited`, not `agree`. The same edit's unflagged builds may read `COMPATIBLE_WITH_RISK` (the ceiling rises one step, never to a break).

**D5 (amendment, 2026-12-14). The mirror case is ground truth, not a false positive.** An edit that is benign under a layout flag but a break under the default layout (`record_became_packed` on a `-fpack-struct=1` build, `union_member_raises_alignment`, `enum_underlying_narrow` under `-fshort-enums`) reads as that break from a stripped `{B,H}` header parse, which sees the default layout. The headers cannot tell which build they describe, as in D4, so at the flagged build `flag_invisible_layout` lifts the benign ceiling (the default-layout break is an admissible answer) and keeps the benign floor. With DWARF, build data or sources the flag is recorded and the ceiling stands. The previous position — tracking these as false positives in `abiforge/known.py` — required growing a no-growth inventory for an answer abicheck cannot improve without the build flags.

**D6 (amendment, 2026-12-20). Corroborate an unchanged public layout with paired access offsets.** A public record can reach the ABI only by pointer. Its size is absent from the dynamic symbol table. Under D2, compare a direct 32-bit read by the same exported C-linkage getter on both sides of a Linux x86-64 comparison. Require a unique public record identity, a single pointer parameter, matching field and return ABI, and matching natural layouts reconstructed from the header facts. Report D3 only if one read starts at the field and the other starts in its preceding padding at an offset predicted by packing to one or two bytes. Preserve the observed function, field, and offsets. Changing which declared member a getter reads does not meet this test.

The optional binary section fact `abicheck.elf_rdi_load32_offsets` (ADR-062 D19) stores the byte displacement by unique unversioned strong function export. The producer accepts a complete load from RDI into EAX followed by a return, optionally preceded by ENDBR64. It never runs the input. A standalone displacement describes the implementation. Neither the instruction nor the pairing establishes the source expression, the compiler flag or a definite ABI break. An older snapshot, opaque handle, unsupported instruction sequence or ambiguous binding provides no such evidence. These limitations keep the rule narrower than the set of possible packing changes.

**D7 (amendment, 2026-12-27). A layout behind a macro is measured under both settings.** D1 to D6 cover flags that the header does not mention. A header can also test a macro that only the build knows (`__AVX512F__`, a feature macro). When a snapshot has no build context, the dump finds the macros that guard a public record's fields or alignment, at most eight, and has clang measure the size and alignment of each such record with the macro the other way round. The values are stored in the free-form `conditional_fields` of the snapshot, so the schema stays.

- The other-setting layout changed between the versions, and the parsed layout does not show it: `LAYOUT_BUILD_CONFIG_UNVERIFIED`, a risk as in D3. The library may be built either way.
- It did not change: no finding. The report still warns, and gives both sizes.
- With build data the macro is known, so nothing is guessed. The dump then measures the record once for each set of options that the sources use. A type that starts to have several layouts, or whose layout changes under the options of some sources only, is `LAYOUT_BUILD_CONFIG_UNVERIFIED` as well. It is not `ODR_TYPE_VARIANT`: a compile database does not say which of its sources are in the library. Sources with a `main` are left out. A conflict that both versions have is a warning.
- Sizes, alignments and member offsets are compared across the sources. When the headers test a macro that only some sources define, an extraction limitation says that other declarations (virtual functions, bit-fields, parameter types) were not.
- The headers are read with the options of the least capable processor, so that a new kernel for a better one does not change the parse.

The snapshot also records that the headers were scanned, which project headers could not be found, and for which records a macro changed nothing. Only with that record does "no measurement" mean "one layout". A snapshot without it, from an earlier release, causes no finding.

**D8 (amendment, 2026-12-27). Two more switches that the evidence does not record.** A stripped 32-bit library without build data has its headers read for the host. An added function that takes `size_t` then has a name the library does not export, so the ceiling of such an addition rises one step, to `COMPATIBLE_WITH_RISK`. Clang writes no switches into its DWARF. A `-fpack-struct` record whose layout equals the unpacked one reads there as one of natural alignment, so as in D5 the default-layout break is an admissible answer. GCC's DWARF records the switch, and there the ceiling stands.

## Alternatives considered

- **Degrade every `{B,H}` layout conclusion** (ADR-090 style, exit 1). Rejected: every ordinary L2 run would lose its clean verdict, for edits whose answer the flags cannot change.
- **Binary-side corroboration only** (`st_size` of exported objects against the header `sizeof`). Sound when it fires, but it needs an exported object of the affected type; the nightly's false-clean cells have none (`int fc_use(FC*)`). Kept as a future strengthening: a disagreement there is direct evidence and could escalate to a break.
- **A user-declared flag** (`--layout-flag`). Already expressible: passing `-fpack-struct=1` through the header compile options makes the header layout correct, and D2 then silences this signal.
- **`UNCONFIRMED` / exit 1.** Rejected for now: `COMPATIBLE_WITH_RISK` already stops a clean claim and keeps exit 0 for a library that is in fact built with default flags, which is the common case.

## Consequences

- A stripped `{B,H}` compare that adds a field into padding, or widens an unfixed enum's short-enum range, now reads `COMPATIBLE_WITH_RISK` with a finding naming the assumption, instead of `COMPATIBLE`. Exit code unchanged (0).
- The `GAP_FLAG_INVISIBLE_LAYOUT` false-clean entries (`field_added_in_tail_padding`, `field_inserted_in_padding`, `enum_append_wide_value`) leave `abiforge/known.py`.
- Not covered: the wrong-kind cells (`field_removed_without_shrink`, `array_grown_into_padding`, already `BREAKING`). Those are wrong details, not false-clean, and stay in `known.py` and `known-gaps.md`. (The `-fshort-enums` over-strong verdict on `enum_underlying_narrow` left `known.py` with D5.)
- An edit into padding of a record that is never built with a layout flag now carries one risk finding. That is the trade-off: the header alone cannot tell the two builds apart.
