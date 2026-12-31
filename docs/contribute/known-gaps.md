---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# Known gaps — acknowledged remaining work

This page lists the gaps that are still open, the fix attempts that were
tried and should not be repeated, and the deliberate limitations that look
like bugs but are not. Per `AGENTS.md`'s "Fix the cause, not the instance"
principle, **read the entry for an area before re-attempting a fix there**:
several entries record a heuristic or a narrow patch that looked like the
obvious fix, was reviewed, and was reverted.

Closed entries, and entries whose defect lived only in deleted code (the
`scan` family removed by ADR-068 Phase 6), are kept for history in
[Known gaps — closed and moot](archive/known-gaps-closed.md). Look there
before re-reporting a gap that is no longer listed here.

## How to read this page

Every entry was re-verified against the code on 2026-10-09 at `456989f`,
and each one opens with a status line:

| Status | Meaning |
|---|---|
| OPEN | The gap is present as described. |
| PARTIAL | Part of the entry is fixed; the status line names what remains. |
| NEGATIVE_RESULT | An approach measured or reviewed as not helping. Do not re-attempt it. |
| NARROWED | The gap's reach was cut down; the status line names the residual. |
| POLICY_NOTE | A deliberate ruling or scope limit, not a defect. |

The status line overrides older wording in the entry body. When you fix a
gap, move its entry to the archive page with a CLOSED status line rather
than striking it through here.

### Canaries

Every OPEN, PARTIAL or NARROWED entry is linked to a **canary**: a test
marked `@pytest.mark.known_gap_canary` that asserts the gap's *current*
answer (for example, case98 reads `NO_CHANGE` with `partial`
assurance at debug-headers depth on both header backends). The entry names it on its own line inside the entry,
`<!-- canary: tests/test_x.py::test_name -->` (one or more), or carries one
reasoned exemption, `<!-- no-canary: needs MSVC cl.exe and a PDB -->`, when
no canary is cheap. A canary fails when the gap closes *or* widens. When
yours fails because you fixed the gap, move the entry to the archive, turn
the canary into a regression test of the correct answer (drop the marker),
and remove the entry's `canary:` line; never re-pin the new answer as the
gap. The `known-gap-canaries` check (`scripts/known_gap_canaries.py`, run by
`check_ai_readiness.py`) fails an unlinked open entry, a missing, unmarked,
skipped or non-strict-xfail canary, a marked test no entry names, and any
CLOSED or FIXED entry left on this page. When you re-check an entry, update its
status line's date and commit.

## Page layout

Each open entry below has its status line, a risk tag and a short summary; the full write-up, with the history of what was tried, is one file per entry under `docs/contribute/known-gaps/`. Index rows are ranked: the Priority list, then `false-clean` (a run can read cleaner than its evidence), `false-positive` (a finding or failure that is not real), `perf`, and `hygiene` (tests, tooling, schema or code-ownership debt). `route-divergence` marks two equivalent routes (CLI, typed API, package) that report different findings for one input without a cleaner verdict. When you fix, re-check or add an entry, edit its write-up and keep the index row's status line in sync.

## Priority

Open correctness gaps, in the order of the maintainer ruling of 2026-10-01 (closed items from that ruling are in the archive):

Next, unranked (the `--no-baseline` one-sided-detector gap, the target-platform gap and the untagged `dependency_scope` gap were closed on 2026-10-10, the informational-outcome strict-gate gap on 2026-10-12, and the ELF-only `build_mode` capture gap on 2026-10-14; see the archive). Each of these can let a run read as cleaner or more comparable than its evidence supports:

### Scalar and release `compare` still fold the exit code in two places (2026-10-07)

**Status (2026-11-01): PARTIAL, one cell family awaiting a ruling.** Both ladders (`resolve_compare_exit_decision_with_abort_axes`, scalar; `resolve_release_exit_decision`, release) now delegate dominant-axis precedence to one rank table, `policy/exit_rank.py::COMPARE_EXIT_RANK`, tested on its own (`tests/test_exit_rank_table.py`). All 512 N=1 cells were enumerated; the ladders agree field for field except the 128 cells where a budget overflow (5) decides the scalar exit and the evidence contract does not fire: the release ladder has no budget input. That family is pinned by `tests/test_exit_precedence_matrix.py::TestOneMemberCellDiff` and awaits a maintainer ruling under ADR-064 before the scalar path can call the release ladder directly.  
`hygiene` — Scalar and release `compare` still have two ladder entry points; they share one rank table, and at N=1 differ only on the budget-overflow axis the release ladder cannot express. [Full write-up](known-gaps/scalar-and-release-compare-still-fold-the-exit-code-in-two.md)
<!-- canary: tests/test_exit_precedence_matrix.py::TestOneMemberCellDiff::test_cell -->

## Open and partially open gaps

#### Clang header and source evidence misses GCC 14's inherited immovable stack argument

**Status: OPEN.** On x86-64, GCC 14 passes the fixture's immovable derived
record on the stack. Clang 19 uses an invisible reference. Replacing a
nontrivial move constructor with a deleted one changes GCC transport,
while Clang L2 and L4/L5 report the source deletion without a call-transport
finding. [Full write-up](known-gaps/gcc-inherited-immovable-argument.md)
<!-- canary: tests/test_sysv_cxx_deleted_moves.py::test_cxx_frozen_deleted_moves_at_l2 -->

#### Local RTTI can leave an old client's failed cross-cast graded as a source break

**Status: OPEN.** At L2 a public-to-private direct base change on a
polymorphic class with local RTTI reports `base_class_access_narrowed` and
exits with `API_BREAK`. An already-linked client can lose a successful
`dynamic_cast` with unchanged exports. Exported RTTI descriptors expose
the access bits to the ELF detector and give a breaking verdict on the
paired witness. [Full write-up](known-gaps/local-rtti-cross-cast-graded-as-source-break.md)
<!-- canary: tests/test_sysv_cxx_casts.py::test_l2_and_frozen_client_on_cross_casts -->

#### Debug information alone misses some class facts

**Status (2026-12-25): OPEN.** GCC describes a class whose vtable a library does not emit only by a declaration, and DWARF does not record that a class is `final`.
`false-clean` — without headers, an override of a second base's virtual that adds a slot to such a class is not reported, and a virtual appended to a `final` class stays `BREAKING`. [Full write-up](known-gaps/debug-information-alone-misses-some-class-facts.md)
<!-- canary: tests/test_reach_layout_lanes.py::test_a_lane_without_the_evidence_differs -->

#### A changed deduced result of an `extern template` instance is graded as a changed body (2026-12-25)

**Status (2026-12-25): OPEN, narrow.** `extern template struct A<int>;` stays, and the body of its member `auto get()` returns `double` where it returned `int`. An old client reads the wrong register. The finding is `template_body_changed`, a risk. Clang deduces the result of an instance only when something uses it, its symbol does not state it, and CastXML lists no such instance, so neither header reader has the two types. Closing it needs a probe that asks the compiler for the type of a call on each instance the headers declare `extern`. Owner: `extract/headers/clang/template_instances.py`.
<!-- canary: tests/test_template_use_variants_integration.py::test_canary_a_deduced_result_of_an_extern_instance -->

`false-clean` — the finding is there, and its grade does not say that the old program fails.

### Parser inputs: corrupt input reads as empty or escapes as an untyped exception

Found by the parser fuzz oracle in `tests/test_parser_fuzz_oracle.py`
(`tests/_parser_fuzz_oracle.py` holds the oracle: a corrupted input must raise
an allowed type, record an explicit `partial`/`failed` export read (or, for a
debug-info reader, a debug-info read failure), or read as non-empty; a truncated input must lose no fact without such a record; and no
parse may raise another type or run past its time budget). Each entry below is
one way the oracle fails. How strict the tests are: a fuzz test for a parser
with an entry here is marked xfail only when *every* violation it finds matches
that entry's message pattern (`KnownGap.pattern` in the test module); any other
violation fails the test, and a run that finds none passes. The fast lane uses
a fixed Hypothesis seed and may or may not reach a gap; the `slow` lane
reaches each one. The canary named under each entry asserts the gapped answer
deterministically and fails when the gap closes.

The PE, Mach-O, DWARF and storage-v2 entries were closed on 2026-11-13 (see
the archive); the CLI-level matrix over the same inputs is
`tests/test_corrupt_input_matrix.py`.

#### A corrupted DWARF attribute that still decodes reads as its new value (2026-11-13)
**Status (2026-12-24): NARROWED.** A unit whose entries end before the unit does, and a reference that names no entry of its own unit, now refuse the dump (`extract/debug_section_presence.py`, `extract/dwarf_refs.py`). What is left has no trace in the file: one byte of an abbreviation or of a value changed into another valid one, such as a different `DW_AT_byte_size`, is read as written. DWARF carries no checksum. `extract/dwarf_decl_file.py` also drops a declaration file whose line program is unreadable, with nothing recorded.
<!-- no-canary: a changed byte that decodes to another valid value is not distinguishable from a producer that wrote it -->

#### A clang AST node of the wrong JSON type leaks `TypeError`/`AttributeError` instead of `MalformedClangAstError` (2026-11-08)
**Status (2026-11-08): OPEN.** `_ClangAstParser` (`abicheck/dumper_clang.py`) refuses a wrong-typed `inner` with `MalformedClangAstError`, but a wrong-typed scalar field does not get the same treatment: an object- or list-valued `kind` raises `TypeError: unhashable type`, a non-string `mangledName` or record `name` raises `AttributeError` (`.startswith`/`.strip`), and a non-object `type` raises `TypeError`. A tree with no `inner`, or `inner: null`, is a valid empty translation unit (`ast_inner` documents `null` as absent) and is not part of this gap. Owner: `abicheck/dumper_clang.py`, `abicheck/extract/headers/clang/ast_inner.py` (the shape validation the readers share).
<!-- canary: tests/test_parser_fuzz_oracle.py::test_clang_ast_object_valued_kind_leaks_typeerror -->

#### Parsers not yet fuzzed (2026-11-08)
**Status (2026-11-08): OPEN.** `parse_btf_metadata`, `parse_ctf_metadata` and `parse_sycl_metadata` are discovered by `tests/test_parser_fuzz_enrollment.py` but listed in `NOT_ENROLLED` (`tests/_parser_fuzz_oracle.py`): each needs a seed the default lane cannot build (pahole/BPF, gcc `-gctf` with libctf, a SYCL plugin). Their corrupt-input behaviour is unmeasured. Owner: `tests/_parser_fuzz_oracle.py`.
<!-- no-canary: the gap is an absence of tests, not a parser answer to pin; tests/test_parser_fuzz_enrollment.py keeps the NOT_ENROLLED list honest and fails on an unlisted new parser -->

### Opaque-handle size lowering depends on the header frontend (2026-11-11)

**Status (2026-11-11): OPEN, narrow.** The case62 rule (`diff_filtering._filter_opaque_size_changes`) lowers a size-only growth of a record the public API reaches only through pointers. castxml records implicit special members (`Cache(const Cache&)`), which the usage index reads as a by-value use, so castxml keeps `type_size_changed`; clang records none, so the same headers on clang lower it. When the growth also changes alignment the break still gates on both; when it changes only the size (an `int` field, or `long` on LLP64) castxml reports exit 4 and clang exit 0. Closing it needs the usage index to ignore compiler-generated members (or count them on both frontends) -- a policy decision, not an extraction fix. `tests/test_contract_type_identities_integration.py` grows its fixture by `long long` so it tests identity, not this rule. Owner: `diff_filtering.py` / `policy/`.

<!-- canary: tests/test_contract_type_identities_integration.py::test_canary_opaque_handle_size_lowering_depends_on_frontend -->

### Option vocabulary (ADR-091 follow-ups)

The option-vocabulary migration is complete (ADR-091, Accepted and
implemented). Its follow-ups were closed on 2026-10-31 (see the archive):
the `--debug-info` and `deps.*` config homes were added, `--sources` stays a
flag only, by design, and a directory/package `compare` now applies the
dependency walk and debug roots to every member. No open gap remains.

### Stripped {B,H} evidence

#### A stripped 32-bit library is read with 64-bit headers (2026-12-27)

**Status (2026-12-27): OPEN.** The ELF class of a library says that it is a 32-bit one, but the header parse gets no `-m32` unless the user or the build data gives it. `size_t` is then another type, so an added `operator new(size_t)` reads as `_ZN6SpNodenwEm`, which the library (`…nwEj`) does not export: `public_not_exported`, `COMPATIBLE_WITH_RISK` instead of `COMPATIBLE`. The addition is never a break. With `-m32` in the compile options the answer is right. Adding the option from the ELF class alone needs the 32-bit system headers, which most hosts lack, so the parse would fail where it now gives an answer. ADR-095 D8 makes the risk an admissible answer in abiforge (`width_invisible_names`). Owner: `extract/header_ast_fields.py`, `abiforge/model/expect.py`.

<!-- no-canary: pinned by tests/test_edit_corpus_feasibility.py::test_only_a_stripped_32_bit_header_may_misname_an_added_function and the nightly cell of class_allocator_added -->

#### A config-level layout flag a public header cannot carry: stripped {B,H} reads the layout without it (reduced-assurance signal pending the WS-2 ADR, plan §11.2) (2026-11-17)

**Status (2026-11-21): OPEN, narrowed by [ADR-095](adr/095-header-layout-without-build-flag-evidence.md).** A library built with `-fpack-struct=1`, `-fshort-enums` or another layout flag the public header does not carry is audited at stripped `{B,H}` with the header dump taken without that flag, so the dump's layout disagrees with the binary. The false-clean half is closed: when no side has DWARF, build data or a layout switch in the header parse, a field absorbed by padding or an unfixed enum whose short-enum width changed emits `LAYOUT_BUILD_CONFIG_UNVERIFIED` (`COMPATIBLE_WITH_RISK`), and abiforge's `flag_invisible_layout` owes exactly that (`field_added_in_tail_padding`, `field_inserted_in_padding`, `enum_append_wide_value` left `known.py`). What remains: wrong detail on edits that already read `BREAKING` (`field_removed_without_shrink`, `array_grown_into_padding`: no offset or size change at pack 1) (on every header backend). The mirror case — an edit benign under the flag but a break under the default layout the header parse reads (`enum_underlying_narrow`, `record_became_packed`, `union_member_raises_alignment`) — is closed as ground truth by ADR-095 D5: the header's default-layout break is an admissible answer, not a false positive. Closing those needs binary-side layout evidence (an exported object's `st_size` against the header `sizeof`, ADR-095 alternatives) or the build flags themselves. Owner: `compare/layout_build_config.py`, `abiforge/model/expect.py`, plan §11.2 WS-2 (A3).

<!-- no-canary: pinned by the stripped nightly's strict-xfail entries in abiforge/known.py, which fail once the answer changes -->

#### A layout behind an ISA or feature macro reads as unchanged without build data (2026-12-26)

**Status: OPEN.** A public header with `#ifdef __AVX512F__` or `#ifdef WIDE_ID` around a field or an alignment gives both sides of a `{B,H}` comparison the same layout, because both are parsed with the parser's default macros. A stripped library built with `-xCORE-AVX512` against one built without it is then `NO_CHANGE`. When nothing states the macro, the report names the record, the macro and the record's size with and without it: a warning, and no change of the verdict or the exit code. If the layout under the other setting changed between the two versions, the finding is `LAYOUT_BUILD_CONFIG_UNVERIFIED` (ADR-095 D7), a risk. With `compile_commands.json` the same pair is `BREAKING`. The value itself is not in a stripped library, so only build data or a compiler option can close this. The scan is textual. It follows an `#include` of a project header that it can find, and makes no finding when one is missing. At most eight macros are measured, and a macro whose default in the header is not an integer is not. The generator witness is `abiforge/BUILD_OPTIONS.md`. Owner: `extract/headers/guarded_layouts.py`, `compare/guarded_layouts.py`.

<!-- no-canary: abiforge/run/build_options.py records the answer without build data for every scheduled build -->

#### `_OPENMP` flips when one source of an all-OpenMP library is built without it (2026-12-26)

**Status: OPEN, narrower.** A header that tests `_OPENMP` is parsed with it only when every source that includes the header uses OpenMP. Adding the first source without OpenMP turns the macro off for the whole parse, and a type that depends on it reads as changed. The dump measures the type under the options of each source and warns that they disagree, but the change between the two versions is still reported. Closing this needs a parse per context. Owner: `buildsource/per_file_options.py`.

<!-- no-canary: tests/test_build_option_spellings.py pins the warning -->

#### The sources of one library are compared by layout only (2026-12-27)

**Status: OPEN.** When the sources behind a public header were built with different options, the header is read once. Record sizes, alignments and member offsets are measured for the options of every source. A type or function that exists only under the options of other sources, a virtual function, a bit-field width or a parameter typedef that depends on them is not compared, also between two versions. The dump records an extraction limitation that names the macros. Closing this needs a parse per context, as above. Owner: `extract/headers/guarded_layouts.py`.

<!-- no-canary: tests/test_measured_layouts.py pins the limitation -->

#### Clang reads a few AArch64 macros differently from the GCC that built the library (2026-12-27)

**Status: OPEN.** Clang defines `__ARM_FEATURE_AES` for `-mcpu=neoverse-n1` and drops `__ARM_FEATURE_UNALIGNED` under `-mstrict-align`; GCC does neither. A public layout behind such a macro is wrong when the clang backend reads the header of a GCC build. CastXML takes the macros from GCC and is right, and it is the default. A fix gives the clang parse GCC's own macro values. Owner: `extract/headers/clang/abi_target.py`.

<!-- no-canary: abiforge/model/target_options.py lists both macros in clang_adds, and the campaign fails once the answer changes -->

#### Headers of a `cl`-style compile database are not parsed (2026-12-26)

**Status: OPEN.** For a unit compiled by `cl`, `clang-cl` or `icx-cl`, the derived context starts with `--driver-mode=cl`, and both header backends then add GNU options (`-x c++`, `-MF`, `-isystem`) that the CL driver rejects. The dump warns, falls back to the export table and the comparison is `UNCONFIRMED`. The options themselves (`/QxCORE-AVX512`, `/guard:cf`, ...) are compared from the build data. A fix renders the whole command in one dialect: either CL spellings for every added option, or the unit's CL options translated to GNU for a GNU-mode parse. Owner: `extract/headers/clang_header_argv.py`, `extract/castxml_compiler_emulation.py`.

<!-- no-canary: needs a CL driver; the fallback warning and the UNCONFIRMED verdict are the visible state -->

### Report and detector coverage

#### An exported instantiation of a `detail::` base of a public class template is out of contract (2026-12-09)

**Status (2026-12-11): PARTIAL.** Clang and CastXML use the compiler witness for the exact accessible members of a selected public base with Itanium mangling, with or without a member alias naming the base (ADR-049, 2026-12-11 amendment). Both report the default-specialization retype as breaking, matching the frozen consumer. Coverage still depends on the compiler being able to instantiate a supported default specialization and selecting it within the bounded probe. Both frontends can place internal exports reached from public inline bodies. CastXML relies on its Clang AST join and reports `inline-reach-not-collected` when that evidence is unavailable. Owner: `policy/public_template_instantiations.py`, `extract/headers/clang/template_base_probe.py`. [Full write-up](known-gaps/an-internal-namespace-base-of-a-public-class-template-is-out-of-contract.md)
<!-- no-canary: tests/test_internal_namespace_template_base_gap_integration.py verifies the witnessed default specialization on both frontends -->


#### castxml records no `volatile` qualifier on a member function (2026-11-08)

**Status (2026-11-08): OPEN.** `int touch() volatile;` mangles as `_ZNV...` and DWARF (generation 45) records `is_volatile=True`, but the castxml header lane records `is_volatile=False`, so a dropped or added `volatile` on a method is seen only through the mangled-name change (`func_removed` + `func_added`), not `func_cv_changed`. Owner: `extract/headers/castxml/functions.py`.
<!-- no-canary: needs castxml; tests/test_dwarf_member_functions.py compares the castxml lane on const/static/virtual only for this reason -->

#### Clang cannot complete a template-id whose omitted default is not an integer (2026-11-09)

**Status (2026-12-25): NARROWED.** `extract/headers/clang/completed_template_ids.py` completes a written `V<float>` to `V<float, 4>`, the specialization its integer or `bool` default names, so a changed default is compared at every function, variable and field slot. A default of an enum, pointer or dependent type has no spelling in clang's AST JSON (a bare number, or nothing), and a default spelled through a constant is left unresolved when the header also names a second specialization with the same leading arguments. A class-type default is elided from the record's own name (`Bx<int>`), which other lookups join on, so a changed tag class that leaves the layout alone (`class A = a1` -> `a2`, empty and unused) is not followed either; one that changes the layout is, through the record. Then a kept parameter spelling stays `func_removed` + `func_added` (verdict right, kind wrong), and a kept return spelling reports only `template_param_default_changed`. The castxml backend resolves all of them. `wrong-kind` and, for a return slot, `under-called` on clang. Owner: `extract/headers/clang/`.
<!-- canary: tests/test_header_param_change_pairing_integration.py::test_clang_leaves_an_enum_default_unresolved -->

#### With castxml a private nested class of an uninstantiated template is not compared (2026-12-25)

**Status (2026-12-25): OPEN.** CastXML writes no record for `template <class T> struct Box { ... private: struct In { T a; }; In i; };` when nothing in the headers instantiates `Box`. The pattern rows both backends share (`extract/headers/clang/template_head_rows.py`) cover public nested classes only, so a field added to `In`, which grows every `Box<T>` a caller instantiates, reads `NO_CHANGE` with castxml; clang reports it from its own pattern record. Closing it needs a layout-only row: a caller cannot name `In`, so its removal or its members' names are not findings. `false-clean` on castxml. Owner: `extract/headers/clang/`, `compare/template_class_patterns.py`.
<!-- canary: tests/test_template_contract_integration.py::test_castxml_misses_a_private_nested_class_of_a_pattern -->

#### The typed `compare()` route omits `exported_not_public` that the CLI reports for the same catalog case (2026-11-08)

**Status (2026-11-08): OPEN.** Found by the typed-API route check in `tests/test_invariant_oracles_catalog.py`.
[Full write-up](known-gaps/the-typed-compare-route-omits-exported-not-public-that-the-cli-reports-for-the-same-catalog-case.md)
`route-divergence` — the typed route reports a different kind set from the CLI for one catalog case (one hygiene finding missing). The verdict agrees, so no run reads cleaner than its evidence.
<!-- canary: tests/test_invariant_oracles_catalog.py::test_typed_api_omits_exported_not_public_on_case09 -->

#### Clang does not lay out a specialization with a template template argument (2026-12-24)

**Status (2026-12-24): OPEN, narrow.** Clang's AST JSON gives a template template argument no name, so `Q<D>` (`template <template <class> class C> struct Q`) has no spelling, and neither `extract/headers/clang/named_specializations.py` nor `clang/explicit_specialization_records.py` records it. A field added to `Q` is reported on the pattern (`type_field_added`), without the size and offset findings castxml gives for `Q<D>`. Closing it needs the argument from another source (a later clang names it, or the written type of the use). `wrong-kind` on clang. Owner: `extract/headers/clang/`.
<!-- canary: tests/test_castxml_specialization_completion.py::test_a_template_argument_specialization_is_not_laid_out_by_clang -->

#### The clang record-layout pass leaves unnameable records to DWARF (2026-11-04)

**Status (2026-12-25): PARTIAL.** Residuals of the closed clang-layout gap ([archive](archive/known-gaps-closed.md)). Since extractor generation 39 the built-in pass (`extract/headers/clang/record_layout_dump.py`) probes C headers too (as `struct N`, `union N` and a typedef name), sizes empty records, and gives unnamed member aggregates' fields their offsets; the catalog-wide castxml-oracle harness (`tests/test_family_f8_catalog_backend_parity.py`) pins every case. It still only lays out records a `sizeof` can name, so a private nested record or an unnamed record still depends on DWARF for its size and offsets. Under castxml, case85 reports `func_visibility_changed` plus `internal_template_leaks_via_public_api` where the catalog lists `func_removed`: `compare/template_instance_absence.py` reads an old instance as removed only when `explicit_instantiation_fact` proves the header spelled it (`extern template`), and castxml (0.7.0) cannot supply that fact — its `<Function>` element for an `extern template` instance, an explicit instantiation definition and an implicit instance carries the same attributes (name, context, mangled, and the primary template's `location`), and castxml rejects clang's `-ast-dump` action, so the instance reads as implicit and its export loss as `func_visibility_changed`. Closing it needs instantiation-kind evidence castxml does not emit (only an explicit specialization is distinguishable, by its own `location`). Owner: `extract/headers/castxml/` (upstream castxml).
<!-- canary: tests/test_known_gap_canaries_header_backends.py::test_castxml_case85_reports_visibility_change_not_removal -->

#### GCC DWARF cannot tell a missing alignment specifier from one spelled only on a definition (2026-11-09)

**Status (2026-11-10): PARTIAL.** GCC (13) splits a variable declared in a header and defined in a unit into a declaration DIE and a definition DIE linked by `DW_AT_specification`, and writes an alignment specifier spelled only on the definition (`extern int v;` / `int v __attribute__((aligned(64))) = 1;`, or `alignas(16) int A::x = 1;`) on neither; clang folds both into one DIE and keeps it. So a split DIE without `DW_AT_alignment` records its type's default only as a lower bound (`PARTIAL`, `extract/dwarf_variable_alignment.py`, extractor generation 51). That covers the common layout too: a header that spells no specifier on a variable its unit defines (the header-spelled side keeps its exact `DW_AT_alignment`). `compare/declaration_facts.alignment_changes` closes the bound above with the object's address alignment (an object aligned to A sits at a multiple of A; `compare/declared_alignment.placement_bits`), so a header specifier dropped or added reads `var_alignment_changed` whenever the address rules the other side's value out. Still open: when the linker happens to place the bound-only side at least as aligned as the other side's declaration (and always for a definition-only specifier, whose object the specifier itself keeps aligned), nothing is provable: no `var_alignment_changed`, and an address reduction is demoted with `address-alignment-with-unknown-declared-requirement` rather than keeping its RISK. Closing it needs the specifier from another source (the unit's preprocessed source at L4/L5). Owner: `extract/` (DWARF).
<!-- canary: tests/test_rebuild_toolchain_drift_integration.py::test_gcc_dwarf_loses_a_definition_only_alignas -->
`false-clean` — From a GCC-built DWARF snapshot, an exported object whose definition-only `alignas` is dropped reports the address reduction demoted to COMPATIBLE; a header specifier change is missed only when the new placement still satisfies both sides.

#### An i386 class that only crosses as a result reads as a convention change (2026-12-27)

**Status (2026-12-27): OPEN.** i386 System V returns every class through a hidden pointer, trivial for calls or not. `compare/trivial_copy_use.py` does not separate results from parameters, so `trivially_copyable_lost` stays BREAKING on i386 for a class that library functions and callbacks only return. On x86-64 the two forms do differ. Closing it needs the slot of every use, callback signatures included, instead of the text of the type. Owner: `compare/`.

`false-positive` — the report overstates a source-only risk on i386.
<!-- canary: tests/test_i386_value_parameters.py::test_an_i386_result_alone_reads_as_a_break -->

#### A retype between types of one representation is a risk although a client stops compiling (2026-12-27)

**Status (2026-12-27): OPEN.** `long` to `long long` on LP64 and `int` to `long` under `-m32` become `abi_equivalent_type_changed`, `COMPATIBLE_WITH_RISK`. No built client can tell the types apart, so the change is no ABI break. A source that names the type does not compile again: `const long *p = &k;` for a public constant, or `long (C::*f)() = &C::f;`. The finding covers fields and parameters too, where most sources convert silently. Closing it means a source-break grade for the slots whose type a client must match, which changes a default verdict. Owner: `policy/`.

`false-clean` — the report states the retype as a risk, not as a source break. The edit corpus leaves the two `int` to `long` edits of this kind out of its 32-bit cells (`int_and_long_differ` in `abiforge/model/config.py`).
<!-- canary: tests/test_same_representation_retype_gap.py::test_a_source_that_names_the_type_breaks_and_the_report_says_risk -->

#### `dumper.dump()` never runs the clang record-layout pass (2026-11-05)

**Status (2026-11-05): OPEN.** `attach_clang_layout` is called from `workflows/dump/native.py`, which the CLI and `abicheck.service.run_dump` reach; the legacy in-process `abicheck.dumper.dump()` does not call it, so a clang-frontend dump through it carries no record size or offset unless DWARF supplies one (observed on catalog case07/case09 with debug info stripped). The catalog harness dumps through `run_dump`. The in-tree callers of `dumper.dump()` are tests (`test_example_autodiscovery.py`, `test_depth_metamorphic_examples.py`), so a clang-frontend run of those reads less layout than the CLI would. Owner: `dumper.py` (route through the workflow, or retire it).
<!-- canary: tests/test_known_gap_canaries_header_backends.py::test_legacy_dumper_dump_leaves_a_clang_record_unsized -->

#### Catalog known-gap row case98 (`-std` floor) reads `NO_CHANGE` at debug-headers depth (2026-11-05)

**Status (2026-12-02): OPEN (narrowed to the remaining evidence gaps).** case98's truth (`COMPATIBLE_WITH_RISK` for a raised `-std=c++20` floor) needs L3 build evidence. At debug-headers depth it reads `NO_CHANGE` with `partial` assurance on both backends. case105 (a tightened C++20 concept) is fixed on Clang and through the CastXML Clang join. Two observed public concept tables now also support `concept_removed`, including through a successful CastXML Clang join after removal of the final concept in explicit C++20 and newer modes. Manifest merges preserve agreeing constraint tables across translation units. Open cases include conflicting translation-unit configurations, runs without a declared public header set, and unmatched template entries in the constraint table.
<!-- canary: tests/test_known_gap_canaries_header_backends.py::test_case98_standard_floor_reads_partial_no_change_at_debug_headers -->
`false-clean` (narrowed) — a raised `-std` floor reads `NO_CHANGE` at debug-headers depth. Owner: L3 build evidence (`buildsource/`).

#### The clang frontend's builtin-ABI probe links and runs a program, so a cross or linker-less dump records no builtin `type_abi_fact` (2026-11-05)

**Status (2026-11-05): OPEN.** `extract/builtin_abi.probe_builtin_abi` compiles, links and runs a `printf(sizeof, _Alignof)` program with the frontend's own driver. When the driver cannot link (no `ld` reachable: clang resolves it from `PATH`) or the host cannot run the target (a `--target=` cross dump, a Windows/Mach-O ABI target), the probe returns `None` and every builtin slot, and the whole `typedef_abi_facts` map, reads `NOT_COLLECTED`. Nothing is fabricated, so an ABI-equivalent retype simply stays a `type_field_type_changed`/`func_params_changed` instead of `abi_equivalent_type_changed`. Record layout, enums, typedefs and vtables are unaffected (the record-layout pass is compile-only). Pinned by `tests/test_default_install_fact_invariants.py::test_clang_builtin_abi_facts_are_marked_without_a_linker`. The fix is a compile-only probe (clang's `-fdump-record-layouts` over one wrapper record per builtin gives size and in-struct alignment for any target); not done here because it changes the measured alignment from `_Alignof` to member alignment on i386-like targets and needs its own oracle. Owner: `extract/builtin_abi.py`.

`false-positive` — an ABI-equivalent builtin retype stays a type change instead of `abi_equivalent_type_changed`; nothing is fabricated. [Full write-up](known-gaps/clang-builtin-abi-probe-needs-a-linker-and-a-runnable-target.md)
<!-- canary: tests/test_default_install_fact_invariants.py::test_clang_builtin_abi_facts_are_marked_without_a_linker -->

#### A few variants of an edit class are graded unlike their siblings (2026-12-27)

**Status (2026-12-27): OPEN.** The measurement of every written variant of the edit classes (`abiforge/model/api_variants/`) leaves 40 of 18,692 that gcc and clang decide one way and abicheck another. They have five causes, and `CAUSES` in `abiforge/variant_goal.py` names the classes and values of each: with CastXML, an enumeration or a character type that becomes the integer type of its representation (a break, a risk or nothing, by the slot); with Clang, a member of a class template that leaves the header while an explicit instantiation exports it (no finding), and a `char8_t` overload added to a class template (a break); a callback type and its typedef where a parameter leads to `nullptr_t` or a C vector (a break); with CastXML in an inline namespace, a private member function that goes and a deleted overload that gets a body (a source break, a risk).

`false-positive` and `false-negative`, by cause. `python -m abiforge.run.api_variants report` counts the open instances; `abiforge/receipts/api_variants/` holds each with the answer it got. Fixing one: measure its classes again and drop the entry from `CAUSES`.
<!-- canary: tests/test_api_variants.py::test_an_open_instance_is_still_graded_so -->

#### Clang leaves enum-typed parameter slots without a `type_abi_fact` that castxml records (2026-11-05)

**Status (2026-11-11): OPEN, narrowed.** For `handle_t make(Point, Color, Mode, count_t)` castxml records `type_abi_fact` PRESENT for the `Color`/`Mode` parameters; the clang frontend records `NOT_COLLECTED` for them (it records `count_t`, every plain builtin and, since extractor generation 55, the typedef'd `handle_t` return). The gap is marked, not empty, so it narrows the ABI-equivalence path rather than manufacturing a break. Found by the default-install invariant suite while comparing frontends; independent of optional tools (the same with every tool present). Cause not traced; `builtin_type_fact` is called on the desugared spelling, and has no enum underlying-type input. Owner: `extract/headers/clang/functions.py`.

`false-positive` — a clang-side enum parameter retype between ABI-identical types is not downgraded (the typedef'd return slot was fixed in generation 55); castxml snapshots are unaffected. [Full write-up](known-gaps/clang-leaves-enum-and-typedef-slots-without-a-type-abi-fact.md)
<!-- canary: tests/test_default_install_fact_invariants.py::test_clang_leaves_enum_slots_without_an_abi_fact -->

#### An unnamed record keeps no offsets, and a few declarations of one are still read by name (2026-12-25)

**Status (2026-12-25): OPEN.** Every producer records the members of an unnamed record as kind, order, types and bit widths, which decides every reorder, retype, addition and removal; the resolved type of the slot decides an edit that moves members without another declaration. clang does not print the value of `aligned` or `#pragma pack`, so such an edit is not seen from clang headers alone. One CastXML limit remains beside it.

`false-clean` — an alignment attribute or pack pragma on an unnamed record is not compared from clang headers alone; CastXML in C drops the members of a named record that only a pointer member reaches. The other residuals keep a finding. [Full write-up](known-gaps/unnamed-records-keep-no-offsets.md)
<!-- canary: tests/test_unnamed_declarations.py::test_clang_does_not_state_a_pack_pragma -->

#### The standing-inventory headline folds observed compatible findings into one clause (2026-10-28)

**Status (2026-10-28): OPEN.** A one-line summary with standing cross-source inventory states the observed COMPATIBLE verdict as a single `compatible` clause, so an informational or quality finding is counted there, not named. The `summary.change_inventory` block has no additions/quality/informational split and its JSON shape is fixed, so the split needs an additive field and its schema ruling. The parts still add up to the total. Owner: `report/change_inventory.py`, `report/render_text.py`.
<!-- no-canary: report-shape decision: the split needs an additive summary field and its schema ruling; today's single clause is the deliberate interim, not a wrong value -->

#### Contract-unscored findings are not named by the JSON summary or the release line (2026-10-28)

**Status (2026-10-28): OPEN.** A finding the compatibility policy left `NOT_EVALUATED` is in `summary.total_changes` and in no bucket, and the JSON names it nowhere except as that surplus; its per-change status is emitted only under a stamped contract relevance. The one-line summary states it as `N not evaluated`. The release line's total is the sum of member buckets, so unscored release findings are absent from it. Owner: `report/release_oneline.py`, `report/json_sections.py`.
<!-- no-canary: report-shape decision: naming unscored findings needs a JSON/release-line field and its schema ruling; the counts reconcile today -->

#### The `#ifdef` guard census is runtime-only, so stored snapshots fall back to the `sycl::` name rule (2026-10-25)

**Status (2026-10-29): PARTIAL — fixed for persistence (schema v67); the ELF-only, name-only census matching below remains open.** The census of exports declared only under an excluded `#ifdef` (`extract/headers/preprocessor_branches.py`, reported per macro in `coverage_warnings` and `undeclared_export_census.by_guard`, report schema 6.7) is computed from the castxml run's own `-E -dD` output and is now persisted on `AbiSnapshot.live_preprocessor_hidden` as the document key of the same name. A compare of stored snapshots attributes a generic `#ifdef FOO` export to `FOO` exactly as a live compare does (`tests/test_live_stored_census_parity.py`, `tests/test_preprocessor_hidden_census_integration.py`). A pre-v67 snapshot carries no scan and uses the `sycl::` name rule only, and a clang-frontend parse and a multi-TU manifest still carry no scan. No `EXTRACTOR_GENERATION` bump: the scan's content is unchanged, only its persistence, which the `SCHEMA_VERSION` bump to 67 covers. Also open: the census reads only the ELF export table, and matches an export to a hidden declaration by function name only (no variables, no signature check).
`hygiene` — A stored-snapshot compare under-reports why exports are undeclared; it never fabricates a finding. Owner: `confidence.undeclared_export_censuses`.
<!-- no-canary: residual is under-reporting of a coverage census (ELF-only, name-only matching), never a finding; a pin would need a PE/Mach-O guarded-export fixture -->

#### The Markdown "Additions" section is one row per finding, so it grows linearly (2026-10-22)

**Status (2026-10-22): OPEN.** The review-group section is bounded; the per-finding Additions rows are not. [Full write-up](known-gaps/the-additions-markdown-section-is-one-row-per-finding.md)
<!-- no-canary: output-size growth, linear by design today; a canary would only restate the row-per-finding renderer -->

#### The legacy gate counts a redundant finding the review groups omit (2026-10-23)

**Status (2026-10-26): OPEN — gate-semantics decision needed.** A finding folded out as redundant but kept for the verdict is `gating` under the legacy scheme and `non_gating` under a severity config. `result_counts.gating_retained` now partitions the retained findings and the summary names the folded one, so the counts no longer contradict each other; the scheme disagreement remains. [Full write-up](known-gaps/legacy-gate-counts-a-redundant-finding-the-review-groups-omit.md)
<!-- no-canary: awaits a gate-semantics decision between two schemes that are each internally consistent; no wrong value to pin until the ruling -->


### Source-replay twin pairing (L4/L2 Phase 8)

**Status (2026-10-23): OPEN, narrowed.** Two observations are reported by both the header tier and the L4 replay: a header-only inline removal (`INLINE_FUNCTION_REMOVED`) and a C++ `constexpr` value change (`CONSTEXPR_VALUE_CHANGED` / `CONSTANT_CHANGED`). `compare.source_replay_twins.REPLAY_TWINS` keeps the header-tier finding and drops the replay copy, matched by name, one for one. For constants, the match is on the qualified name only: a replay copy whose value disagrees with the header copy is still dropped, and the header copy's value is what is reported. The "L2 tier not run, replay copy kept" case is covered only at unit level, because the replay alone does not produce the copy end to end (a no-header run matches no symbols). For inline removals the match is on the bare function name. Two limits remain there. (a) A header-tier symbol that does not demangle (no `demangled_symbol`, no demangler result) keeps its replay twin visible; this is conservative, not a silent loss. (b) Two overloads of one name pair by count, not by signature, because the replay `Change` carries no parameter list, so which of the two overloads is the twin is not recorded. Both replay copies are still counted in the ledger. Closing (b) needs the replay finding to carry its signature hash.
<!-- no-canary: needs an L4 source-replay run with clang source extraction on both sides plus header tier; the residual overload pairing is covered at unit level in tests/test_source_replay_twins*.py -->

### Source-replay typedef pairing (L4/L2 Phase 8)

**Status (2026-10-23): OPEN, narrowed.** A removed or retargeted typedef is reported by the header tier (`TYPEDEF_REMOVED`, `TYPEDEF_BASE_CHANGED`) and by the L4 replay (`PUBLIC_TYPEDEF_REMOVED`, `PUBLIC_TYPEDEF_TARGET_CHANGED`). `compare.source_replay_twins.REPLAY_TWINS` (the typedef pairs) keeps the header-tier finding and drops the replay copy, matched by qualified name (the header entity id rendered through `render_display_name_or_leaf`), one for one, and recorded as `deduplicated`. Two limits remain. (a) The value spellings are not compared, so a pair whose two tiers disagree on the type text (`long int` vs `long`) still pairs; this is deliberate, since a value check would miss every real pair, but it means a replay finding is dropped even when the tiers name different types. (b) A header-tier finding with no entity id pairs by bare symbol, so in C++ a namespaced typedef without an entity id keeps its replay twin visible (conservative).
<!-- no-canary: needs an L4 source-replay run; limit (a) is a deliberate pairing rule, limit (b) is conservative (keeps a duplicate visible) -->

### Clang projection (ADR-063 Phase 4 prerequisites)

The entries below come from the Phase 4 measurement spike
(`scripts/measure_l4_clang_projection.py`, 253 catalog TUs, 2026-10-22; numbers
in the plan's "Status — Phase 4 measurement spike" and "Status — Phase 4 golden and
pinned set" notes; the b1 golden test reproduces the same counts, and none of the
statuses below changed). They are gaps in
`dumper_clang._ClangAstParser`'s output as an L4 projection source, not in L4's
current emitter, which is unchanged.

#### The clang parser leaves `origin` unset, so a projected entity's visibility and `api_relevant` are not derived (2026-10-22)
**Status (2026-10-22): OPEN.** `_ClangAstParser.parse_functions` and `parse_types` leave `Function.origin` and `RecordType.origin` at `UNKNOWN`, with `source_header` and `source_location` unset (checked on a corpus TU), so `base.entity_from_*` maps every projected entity to `visibility="unknown"` and, for functions and records, `api_relevant=False`. On the 253-TU corpus, `visibility` and `api_relevant` differ on 1531 of 1531 paired functions and 290 of 290 paired records. The fix belongs in the parser's origin classification (the same provenance matcher `_decl_is_public` uses), before a projection can carry these fields.
<!-- canary: tests/test_l4_clang_projection_golden.py::test_pinned_set_matches_the_measured_projection_equivalence -->

#### Clang-projected member and namespace names are bare, so `qualified_name` differs from the current L4 name (2026-10-22)
**Status (2026-10-22): OPEN.** A member function is projected as `execute` where L4 emits `Processor::execute`; a namespaced record as `task_arena` where L4 emits `mylib::task_arena`; an enum likewise. `parse_typedefs_qualified` exists, but no qualified form is provided for functions, records or enums. On the corpus, `qualified_name` differs on 1045 of 1531 paired functions (205 TUs), 130 of 290 records (75 TUs) and 5 of 5 enums. A qualified name must be built from the declaration scope before a projection can use it as an identity input.
<!-- canary: tests/test_l4_clang_projection_golden.py::test_pinned_set_matches_the_measured_projection_equivalence -->

#### A C++ declaration with no clang `mangledName` falls back to its bare name and loses its mangled identity in the projection (2026-10-22)
**Status (2026-10-22): OPEN; cause not traced.** For `distance(Point, Point)` in `case69_trivial_to_nontrivial` (`v1.cpp` and `v2.cpp`) clang's AST carries no usable `mangledName`, so `Function.mangled` falls back to the bare name `distance`. `base.entity_from_function` then blanks `mangled_name`, and `SourceEntity.identity()` keys the declaration on `qualified#signature_hash` where L4 keys it on `_Z8distance5PointS_`. This is the fabricated-identity case ADR-063 A1 names. Pairing-free counters show 502 projected function entities with a blank mangled name against 404 on the current side, so the blanking is wider than these two; the cause of the 404 and 502 split has not been traced.
<!-- canary: tests/test_l4_clang_projection_golden.py::test_pinned_set_matches_the_measured_projection_equivalence -->

#### Hash fields and the default-argument string are spelled differently by the two producers, so cross-producer equality is not a semantic check (2026-10-22)
**Status (2026-10-22): OPEN.** `signature_hash` differs on 1374 of 1531 paired functions, record `type_hash` on 290 of 290, and typedef `type_hash` on 22 of 22. The inputs differ (L4 hashes its own `_signature(node)` string, `base.py` hashes `return(params)`), so the hashes cannot show the underlying types are equal. The default-argument `value` differs on 18 pairs: L4 spells `p0=sha256:…` and the projection spells `max_threads=expr:…`. A pinned set cannot include these fields until both producers use one canonical spelling.
<!-- canary: tests/test_l4_clang_projection_golden.py::test_pinned_set_matches_the_measured_projection_equivalence -->

### False-clean risk


#### The native gcc header backend keeps an unexported declaration PUBLIC (2026-11-12)

**Status (2026-11-14): NARROWED.** The consequences below are fixed: `surface_facts.public_header_contract_fact` now writes the scope-aware contract fact even when the record's visibility already bridges to public, so export narrowing keeps the declaration and the old and new sides pair (`declared_exports_defined` and `inline_function_outlined` now agree under `headers.gcc`). What remains is the record itself: the gcc backend still writes `Visibility.PUBLIC` where castxml and clang write `HIDDEN`; every surface fact is right. Original report: a function a public header declares but the library does not export is recorded `Visibility.HIDDEN` (with `binary_exported` false) by castxml and clang, but `Visibility.PUBLIC` (with `binary_exported` false) by the gcc plugin backend (`extract/headers/gcc/backend.py` sets only the surface facts). The old and new sides of a declaration that gains an export, or of an inline function moved out of line, then fail to pair, and the change reads `func_added` instead of `func_export_added`/`func_lost_inline` (both COMPATIBLE, so the verdict holds). Found by the edit corpus (`declared_exports_defined` on `c_elf`, `inline_function_outlined` on `cxx_more`). Owner: `extract/headers/gcc/`.
`false-clean` — a gcc-backend dump reports a gained export or a lost `inline` as a plain addition.
<!-- canary: tests/test_header_backend_fact_gaps_integration.py::test_the_gcc_backend_keeps_an_unexported_declaration_public -->

#### A defaulted member whose `noexcept` clang has not evaluated reads as not `noexcept` (2026-12-30)

**Status (2026-12-30): OPEN.** The compiler deduces the exception specification of `Whole(Whole &&) = default;` only when something needs it. Until then clang's AST JSON prints the type without `noexcept`, and `clang_noexcept_value` (`extract/headers/clang/qualifiers.py`) records "no". So when a member's move constructor loses `noexcept`, the finding names that member's constructor and not the defaulted ones that lose it with it. In a class template the value also depends on which other specializations were completed. A destructor in the same state is already recorded as unobserved; doing that here would drop the fact for every defaulted member, so the fix is to have the compiler evaluate it, as `noexcept_observations.py` does for written conditions.
`false-clean` — a defaulted move that starts to throw is not reported.
<!-- canary: tests/test_castxml_specialization_completion.py::test_a_defaulted_move_that_starts_to_throw_is_not_reported -->

#### A member removed and another of its type put in its place reads as a rename (2026-12-25)

**Status (2026-12-25): OPEN — the two are the same header text.** A release that drops `int id` and puts an unrelated `int fresh` at the same offset is reported as `FIELD_RENAMED` (`API_BREAK`): both names are in the finding, and the source does not compile, but an old program still runs only when the library kept the member's meaning. A binary and its headers do not say whether it did. When the types differ, the pair reads as a removed and changed member and is `BREAKING`. The generated pairs of edits (`abiforge/model/pairs`) insert members of another type for this reason.
`false-clean` — a binary break of a program built before reads as a source break.
<!-- canary: tests/test_replaced_declaration.py::test_a_member_in_the_place_of_another_reads_as_a_rename -->


#### Two client uses that an operator for another class can break are not reported (2026-12-25)

**Status (2026-12-25): OPEN, narrowed.** A second `operator==` in a namespace that takes only classes no operand of the first converts to is a plain addition. Two uses still notice it: `auto *f = &operator==;` becomes ambiguous, and so does `x == x` when a class declared by the client derives from, or converts to, both classes. Neither use is visible in the library's headers, and reporting every such addition would flag each new class that has an operator. CastXML also writes an inline `A(...)` as `A()`, so a class it converts from is not seen when no export names the constructor. A class template of the library that converts to both classes is read on both backends since 2026-12-25. Owner: `abicheck/compare/operator_operands.py`.
`false-clean` — a source break in an unusual client reads as compatible.
<!-- canary: tests/test_operator_operands.py::test_a_client_class_of_both_types_is_not_reported -->


#### Stripped ELF misses loss of a public C++ base path

**PARTIAL.** On little-endian x86-64 ELF, the binary comparison detects loss
of a public direct base in VMI RTTI when both objects identify the base through
named absolute relocations or relative relocations (RELA or packed RELR) to a unique exported RTTI object. Hidden base identities and
other architectures remain outside this detector. RTTI distinguishes public
from nonpublic; the header comparison can distinguish private from protected.
The frozen client in `tests/test_base_access_runtime.py` verifies cross-cast
and exception-handler behavior with identical export names.


#### A castxml base whose bare leaf two records share is not resolved by the leak walk (2026-11-05)

**Status (2026-11-05): OPEN, narrow.** castxml writes a base class as its bare leaf (`Base`) and, unlike a field or signature slot, records no `type_identities_fact` for it. When two records share that leaf (`lib::detail::Base` and `other::Base`) and C++ name lookup from the derived class's scope does not find the one meant (the base lives in a sibling namespace), the leak walk (`model/type_spelling_resolve.py`) keeps the spelling unresolved rather than guess, so a layout change to that internal base reports no `internal_type_leaks_via_public_api`. The clang backend writes the base as the header did and is unaffected. Closing it needs castxml base identities in the snapshot. `tests/test_detector_frontend_spelling.py` pins the resolved shapes.
<!-- canary: tests/test_detector_frontend_spelling.py::test_castxml_ambiguous_bare_base_leak_is_not_reported -->

`false-clean` — a castxml dump can miss the leak finding (the raw size change still gates) for an internal base whose bare name is ambiguous.


#### A reloaded binary snapshot written since ADR-079 cannot be flattened with `snapshot_to_dict` (2026-11-04)

**Status (2026-11-04): OPEN.** Since ADR-079 (#1914) every binary dump writes the `binary` section's `abicheck.export_read` extension fact (`{}` when every export table was read completely). Absent means `unrecorded`, so the writer cannot leave it out. A snapshot loaded from disk keeps the fact in `WireExtensions.header_extras`, and `storage/wire_extensions.flattening_loses` counts any header extra as lossy, so `snapshot_to_dict` refuses every reloaded binary snapshot written since ADR-079 (an older one without another carrier still flattens). Since extractor generation 49 a dump that read DWARF also writes the `debug` section's `abicheck.cu_stack_protector` census, so the refusal names both sections. The frozen gen35 extractor corpus is the first fixture to carry the fact. Its flat-document differentials (`test_snapshot_section_decode.py`, `test_snapshot_lazy_decode.py`) assert that refusal and compare every other observed value, until the flat document can carry an understood extension fact, or `flattening_loses` exempts one the flat path can round-trip. Owner: `storage/wire_extensions.py`, `storage/extension_facts.py`.
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_reloaded_binary_snapshot_refuses_to_flatten -->

#### Some C declaration facts stay unknown in a header-only lane (2026-12-25)

**Status (2026-12-25): PARTIAL.** CastXML writes no `asm("...")` label and no attribute for a C function, so its lane takes them from clang; without clang on `PATH` they are not compared. The clang lane derives a variable's alignment from its type for builtins, arrays, pointers, typedefs and plain records. For a packed record, a record with a bit-field, base class or virtual function, a template instance and an enum it is unknown, so an `aligned` attribute added to such a variable is not compared there; CastXML reports it.
`false-clean` — an attribute change on such a declaration is missed by the lane named.
<!-- canary: tests/test_c_declaration_facts_by_lane.py::test_alignment_of_an_enum_is_unknown_to_clang -->

#### A cached header parse does not see a newly reachable system header that its depfile never named (2026-11-01)

**Status (2026-11-01): OPEN, narrow.** The header-AST and whole-snapshot caches fold the compiler's system include directories by spelling and validate an entry by the files the parse read (`extract/cache_dep_manifest.py`, ADR-062 D11 implementation note). Three changes are not seen. (a) A file created where a `__has_include` probe or a failed `#include_next` search would now find it: the depfile lists only files that were opened, so a probe that answered "absent" records nothing. (b) Shadowing is checked lexically: a recorded header's relative name is checked absent in every *earlier* search directory by path spelling, so a directory reached through a symlink under a different spelling is not covered. (c) A frontend run that writes no depfile (a DPC++ multi-pass `-fsycl` run, or an injected test runner) records an empty manifest: its system headers are keyed by directory spelling only, as before ADR-062 D11, so an in-place system-header edit is not seen for that run. Hashing every file under the system directories instead walked whole SDK trees on each lookup (the Windows SDK and MSVC include dirs), which timed out Windows dumps. ccache's direct mode has the same (a) and (b). Each case is a stale hit only after a system-header installation that adds files without changing any file the parse read.
<!-- no-canary: needs a staged system-include tree with __has_include probes and symlinked search dirs across two cached runs; no cheap fixture yet -->

`false-clean` — after such an installation a warm dump can serve the snapshot of the previous system-header set.

#### On Windows an in-process file digest can miss a rewrite that kept size and mtime (2026-11-03)

**Status (2026-11-03): OPEN, narrow.** `extract/cache_input_digest.py` reuses a memoized file digest while the stat signature (device, inode, size, mtime, ctime) is unchanged. On Windows `st_ctime` is the creation time, so a rewrite that restores both size and mtime leaves the signature unchanged. The cross-process store is therefore off on Windows (`_STORE_SIGNATURES_TRUSTED`). The memo inside one process still applies there: it is protected only by the racy-mtime window, which does not cover a file whose old mtime is restored on purpose. Closing it needs a change time that Windows `os.stat` does not expose (CPython plans to make `st_ctime` the change time on Windows in a later release). [Full write-up](known-gaps/windows-in-process-file-digest-misses-size-and-mtime-preserving-rewrite.md)
<!-- no-canary: Windows-only: needs st_ctime as creation time, which no Linux CI lane has -->

`false-clean` — within one Windows process, a cache key can fold the digest of the file's earlier bytes.

#### A readable but corrupted `.dynsym` entry can still read as a clean compare (2026-10-27)

**Status (2026-10-28): PARTIAL.** A shared object whose section header table is zeroed, absent or stripped (`sstrip`, `e_shoff`/`e_shnum` cleared) is no longer refused: the loader's view of the dynamic table (`PT_DYNAMIC`, `DT_SYMTAB`/`DT_STRTAB`/`DT_STRSZ`/`DT_SYMENT`, the `DT_GNU_HASH` or `DT_HASH` count, `DT_VERSYM`/`DT_VERDEF`/`DT_VERNEED`) yields the same exports, bindings, visibility and versions as the intact build (`abicheck/extract/elf_loader_view.py`, `tests/test_dynamic_table_loader_view.py`). An export table that is itself unreadable (no `PT_DYNAMIC`, a `.dynsym` filled with `0xff`, truncated, or exported entries with no resolvable name) is still refused at dump with exit 1 (`tests/test_export_table_unreadable_matrix.py`, OLD/NEW/both). Residual: corruption that leaves every entry structurally valid is read as the table it now says. Random byte flips inside `.dynsym` (`st_info`, `st_shndx`, `st_value`, or a `st_name` that still lands on a non-empty string) and garbage bytes in `.dynstr` that still yield non-empty names parse without a failure. On one side the result is a fabricated `BREAKING`; on the corrupted side of a pair it can be `COMPATIBLE` (exit 0, removals hidden) or, with both sides identically corrupted, `NO_CHANGE`. No reader can tell these from a legitimate table without a checksum.
<!-- no-canary: needs a hand-corrupted ELF whose damaged entries still parse; the fixed half is pinned by tests/test_dynamic_table_loader_view.py, the residual has no minimal corrupter -->

`false-clean` — `compare` of a library whose `.dynsym` content is corrupted but structurally valid can exit 0 with `COMPATIBLE` or `NO_CHANGE`.

#### `--depth binary` on a header-built snapshot misses debug-only declaration findings (2026-10-25)

**Status (2026-12-09): PARTIAL, narrowed.** Fresh ELF header snapshots preserve exported DWARF return types, parameter types, pointer depths, and object types and alignment for binary-depth comparison. The checker compares these declarations when both sides carry matching DWARF evidence. Legacy snapshots still lack that evidence. Typedefs and full record relations remain outside this projection, and so do the debug types no header declares: `--depth binary` on stored header snapshots keeps only the layouts the headers name, so `--contract all` does not see a private type there as it does at any other depth. The report lists unassessed evidence under `partial` assurance (`policy/depth_projection_gaps.py`).

`coverage` — A comparison of legacy header snapshots of a library whose debug info holds no record reads `UNCONFIRMED` while a direct binary comparison reports a return-type change; one that holds a record reads `NO_CHANGE` with `partial` assurance. [Full write-up](known-gaps/depth-binary-projection-cannot-reproduce-debug-declaration-findings.md)
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_depth_binary_projection_of_header_snapshots_misses_a_return_change -->

#### A removed class-metadata export of a templated or destructor-only class is not confirmed by its header (2026-10-22)

**Status (2026-10-25): PARTIAL, narrowed.** A `_ZTV`/`_ZTI`/`_ZTS`/`_ZTT` export is confirmed by its owning class when the class's exact path is declared, or when a public, unambiguous, non-pattern record's own mangled member spells the owner's mangled scope exactly (`policy/class_metadata_identity.declared_class_owner_scopes`): a virtual slot (inline namespaces and specialization arguments kept verbatim, so `_ZN3api3BoxIiE3getEv` proves `_ZTVN3api3BoxIiEE`), or the record's implicit `operator=`, whose parameter is the record itself (this proves a dtor-only class in an inline namespace). A primary template, a different specialization and a user-declared `operator=` prove nothing. Residual: a specialization or inline-namespace dtor-only class with no mangled member in the snapshot (no non-destructor virtual and no implicit `operator=` recorded, e.g. a class with a deleted copy assignment, or a backend that does not emit implicit members) stays `UNKNOWN_UNRESOLVED`. `tests/test_class_metadata_specialization_owner.py` pins both.
`false-clean` — in the residual case, the removal of such a class's vtable or typeinfo reads `NOT_EVALUATED` under `--contract public` and does not gate the verdict.
<!-- canary: tests/test_class_metadata_specialization_owner.py::test_specialization_without_mangled_member_stays_unconfirmed -->
<!-- canary: tests/test_class_metadata_specialization_owner.py::test_dtor_only_without_assign_stays_unconfirmed -->

#### Without clang, castxml's template-default fallback misses a macro-spelled default (2026-11-09)

**Status (2026-11-09): NARROWED.** Both header backends read the template-parameter defaults of every class, function, alias and variable template from the clang AST of the parsed headers (`extract/headers/clang/template_default_entries.py`, `AbiSnapshot.cxx_template_defaults`, extractor generation 47; castxml through `extract/headers/castxml/clang_semantics_join.py`). Both report a header-only default change as `template_param_default_changed` (`API_BREAK`). Residual, castxml only: when clang is unavailable for the join, the run falls back to the header text scan (`extract/headers/template_default_scan.py`). That scan names `template-parameter defaults (castxml cannot record them)` and reads `partial`, but it does not expand macros or read an indirectly included header. A default spelled through a macro, or declared in a header the parse reached only by `#include`, therefore reads `NO_CHANGE` with `complete` assurance. The clang backend is not affected: it reads the AST, not the text.
<!-- canary: tests/test_template_default_header_backends.py::test_castxml_without_clang_misses_a_macro_spelled_default -->

`false-clean` — castxml without clang misses a template default spelled through a macro or declared in an indirectly included header. [Full write-up](known-gaps/without-clang-castxml-misses-a-macro-spelled-template-default.md)

#### A header-depth `kind: bundle` check has no runner-scale memory receipt, and no Action emits bundle facts (2026-09-12)

**Status (2026-11-01): PARTIAL, narrowed.** Fixed 2026-11-01: a bundle check runs at `depth: headers`. `check-target` takes the OLD side from `resolve-baseline`'s `member-snapshots-dir` (not `binaries-dir`), refuses a baseline whose member snapshots do not all carry header evidence, dumps each candidate member against its own `public_headers:` (run-plan `member_headers`, `workflows/bundle_candidate_snapshots`), and compares the two snapshot directories with `--depth headers`, so the fan-out is budgeted at the headers rung. `BUNDLE_CHECK_DEPTHS` is `{binary, headers}`; a header-depth bundle needs `public_headers:` on every member. Still open: (c) no measured peak-memory/wall-clock receipt for a large header-depth bundle on the 16 GB runner (a run that overruns fails loudly, it does not pass), and (d) no first-party Action declares a bundle-facts output. `tests/test_bundle_header_depth_routing.py`.
`hygiene` — A large header-depth bundle check is not proven to fit the 16 GB runner, and no Action emits a bundle-facts document. [Full write-up](known-gaps/a-kind-bundle-check-still-cannot-run-at-depth-headers-only-the.md)
<!-- no-canary: residual is a missing runner-scale memory receipt and Action wiring; it is measured (scripts/bench_release_memory.py), not asserted -->

#### What the comparison of public macros and header bodies does not see (2026-12-25)

**Status (2026-12-25): OPEN, narrowed.** Macros are compared as the definitions the public headers leave active, one header or a directory of them, by what they expand to, also when a release adds or drops a system header. Not reported: a constant of the same value whose spelling a client makes a string or pastes (`16` to `(4 * 4)`), a definition in a branch the parse did not take, and a macro that a header saves with `#pragma push_macro` (an informational note says that it was not compared). `API_VERSION_MAJOR` and `_MINOR` alone are reported as a value change unless they carry the name of the library. [Full write-up](known-gaps/public-macros-and-header-bodies-not-compared.md)
<!-- canary: tests/test_public_macro_clients.py::test_a_macro_edit_that_is_not_reported -->

`false-clean` — Such an edit reads `NO_CHANGE` while a client that depends on it does something else after a rebuild.


#### Header-pass body coverage is one blanket unit, not per body (2026-10-11)

**Status (updated 2026-10-14): PARTIAL, narrowed.** The header pass now marks each declaration whose body it parsed in full (`header_body` node attribute), and `PUBLIC_API_INTERNAL_DEPENDENCY_ADDED` judges call/reference edges per body seen on both sides. Still open: the edge-query coverage records (`pass_coverage_records`) still give a header pass the blanket `HEADER_INLINE_BODIES` unit, and `CALL_GRAPH_PUBLIC_ENTRY_REACHABILITY_CHANGED` still needs whole-project call coverage on both sides.  
`false-clean` — Edge queries and the call-reachability finding still decline body-dependent edges from a header-only pass, even for a body seen on both sides. [Full write-up](known-gaps/header-body-coverage-is-not-per-body.md)
<!-- no-canary: coverage-unit granularity of edge-query records; the conservative blanket unit declines findings, so a pin would restate the record shape -->

#### Type identity: typedef and tag names keyed by bare spelling

`false-clean` — Two entries on one shape: a typedef's identity is its bare spelling, so a tag-namespace record and a same-spelled typedef collide in the clang parser, and typedef diffing still reads the bare-keyed `AbiSnapshot.typedefs` instead of the qualified twin.

- [`dumper_clang.py`'s `parse_types()` conflates a C/C++ tag-namespace identity with an ordinary-namespace typedef identity that happens to share the same spelling — pre-existing, not introduced by PR #719's own changes, but investigated and confirmed reachable in this pass (Codex review, investigated, not fixed)](known-gaps/dumper-clangpys-parse-types-conflates-a-cc-tag-namespace.md)  
  **Status (re-verified 2026-10-09 at `456989f`): OPEN.** The code moved to extract/headers/clang/records.py:145, where identity = "::".join([*entry.scope, name]) still uses the anon-typedef fallback name. Tag and ordinary namespaces are not distinguished, so `struct Foo; typedef struct{} Foo;` still collides.
  <!-- no-canary: the colliding C spelling needs a clang AST parse of a tag/typedef pair; not yet reduced to a CLI fixture -->
- [Qualified typedef twin exists but the surface graph identity table still reads bare-keyed AbiSnapshot.typedefs](known-gaps/qualified-typedef-twin-exists-but-diff-typessurface-still-read.md)  
  **Status (2026-10-21): PARTIAL, narrowed.** Typedef diffing in diff_types.py is wired (prefers `typedefs_qualified`, falls back to the bare map for pre-v25). The public-surface closure is wired by branch `fix/surface-qualified-typedefs`. Still bare-keyed: the surface graph's typedef identities (`model/graph_entity_identity.py`, `compare/surface_graph.py`) and a qualified-spelling tail candidate; the page lists the exact remainder.
  <!-- no-canary: internal identity-table keying; the user-visible typedef diff is already qualified, so no CLI-visible wrong answer to pin -->

#### The castxml L4 source-ABI extractor does not fold the resolved EMULATED compiler's identity into either `fact_set.compiler_version` or the D8 TU cache key — attempted once for the persisted half, and REVERTED after a follow-up review caught it as a real regression, not a fix (Codex review, PR #719, three follow-up rounds)

**Status (re-verified 2026-10-25): OPEN.** buildsource/source_extractors/castxml.py still resolves cc_bin. compiler_version is _castxml_identity_with_stat_fallback(self.castxml_bin) (line 723), and the comment at line 719 says a `cc_bin --version` probe is still future work.  
`false-clean` — The castxml L4 extractor's persisted `compiler_version` and TU cache key omit the emulated compiler's identity, so changing that compiler can reuse stale facts. One attempted fix was a regression and was reverted. [Full write-up](known-gaps/the-castxml-l4-source-abi-extractor-does-not-fold-the-resolved.md)
<!-- no-canary: needs two emulated compilers (different --castxml-cc identities) and a warm L4 cache; no second compiler in CI -->

#### L4 SYCL device replay covers DPC++ SPIR64 targets

**Status (2026-12-07): PARTIAL.** AbiForge verifies separate host, generic SPIR64, CPU AOT, and Intel GPU AOT findings from DPC++ builds. Device-specific frontend forwarding and accelerator targets without a verified frontend identity remain open.

An unsupported target or incomplete device replay reports unavailable source evidence. [Full write-up](known-gaps/l4-sycl-replay-via-a-resolved-gcc-path-icpxdpcpp-override-flag.md)
<!-- no-canary: the real compiler tests run in the separate SYCL lane -->

#### Include-graph dependency files are never captured in production

`false-clean` — `depfile_args_from_argv`'s `trusted_root` has no production caller, so `@file` tokens are dropped, and the L2 header parse never writes a dependency file, so `depfile_resolved_paths` is never fed.

- [`depfile_args_from_argv()`'s `trusted_root` parameter — the self-jail vulnerability is closed, real production wiring not implemented](known-gaps/depfile-args-from-argvs-trusted-root-parameter-the-self-jail.md)  
  **Status (re-verified 2026-10-25): OPEN.** grep finds no `trusted_root=` argument at any production call site; only buildsource/include_graph.py defines the parameter (lines 119-216), so production callers still drop the @file token.
  <!-- no-canary: unwired parameter: no production behaviour differs until a caller passes it; a canary would pin a call-site absence -->
- [The L2 header parse never captures a dependency file (2026-10-03)](known-gaps/the-l2-header-parse-never-captures-a-dependency-file-2026-10-03.md)  
  **Status (re-verified 2026-10-25): OPEN.** `depfile_resolved_paths` is a parameter of `abicheck/comparability.py` (line 314, forwarded at 443) and named in a `header_conditionals.py` docstring; no production caller passes it.
  <!-- no-canary: unwired parameter: no production caller passes depfile_resolved_paths, so there is no observable output to pin -->

#### `Param.is_va_list` (G31 Phase C continued) inherits the toolchain- identity-probe gap above, rather than being a new problem

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** snapshot_reliability.py:182 and fact_registry_schema.py:273 have clang_va_list_facts_reliable as a plain flag without target identity, and no toolchain-identity probe exists yet (see entry 9).  
`false-clean` — `clang_va_list_facts_reliable` is a plain flag with no target identity, inheriting the toolchain-identity-probe gap rather than being a new defect. [Full write-up](known-gaps/paramis-va-list-g31-phase-c-continued-inherits-the-toolchain.md)
<!-- no-canary: depends on a toolchain-identity probe that does not exist; reproducing needs two targets with different va_list layouts -->

#### A using-declaration re-exporting a namespace-scope constant produces two `AbiSnapshot.constants` entries for one declaration on the castxml backend — reported against real oneDAL headers. A per-snapshot, name-shape-based dedup was implemented, reviewed, found unsound in two independent ways, and reverted rather than shipped broken (Codex review, three rounds)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** The entry's own later verification (known-gaps.md ~4030-4068) found both backends now drop the alias spelling (a false negative), so the alias-identity gap remains open. There is no UsingShadowDecl threading in the code.  
`false-clean` — A using-declaration re-exporting a namespace-scope constant: the reverted dedup was unsound; both backends now drop the alias spelling (a false negative) and no `UsingShadowDecl` identity is threaded. [Full write-up](known-gaps/a-using-declaration-re-exporting-a-namespace-scope-constant.md)
<!-- no-canary: both backends now drop the alias spelling; pinning the false negative needs an L4 replay fixture that is not yet reduced -->

#### Dependency static/dynamic linking-mode change has no ChangeKind

**Status (re-verified 2026-10-25): OPEN.** docs/contribute/abi-taxonomy-coverage.md:177 still lists dependency-abi.linking-mode-change as NOT_IMPLEMENTED, and no ChangeKind containing linking_mode exists in abicheck/model/change_catalog.  
`false-clean` — A dependency switching between static and dynamic linking has no `ChangeKind` (`dependency-abi.linking-mode-change` is NOT_IMPLEMENTED). [Full write-up](known-gaps/dependency-staticdynamic-linking-mode-change-has-no-changekind.md)
<!-- no-canary: missing detector (no ChangeKind exists); tracked as NOT_IMPLEMENTED in docs/contribute/abi-taxonomy-coverage.md -->

#### Some by-value register moves are not judged

**Status (2026-12-24): NARROWED, and no longer silent.** `compare/value_passing.py` models ten targets for scalars and short vectors. A vector wider than 16 bytes, half precision outside x86-64 and AArch64, unnamed structure members and a few unions GCC and Clang pass differently are left undecided. A record that changed there is listed as a declined comparison. [Full write-up](known-gaps/some-by-value-register-moves-are-not-judged.md)
<!-- no-canary: needs a target or a CPU feature set outside the modeled conventions -->

#### A PDB found in a debug directory reaches no dump path

**Status (2026-12-24): NARROWED to PDB.** `.dwp` packages, `.dwo` files and dSYM bundles given by `--debug-info`, as a file or in a directory, are now read. A PDB is still read only from the image's own record, from beside the image, or from `debug.pdb_path`.  
`false-clean` — A PDB that only a `--debug-info` directory holds is not read, so the PE side is compared without type layouts. [Full write-up](known-gaps/a-pdb-in-a-debug-directory-reaches-no-dump-path.md)
<!-- no-canary: needs an MSVC-built PDB apart from its image -->

#### A failed header parse on PE or Mach-O falls back to export-table mode and can exit 0 (2026-11-01)

**Status (recorded 2026-11-01): OPEN.** `workflows/dump/header_scoped.py` catches any header-parse failure of a PE or Mach-O binary, warns `Falling back to export-table mode -- --header/--include were ignored`, and returns an export-table snapshot. The run then reads `requested_depth: binary` (implicit) and `header_context_status: not_evaluated`, and can exit 0, where the same failure on ELF fails the run. Found by the macOS lane of `tests/test_sided_include_labelled_composition.py`, whose negative control pins the current behaviour on darwin.
`false-clean` — An explicitly supplied header that does not parse on PE/Mach-O is reported as a warning and a binary-depth run instead of a failed acquisition. [Full write-up](known-gaps/a-failed-header-parse-on-pe-or-mach-o-falls-back-to-export-table-mode.md)
<!-- no-canary: PE/Mach-O only; the macOS lane of tests/test_sided_include_labelled_composition.py pins the current behaviour on darwin -->

#### PE: overloads with class-typed parameters stay unbound across MSVC and Itanium manglings (2026-11-09)

**Status (recorded 2026-11-09): NARROWED.** `extract/header_export_binding.py` binds a header declaration to an export spelled in another C++ mangling scheme (an MSVC DLL against an Itanium header parse, or the reverse), and an undecorated C name to its x86 decoration, by the qualified name both spellings encode. It separates same-named overloads only by a decoded MSVC parameter list of builtin types. Overloads whose parameters are pointers, references or class types, and an MSVC export with no declaration of its qualified name, stay unbound. They are compared from the PE export table only, and the dump warns with a count. A unique name binds without a type check unless its parameters decode.
`coverage` — On PE, an overload set with non-builtin parameters keeps its export-table comparison but not its header declarations. [Full write-up](known-gaps/pe-overloads-with-class-typed-parameters-stay-unbound.md)
<!-- canary: tests/test_header_export_binding.py::test_undecodable_overloads_stay_unbound_and_are_reported -->

#### A stored snapshot keeps no record of a partial export-table read

**Status (2026-11-03): PARTIAL — fixed for persistence and consumers ([ADR-079](adr/079-partial-export-table-read-in-the-stored-snapshot.md), stored as the `binary` section's `abicheck.export_read` extension fact, ADR-062 D19); narrowed.** Each platform block's export read is recorded (`complete`/`partial`/`failed`; a document without the fact reads `unrecorded`, never `complete`). The export fact, `exports` coverage, consumer scoping, the comparison (a removal a partial NEW table cannot establish is kept as `COMPATIBLE_WITH_RISK`, rule `partial_export_table_read`), analysis assurance and `run_outcome.scope` honor it, live and stored alike. Tests: `tests/unit/storage/test_export_read_persisted.py`, `tests/test_cli_compare_partial_export_read.py`. Still open: an older baseline cut short has no fact and stays unrecorded (re-dump it); a release/package member's partial read lowers that member's assurance but not the release `comparison_scope` record.  
`false-clean` — A stored snapshot now records a partial export-table read and every reader honors it; only an older baseline with no record can still hide one. [Full write-up](known-gaps/a-stored-snapshot-keeps-no-record-of-a-partial-export-table-read.md)
<!-- no-canary: residual applies to baselines written before ADR-079, which cannot be produced by the current dumper -->

#### A function-pointer parameter's signature is not compared, so a callback arity change reads `NO_CHANGE` on the header path (2026-10-15)

**Status (2026-12-24): PARTIAL — fixed for the header (castxml) path and for DWARF, except the ms_abi fact below.** `extract/headers/castxml/type_resolution.py` spells a castxml `FunctionType` as its full declarator (`int (*)(int, int)`, with `...`, calling-convention attributes and the pointer/reference/cv/array declarator) instead of the opaque `FunctionType` tag, so an inline callback parameter, a pointer to one, a callback typedef, a struct field and a returned callback report `func_params_changed`/`typedef_base_changed`/`type_field_type_changed`. `EXTRACTOR_GENERATION` advanced to 16 for this fix; a pre-16 baseline's `FunctionType*` against a fresh declarator is demoted as generation drift (`policy/generation_drift_demotion.py`), and a callback typedef is no longer read as an opaque handle (`idioms.py`). Tests: `tests/test_castxml_function_pointer_spelling.py`, `tests/test_castxml_function_pointer_integration.py`. **Status (generation 29): the DWARF subroutine part is FIXED.** `DW_TAG_subroutine_type` spells its return, parameters and convention (`void (*)(int) __attribute__((ms_abi))`) in both DWARF readers (`dwarf_utils.subroutine_type_spelling`), so a DWARF-only callback signature change is reported. castxml drops `ms_abi`/`sysv_abi` from its XML; the clang AST join (`extract/headers/castxml/function_type_cc.py`) restores the convention on fields, typedefs and parameters, and the clang frontend already carried it. Still open: (1) a GCC `-g` build writes no `DW_AT_calling_convention` for `ms_abi` on a subroutine type, so the DWARF lane cannot see that convention in a GCC binary (header lanes only; `tests/test_dwarf_subroutine_calling_convention.py` pins it as an xfail); (2) a function-pointer **return** of a non-default convention is not joined from clang (DWARF covers it); (3) CastXML generations 110–111 recover literal exception specifications and member ref-qualifiers for direct pointer parameters of free functions. Generation 112 also resolves those types where a parameter uses an alias. Standalone alias declarations, nested declarators, returns and nonliteral `noexcept` expressions remain open; (4) the PDB reader still spells a subroutine type `fn(...)` (`pdb_parser.py`). Matrix: `tests/test_type_spelling_differential_matrix.py`.
`false-clean` — A callback edit in one of the spellings listed as still open is reported as no change by the header or PDB lane. [Full write-up](known-gaps/function-pointer-signatures-are-not-compared-in-header-mode.md)
<!-- no-canary: DWARF reads every callback position; test_dwarf_subroutine_calling_convention.py pins the ms_abi fact GCC does not write -->

#### ADR-062 D14-D18 data-evolution rules are partly implemented (2026-10-30)

**Status (2026-10-31): PARTIAL.** D14, D15 and D17 are implemented with
the residuals below; D16's `evidence` and `transport` digests are
implemented; D18 is partial. A newer `section_schema_version` in a
directory package now blocks only that section, as in a single-file
document (closed 2026-11-02; `provenance` still refuses). Owner: `storage/`;
per-item status in the
[storage format v2 plan](plans/storage-format-v2.md).
<!-- no-canary: umbrella entry over several storage-format items; each residual is tracked per item in plans/storage-format-v2.md -->

- **D14 residual: a flat mapping cannot say what it lost. Closed
  2026-11-03.** `snapshot_to_dict` now refuses a snapshot whose flat
  document would lose stored state (a `not_collected` section included:
  the flat split emits every section, so it re-saved as present), so no writer that accepts a flat
  mapping (`to_sectioned_document`, `import_legacy_snapshot`,
  `import_bundle_facts`, `import_baseline_set`) can be handed one that
  silently lost carriers; `write_legacy_snapshot_package` takes only an
  `AbiSnapshot`, and the `dump` write (which stored a PE dump's failed
  `debug` section as present) writes the snapshot. Remaining, reader side:
  `from_sectioned_document` without `carry_extensions` returns a flat
  mapping without the carriers. Its four callers only peek (`library`, the
  `elf` section, the baseline-set content hash), and none hands the result
  to a writer, but `buildsource.baseline_set.compute_snapshot_content_hash`
  therefore hashes two documents that differ only in a blocked or failed
  section as equal.
- **D15 residual: one producer records a whole-section failure.** The PE
  dump records `debug` as `failed` when a located PDB fails to parse, on the
  export-table path only. Checked 2026-10-31 for every other extractor, and
  none fails a whole section: a castxml failure aborts the dump (requested
  headers that cannot be parsed are a dump error, not a section state); a
  DWARF open/parse failure (`AdvancedExtractionStatus.FAILED`) does not
  cover `debug` (which also holds the header AST's provenance, toolchain and
  reliability facts) or `layout` (scope, contract and coherence facts), and
  DWARF is an optional input on the binary path, so failing either section
  would make an unrequested input lower a passing run's assurance; a
  header-scoped PE dump's `debug` also holds the header parse's provenance.
  Each stays a fact-family `FactAvailability`. No producer records a
  whole section as `not_collected` yet: the reader honors one (its readers
  are blocked, never shown an empty section; closed 2026-11-03, it used to
  read as empty), but every in-tree writer stamps the sections it writes
  `present`, including an empty `types` on a binary-only dump. Recording
  that as `not_collected` would block every type detector on the standard
  binary-only path, which the evidence tiers already report; it needs its
  own decision. The inventory is generated from the encoders' declarations
  (closed 2026-11-03), but stops at record-class fields: a key path inside
  an opaque value (a fact object, `elf.versions_required`) is pinned by the
  section sha256, not enumerated. A directory package names its sections in
  its ref, so a section missing from one is never reported `unrecorded`.
- **D16 residual: `comparison_input`** has no consumer (no comparison-result
  cache exists) and is not implemented. A persisted evidence digest is used
  only against another persisted one: a snapshot decoded from the stored
  document can differ from it after load-time backfill, so mixing the two
  would read as "different" (the safe direction).
- **D17 residual: no CLI for package GC, no platform validation.**
  `workflows.package_gc.collect_package_garbage` is a Python API only (no
  `project` subcommand maintains packages yet). The amendment's oneDAL/MKL,
  macOS and real-Windows validation has not been run; the Windows lock path
  is tested against a simulated `msvcrt`.
- **D18 (partial; decode split and lazy declaration store landed
  2026-10-31).** `declarations`, `types` and debug layout now load lazily,
  together, as a pending `AbiSnapshot.semantic_ir` cell
  (`storage/snapshot_lazy_decode.py`, `model/lazy_declarations.py`), on a
  document with recorded `from_headers`, a schema past every legacy
  fact-backfill rule, and text proven free of closure markers. Still open:
  (1) every other document decodes eagerly, including every
  `snapshot_from_dict(dict)` caller with no scanned text (bundle archive
  blobs, project packages, matrix findings), whose load-time
  `SnapshotError` translation a deferred error would bypass; (2) a malformed
  deferred section is reported at first use, not at load, as for the graph;
  (3) **A2.5 is not met** -- nearly every detector reads
  `declarations`/`types` (`compare/section_readers.DETECTOR_SECTIONS`), so a
  full compare decodes the cell anyway, and peak RSS is set by the
  whole-document `json.loads` (140 MiB synthetic snapshot: 419 MiB peak
  before and after; 8-library project compare 393 vs 391-406 MiB); (4)
  the shared `evidence`-keyed decoded-section cache is not built (no
  consumer reads a section it could share), and a stored `BundleFacts`
  comparison still holds every `per_library_snapshots` member decoded.
  Closing (3) needs a streamed or per-section parse so a raw section is not
  held as parsed JSON. Measurements: the plan's A1.9 D18 entry.
  **Decision 2026-11-02 (maintainer): the target for (3) is that release
  fan-out peak memory does not grow with member count, bounded by the
  largest member (about 8x its decoded size); the streaming decode is
  deferred.** The release fan-out already loads and drops one pair at a
  time; what grew with N was per-member retention, ~75% of it both sides'
  contract type graphs, now held packed (`contract_evidence.TypeGraphSnapshot`).
  Still open: ~0.19 MiB per 1000 declarations stays per finished member by
  design (packed graph, public-declaration roots, compact bundle evidence),
  so an in-process fan-out still grows slowly with N, and concurrent
  in-process members raise the peak by the worker count, not by N.
  Before/after figures: plan A2.5.
  Per-section parse measurements: on a 140 MiB synthetic sectioned snapshot the parsed tree is 226 MiB and
  `declarations` holds 85% of the text; the decoded snapshot is 43 MiB.
  Ceilings (tracemalloc): today's text plus whole tree 359 MiB; whole text
  plus only `declarations` parsed 323 MiB; a streamed per-section read that
  never holds the whole text 287 MiB. Two load-time contracts force every
  section to be parsed at load anyway: D14's record-extras split
  (`wire_record_extensions.collect_record_extras` walks every record) and
  the generation spelling migration, both whole-document. So a per-section
  parse cannot leave an unread section unparsed without moving those errors
  to first use. Its best case (-20%) also needs a streaming read that
  reimplements `snapshot_io`'s decompression-bomb and size guards. The
  deferred item is an element-level decode: the `declarations` arrays parsed,
  checked for record extras, migrated and decoded one entity at a time, so
  that neither the whole text nor the section's tree is ever resident.
  Estimated bound: text plus decoded snapshot, about 180 MiB on the same
  input. That rewrites `split_wire_extensions`, the DTO migration,
  `export_legacy_sections`, `view_for` and `decode_declaration_store` as
  streaming passes. The decoded-section cache still has no reader.
  Measurements: plan A2.5.

#### castxml and clang report different change-kind sets for the same case (2026-11-06)

**Status (2026-11-06): PARTIAL.** The catalog's frontend kind-parity gate (`tests/catalog_kind_parity.py`) found castxml and clang reporting different kinds for one case in both native lanes, beyond the differences already attributed to a named gap (template defaults, case85 instantiation kind, record naming, implicit specializations). Fixed at extractor generation 43: clang now records a builtin-typed variable's natural alignment (case11 `var_alignment_changed`, case39 `exported_object_alignment_reduced`) and counts a parameter's pointer depth through a typedef (case73 `param_pointer_level_changed`); the DWARF/header dedup folds `long int` to `long` (case40 `struct_field_type_changed`). Traced backend limits, each declared with a `TRACED` reason: implicit special members (castxml emits every implicit member, clang's AST only the ones Sema declared: case68, 69, 107, 174, 28, 30; since 2026-12 the clang backend also records implicit members, so case30, 68, 69 and 174 differ only in how the change is described, not in the removed member); CastXML drops a `= delete`d copy constructor (case38). The Clang join recovers ordinary explicitly deleted public methods of named non-template classes and structs with a matching file and Itanium symbol. Constructors, virtual methods and other unsupported forms can still read as removals; clang's function type carries no desugared return type (case73 `return_pointer_level_changed`); clang's scope-relative field spellings miss the DWARF dedup (case126), and so does its `knn_descriptor<>` for an instantiation that DWARF names with the defaulted argument written out (case77: the layout change is reported twice, as `struct_*` and `type_*`). castxml's XML carries no record data size (dsize); since 2026-11-14 the castxml backend derives it from the Itanium POD-for-layout rule (`extract/headers/castxml/data_size.py`), leaving it unknown where compilers disagree, so `tail_padding_reuse_changed` runs on castxml snapshots too (case43); clang reporting `std::size_t` as an STL type by value (case17) was a false positive, fixed. Still untraced, declared with an `UNEXPLAINED:` reason: clang-only `struct_field_type_changed` (case187), `standard_layout_lost` (case203), `exported_not_public` (case105), `public_surface_shrank` (case108), `header_only_function_params_changed` (case122), `tail_padding_reuse_changed` (case72), `declaration_moved` (case229), `func_return_changed` (case28); castxml-only `overload_set_rerouted` (case78, 86), `abi_equivalent_type_changed` (case28). `false-clean` — the same headers can yield a finding on one frontend only. Owner: `extract/headers/`.
<!-- no-canary: the catalog-nightly kind-parity gate fails on each declaration once it goes stale -->

#### A compiler configuration file's content is not part of the extraction profile (2026-12-05)

**Status (2026-12-05): OPEN.** `compiler_sha256` hashes the compiler binary
only; a clang/icpx `Configuration file:` is recorded by path, not content. Two
snapshots dumped with the same binary and the same config path but an edited
config (for example one adding `-fpack-struct=1`) read as comparable. This held
before relocated installs were accepted and still does; the relocation
carve-out only requires the config path to stay inside the moved install tree.
The fix is a digest of the effective configuration (or option set) in the
extraction profile, compared on both sides.
<!-- no-canary: missing profile field; nothing to assert until it exists -->

### False-positive risk

#### An export declared in an included header still reads as undocumented (2026-12-25)

**Status (2026-12-25): OPEN.** `-H lib.h`, where `lib.h` includes `api/a.h`, no longer demotes findings on what `api/a.h` declares (ADR-024, 2026-12-25 amendment). The separate export accounting (`buildsource/export_account_decision.py`) counts only `PUBLIC_HEADER` declarations as documentation, so it still gives `exported_not_public` for those exports, and a declaration moved from `lib.h` into `api/a.h` gives a new one. Reading every `UNKNOWN` origin as documentation is wrong: a dependency header reached through a compile-only `-I` root has the same origin, and a re-exported dependency symbol is what the check looks for. A fix needs the snapshot to keep the reason for `UNKNOWN`.
`false-positive` — a risk finding (exit 0) on a header split that changes nothing for a client. `--include` with the header root avoids it.
<!-- canary: tests/test_included_header_ownership.py::test_a_split_header_reads_as_undocumented -->

#### A header in a system directory is not placed by the header that includes it (2026-12-25)

**Status (2026-12-25): OPEN.** For `-H /usr/include/lib.h` that includes `/usr/include/lib/a.h`, the second header classifies as `SYSTEM_HEADER`, so breaks of the exports it declares are demoted and its macros are not inventoried. Its path alone does not separate it from a dependency's header, and standard library templates that the library exports have the same origin. Pass the header directory (`-H /usr/include/lib`) as well.
`false-clean` — an installed umbrella header hides changes in the headers it includes.
<!-- no-canary: needs headers installed under a real system prefix; tests do not write there -->
#### Some equal header values are still compared by their spelling (2026-12-25)

**Status (2026-12-25): OPEN.** Integral constants and whole template defaults are compared by value. A class-type constant and a project's own dependent alias are compared as text.
`false-positive` — an equal respelling of one of these reads `API_BREAK`. [Full write-up](known-gaps/some-equal-header-values-are-compared-by-spelling.md)
<!-- canary: tests/test_known_gap_canaries_header_values.py::test_equal_values_that_are_compared_as_text -->

#### A type changed together with a new symbol version still gates as a break (2026-12-25)

**Status (2026-12-25): PARTIAL.** A changed function signature is a source break when the new library keeps the old default version (`f@V1` beside `f@@V2`) as a provably different function (`compare/retained_versions.py`). A layout change of a type, and a versioned variable, keep their own grade: no fact links the type to the version that uses it. Two versions that match in size, address alignment and code also keep the break, because the export table records no address.
`false-positive` — a record that only `f@@V2` uses in its new layout reads `BREAKING`.
<!-- canary: tests/test_retained_symbol_versions.py::test_a_type_behind_a_new_version_keeps_its_break -->

#### An inline variable without `const` is not known to be header-only (2026-12-25)

**Status (2026-12-25): OPEN.** The snapshot does not record `inline` on a variable, so an unexported mutable `inline` object cannot be told from an `extern` one the library owes.
`false-positive` — its retype reads `BREAKING` although every client owns its copy. [Full write-up](known-gaps/an-inline-variable-without-const-is-not-known-to-be-header-only.md)
<!-- canary: tests/test_known_gap_canaries_header_values.py::test_an_unexported_inline_variable_keeps_its_binary_grade -->

#### A Mach-O weak copy of a C++ runtime symbol is not bound by its weak flag, so it gates as a name-only finding (2026-11-19)

**Status (2026-11-19): OPEN.** A name-only runtime match is excluded from contract only when a snapshot carries a symbol table (ADR-089 A8). A Mach-O snapshot has no ELF table, so a removed `std::`/`__gnu_cxx::` weak copy keeps gating at partial assurance (`toolchain_runtime_name_unbound`) even when its `N_WEAK_DEF` / weak-definition export flag marks it as a copy every consumer instantiates itself. The contract path does not read the Mach-O weak flags (`model/macho_facts.py`), so the binding that would exclude it is not used. The result is an over-severe gating finding on macOS, not a missed break. Owner: `policy/contract_toolchain_origin.py` with the Mach-O export read in `extract/`.
`false-positive` — over-severity on Mach-O toolchain copies; no fixture yet.
<!-- no-canary: needs a Mach-O fixture built with a weak libc++ instantiation, and the Linux runner cannot link one -->

#### A header-proven std re-export's public origin is keyed by its bare name, so a private declaration sharing that name could keep a finding in scope (not reproduced, 2026-11-19)

**Status (2026-11-19): NEGATIVE_RESULT, not observed.** `policy/public_surface_index.py` records each `std_reexports` entry under its qualified name and its bare tail (`abs` for `std::abs`). The contract lookup needs the bare tail, and qualified-only keys were tried and reverted (the function re-export class then scores `NO_CHANGE`). Three probes found no false positive: a private `detail::abs` beside a removed `using std::abs;` stays `API_BREAK` with `STD_REEXPORT_REMOVED` (`GATING`, `public_root_membership`); a changed private `detail::abs` outside the public headers reads `NO_CHANGE`; and a changed private struct inside an included header reads as its own change, not a re-export finding. A bare-name collision that keeps a private finding in scope has not been observed. Owner: `policy/public_surface_index.py`.
`false-positive` — latent: a private declaration sharing a re-exported name's bare tail could be kept in scope if a probe shape exposes it. The removed re-export itself is still reported.
<!-- no-canary: no spurious finding has been observed in any probe shape, so there is no gapped answer to pin; tests/test_std_reexport_using_class.py asserts the correct answer for the collision shape -->

#### Clang's `-gsimple-template-names` loses the `const` of a function type (2026-12-24)

**Status (2026-12-24): OPEN, producer limit.** Clang 14 to 20 write no DIE for the `const` or `volatile` of a function type that belongs to no member (`T<void() const>`). With `-gsimple-template-names` the instance's name has no arguments either, so abicheck restores `T<void ()>`, and a change between the two is not visible in DWARF. Without the option the name itself records it.
<!-- no-canary: the fact is absent from the debug info; tests/test_dwarf_template_names.py pins the restored spelling -->

#### DWARF writes no word for `packed`, so packing a record that has no padding is not visible (2026-12-24)

**Status (2026-12-24): OPEN, producer limit.** `struct R { int a; int b; }` and its `__attribute__((packed))` form have the same size and offsets, and GCC 9 to 14 and Clang 14 to 20 write the same DWARF for both, although the alignment falls from 4 to 1. A record whose offsets or size show the packing is told apart, and so is one held by another record, whose layout moves. Headers state the attribute.
`false-negative` — on DWARF alone the changed alignment gives no finding.
<!-- no-canary: the fact is absent from the debug info; the docstring of extract/dwarf_variable_alignment.py states the limit -->

#### Clang 14 to 17 do not say in DWARF 4 whether they left the alignments out (2026-12-24)

**Status (2026-12-24): OPEN, producer limit.** With `-gstrict-dwarf` these versions omit `DW_AT_alignment` before DWARF 5, and nothing else in a C unit differs. So an absent attribute is read as unknown, and an alignment one side states is not compared with the other. A unit built with `-grecord-command-line`, a DWARF 5 unit and Clang 18 or later state the mode.
`false-negative` — `_Alignas` added or removed gives no finding on such units.
<!-- no-canary: the fact is absent from the debug info; abiforge/model/dwarf_catalog.py lists it as `_ALIGNMENT_ABSENT` and tests/test_dwarf_vector_passing.py checks the recorded unit -->

#### Where a wide vector is passed is known only from recorded switches (2026-12-24)

**Status (2026-12-24): OPEN, producer limit.** x86 code passes a 32-byte vector in a register only when built with AVX, and a 64-byte one only with AVX-512F. abicheck reads the switches from each unit's producer. Clang records them only with `-grecord-command-line`; without it, or for an unknown `-march=` name, the function is listed as declined by the `value_passing` detector. A function's own `__attribute__((target("avx")))` is written by no producer, so its place is read from the unit's switches, which can be wrong when those change. A union that holds a wide vector is not compared, because GCC and Clang pass it differently.
`false-negative` — an unrecorded switch gives no finding. `false-positive` — a function with its own `target` attribute can be reported when the unit's switches change.
<!-- no-canary: the facts are absent from the debug info; tests/test_dwarf_vector_passing.py checks the recorded units against each compiler -->

#### A public alias retargeted to a same-layout type gates as `typedef_base_changed` (2026-11-09)

**Status (2026-11-09): OPEN.** `using V = fakevec::vec<float>;` held by a public struct field, rebuilt so the alias names `basic_vec<float, avx512_tag>` instead of `basic_vec<float, avx2_tag>` (same size, alignment and members; no exported function takes `V`), reads `typedef_base_changed` (BREAKING) on `V` under both the header lane and, since extractor generation 45 records namespace-scope functions and the typedefs they reach, the DWARF-only lane. The struct's layout and every exported mangling are unchanged, so the release is compatible with risk. A retarget whose old and new targets are distinct record identities is gated whatever their layout; telling a layout-identical retarget from one a consumer's code would observe needs the record layouts the snapshot already holds. `false-positive`. Owner: `compare/` typedef detector and `policy/` classification.
<!-- canary: tests/test_dwarf_dependency_scope_integration.py::test_a_field_only_alias_retarget_does_not_gate -->

#### A slot whose canonical type is not recorded keeps its respelling finding (2026-12-25)

**Status (2026-12-25): PARTIAL.** `compare/canonical_slot_types.py` drops the type change of a respelled C++ slot only when both snapshots have a `canonical-type` row for it. `extract/headers/clang/canonical_types.py` writes no row when it cannot prove the type: a name that reaches an alias with an attribute (`aligned`, `may_alias`), a member of a specialization that the headers do not instantiate, a template template or placeholder (`auto`) argument, a `decltype`, a pointer to member, and an unnamed or function-local type. A `noexcept(...)` condition inside a template argument is not evaluated either, so `Box<void () noexcept>` against `Box<void () noexcept(true)>` keeps its finding under `clang`. `compare/same_type_slots.py` answers first and needs no such row, so only the slots it leaves open depend on this. CastXML has the rows only when its Clang join runs, and a snapshot stored by an earlier version has none. In each case the finding stays as it was before the rows. Owner: `extract/headers/clang/`.
`false-positive` — such a respelling gates at exit 4.
<!-- no-canary: each omission is the conservative answer; tests/test_canonical_slot_types.py::test_a_real_change_next_to_a_respelling_is_kept pins the attributed alias -->

#### An attribute on a typedef hides what the typedef names (2026-12-25)

**Status (2026-12-25): OPEN, narrowed.** Every producer now records the type each declaration slot names (`abicheck.resolved_slot_types`), so a respelling through a plain alias is no change. An alias with one `aligned(N)` also records its alignment (slot `alignment`), so gaining, losing or changing it is `type_alignment_changed` in every lane. What stays unrecorded is `address_space`, `may_alias`, a bare `aligned`, and for CastXML an alignment written as an expression (`aligned(1 << 6)`), because only the attribute's text is read there. A typedef with any attribute that is not inert records no type, so a respelling through it stays `func_params_changed`, and one of the unrecorded attributes added to an alias that both sides spell the same way gives no finding. CastXML also omits `address_space` from a directly spelled pointee (GCC ignores it for C on x86-64). Clang writes the alignment of a typedef into DWARF only from version 5, so in its DWARF 4 output a slot that names a typedef stays judged by its spelling. Owner: `extract/headers/`, `extract/dwarf_slot_types.py`.
`false-positive` on a respelling with the same attribute, `false-negative` on an unrecorded attribute added to an unchanged alias.
<!-- canary: tests/test_known_gap_canaries_header_backends.py::test_a_bare_aligned_added_to_an_alias_reads_as_no_change -->

#### A C record placed in reserved bytes is unproven without headers (2026-12-25)

**Status (2026-12-25): OPEN.** `int reserved[4]` that becomes a named field of the same bytes is `used_reserved_field` when the new field needs no construction and travels in the same registers. For a nested record that takes a record known to be C or trivially copyable. A header parse states the language; a debug-only snapshot does not carry it, so `struct pair p` in the reserved bytes of a C library stays `type_field_removed`. The scalar, pointer and array forms are proven in every lane. Owner: `compare/reserved_space.py`; closing it needs the unit language from DWARF on the snapshot.
`false-positive` — a compatible use of reserved bytes reads `BREAKING` from debug information alone.
<!-- canary: tests/test_common_data_edit_clients.py::test_a_record_in_reserved_bytes_is_a_break_without_headers -->

#### A field packed on its own looks unpacked without headers (2026-12-27)

**Status (2026-12-27): OPEN, producer limit.** `struct { int n __attribute__((packed)); char reserved[4]; }` has alignment 1, and turning the reserved bytes into `int x` raises it to 4. GCC and Clang write the same DWARF for `n` with and without the attribute, since its offset and size do not change, and they state no alignment of the record. From debug information alone the edit is the ordinary use of reserved bytes, so it is `used_reserved_field`. To refuse it would refuse every such use in this lane. With headers the alignment is stated and the edit is `type_alignment_changed`. Owner: `compare/reserved_space.py`.
`false-negative` — an alignment raised by filling reserved bytes behind a field packed on its own reads `COMPATIBLE` from debug information alone.
<!-- canary: tests/test_common_data_edit_clients.py::test_a_field_packed_on_its_own_hides_an_alignment_change_without_headers -->

#### CastXML does not say which inline namespace a type is in (2026-12-25)

**Status (2026-12-25): OPEN, producer limit.** CastXML gives a type declared in an inline namespace the context of the enclosing namespace. When a result moves from `v1::T *` to `v2::T *` because `inline` moved from `v1` to `v2` and both stay declared, both sides read `T *` and the CastXML lane reports no change of the result. The mangled name shows it for parameters, and Clang and DWARF show it everywhere. Owner: `extract/headers/castxml/`.
<!-- no-canary: the fact is absent from the producer's document -->

#### An `-O2` rebuild of a C++ library that uses `std::string` reads as a risk on gcc, or a break on MinGW (2026-11-08)

**Status (2026-11-09): OPEN, narrowed.** Rebuilding the same `std::string`-using library at `-O2` instead of `-O0` inlines the weak (vague-linkage) `std::` template instantiations the `-O0` build exported. On ELF that noise is fixed (ADR-089 A7: weak `std::`/`__gnu_cxx::` copies and version-covered imports are demoted with a recorded rule, and clang's declaration-only `std::string` DIE no longer fakes `struct_return_convention_changed`). gcc also drops `__stack_chk_fail`, because `-O2` leaves no frame `-fstack-protector-strong` must guard. Since extractor generation 49 the snapshot records every compilation unit's protector setting from its `DW_AT_producer` (`abicheck.cu_stack_protector`), and `policy/stack_canary_provenance.py` demotes a lost canary when every unit on both sides records the protector still on and no weaker; the `c_core` `-m32` placement drop (`g_counter` `0x4010` -> `0x4008`, `exported_object_alignment_reduced` 16 -> 8) is demoted at every evidence level by `policy/address_alignment_bound.py`, since no declared requirement supports it. Two residues remain. (1) **Binary only** (no DWARF, or clang without `-grecord-command-line`), no unit records the flag, so the lost canary keeps its RISK (exit 0) with `confidence: medium` and `review_evidence.note` saying the evidence is weaker (gcc `cxx_stdlib`, and `c_core` at `-m32`). This is the intended answer for that evidence, not a fault in the code. The demotion also requires every exported function to lie in a unit that records its setting, so an object linked without `-g` keeps the RISK; a *non-exported* function from such an object is not checked, and a canary lost only there would still be demoted. (2) MinGW g++ on Windows (libstdc++, PE) still reads BREAKING (`func_removed`, `func_visibility_changed`; v1 corpus, integration windows-latest leg): a PE export directory records no binding, so the coalesced-copy rule has no signal there (ADR-089's PE limit). On macOS (libc++, Mach-O) the rebuild reads `NO_CHANGE`. Under `-D_GLIBCXX_USE_CXX11_ABI=0` from C++20 on, the `-O0` build also exported a weak `std::less<const char*>::operator()`, which kept a RISK on gcc and clang at every evidence level because the customization-point owner (`extract/stdlib_local_origin.py`) took any argument but a bare builtin for a program-defined type. Fixed (2026-11-10): the owner now asks the shared std-scope scanner (`extract/mangled_foreign_template_args.py`) for a proof that only builtins, their pointers/references/cv-qualifications and standard types appear. An unread name stays the library's. Still open: the origin a snapshot records at dump time (`elf_metadata`) attributes a function-local static of such a specialization to the library, and fixing that needs an extractor generation. Found by the config-matrix corpus (`rebuild_optimized`, `cxx_stdlib`). `false-positive`. Owner: `extract/` (PE coalescing evidence).
A GCC 14 MinGW cross-build confirmed that a client linked to the old DLL's exported `std::char_traits<char>::length` carries an import that the new DLL cannot satisfy. The breaking verdict is justified for that client. The open discrepancy concerns the declared-interface client. The i386 ELF binary-only case is covered by the corpus's independent canary-import rule.

<!-- no-canary: the PE corpus strict xfail (abiforge/known.py) and tests/test_rebuild_toolchain_drift_integration.py::test_optimization_rebuild_reads_compatible fail once the residue moves -->

#### A typedef retargeted inside a template argument still reads as a removal plus an addition under headers (2026-10-25)

**Status (2026-10-25): OPEN.** #1812 pairs a header-declared parameter retype into `func_params_changed` when the typedef it names changed target, but `compare/parameter_replacement.py`'s `typedef_target_changed` reads only a spelling that reduces to one name.
`false-positive` — `void f(std::span<V>)` or `void g(const vec<V>&)` with `V` retargeted is reported as `func_removed` + `func_added`, unless the two resolved parameter identities differ. Closing it means resolving each typedef named inside the written spelling, not only the whole spelling.
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_typedef_retarget_inside_template_argument_reads_removed_plus_added -->

#### PE edit corpus diverges from its declared expectations with MinGW (2026-12-31)

**Status (2026-12-31): OPEN.** The [Windows integration run](https://github.com/abicheck/abicheck/actions/runs/52927549938/job/163862361630)
on `d87e27f0d` had 50 GCC and CastXML edit cells with an unexpected verdict or missing diagnostic.
The historical receipt in `research/standard-space/pe-mingw-d87e27f0d.csv` lists every cell.
Reproduce with `ABICHECK_TEST_MATRIX=full` on the Windows runner and select the cell
by its ID in `tests/test_abi_edit_corpus.py::test_edit_produces_declared_ground_truth`.

A mismatch still needs an independent Windows oracle. For instance, an explicit
`ms_abi` can name the default convention, and changing `int` to `long` can leave
the width unchanged. On the other hand, loss of a MinGW auto-export can
invalidate a PE import. Check the actual export and header facts for each
case before changing the detector or its expected result. The full suite
continues to assert each expectation. These rows are outside the Linux
ELF profile.
<!-- no-canary: the full Windows edit matrix directly asserts the expected outcome for each recorded cell -->

#### On PE/COFF a header-only dependency's exported template instances stay in contract (2026-10-26)

**Status (2026-10-26): OPEN.** A PE export directory records no coalesced (COMDAT) definition, so `workflows/dump/dependency_internals.py` reads every PE export as the library's own; ELF `WEAK` and Mach-O weak definitions are read (ADR-089's PE limit).
`false-positive` — On Windows (mingw auto-export, or an MSVC export list), a `-mavx2` against `-mavx512f` rebuild gates on the dependency's hidden friends and template instances; `tests/field_shapes/header_only_dependency_internals` is excluded on `win32` for this reason. [Full write-up](known-gaps/pe-dependency-instances-stay-in-contract.md)
<!-- no-canary: PE/COFF only: needs an MSVC- or MinGW-built DLL with COMDAT template instances -->

#### A toolchain-only rebuild still fails a stated contract's coverage (2026-10-23)

**Status (2026-10-24 at `9513369`): PARTIAL.** #1751 fixed import edges and leaked-dependency symbols; #1770 fixed the binary/toolchain kinds a stated `public` left `UNKNOWN_UNRESOLVED`. Still open: libstdc++ `_ZGTt` transactional-memory clones are not seen as runtime-owned, and runtime exports make the `exports` domain `unmatched_exports` (even for a byte-identical pair). Pinned by shrink-only lists in the toolchain-drift tests.  
`false-positive` — Under a stated `--contract public|exports`, a rebuild from unchanged source with a static libstdc++ or clang `-O0` `std::` instantiations exits 1 on unsuppressible coverage failures. [Full write-up](known-gaps/toolchain-runtime-rebuild-fails-stated-contract-coverage.md)
<!-- no-canary: needs two toolchain versions; already pinned by the shrink-only lists in the toolchain-drift tests -->

#### Below `source`, `TemplateInstanceAbsence` loses the clang-graph instantiation origins (H2a residual, 2026-10-23)

**Status (2026-10-23): OPEN, unobserved.** `compare/detector_inputs.py` declares `surface_graph` as a *tolerated* input of the `functions`/`variables`/`types` detectors: its L2 declaration-node role survives below `source` as `header_declaration_ids`, but `_graph_origins` (the `template_instantiation` nodes' `instantiated_from` + `DECL_INSTANTIATES_TEMPLATE` edges) does not. At `--depth headers`/`build` the rule then proves a vanished specialization's origin from the castxml class-head reading alone, so a specialization only the clang graph could place may read as `type_removed`. The same holds for the graph's own record of a defined class template (`compare/uninstantiated_records.graph_defined_templates`): without it, a dependency's specialization that the headers begin or stop to instantiate reads as changed fields and constructors. `tests/test_depth_metamorphic_examples.py` found no such case in `catalog/cases`. Fix, if one appears: keep the proven `(spelling, origin, pattern)` triples as a second runtime-only L2 fact alongside `header_declaration_ids`, and move the read from `tolerates` to the substitute.
<!-- no-canary: unobserved: tests/test_depth_metamorphic_examples.py found no catalog case that triggers it -->

#### `--lang c++` explicitness not threaded to remaining fan-out callers (l0_export_delta/appcompat); dump/compare fixed

**Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** Closed for dump/compare CLI and the DumpRequest/CompareRequest API. `lang_explicit` is threaded through frontends/cli/commands/dump.py, compare.py, workflows/dump/{native,pe,macho}.py and workflows/artifact/*, and release_member_request.py now carries it too. The scan follow-up is moot (scan was deleted). appcompat and l0_export_delta are unverified. l0_export_delta.py takes a plain `lang: str` with no lang_explicit, so that follow-up looks still open.  
`false-positive` — An explicit `--lang c++` reaches dump/compare, but `l0_export_delta` (plain `lang: str`) and appcompat still guess the language themselves. [Full write-up](known-gaps/lang-c-explicitness-not-threaded-to-remaining-fan-out-callers.md)
<!-- no-canary: internal plumbing of l0_export_delta/appcompat; no reduced CLI input shows a different answer -->

#### A compatible-but-ambiguous opaque redeclaration set (`class H; struct H;`) that later gains a same-key COMPLETE definition still produces a false `SOURCE_LEVEL_KIND_CHANGED` — investigated, not fixed (Codex review, PR #719, fourth follow-up round on this same area)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** grep for kind_ambiguous in abicheck/ finds nothing, so RecordType has no provenance for an ambiguous forward-declaration kind.  
`false-positive` — `class H; struct H;` followed by a complete definition produces a false `SOURCE_LEVEL_KIND_CHANGED`, because `RecordType` keeps no provenance for an ambiguous forward-declaration kind. [Full write-up](known-gaps/a-compatible-but-ambiguous-opaque-redeclaration-set-class-h.md)
<!-- no-canary: needs a three-version header history with an ambiguous class/struct redeclaration; not yet reduced -->

#### A pre-fix clang-backend baseline compares against a post-fix candidate as a wave of `FUNC_BECAME_INLINE` — no reliability flag guards `Function.is_inline`

**Status (re-verified 2026-10-12): PARTIAL FIXED — see [ADR-081](adr/081-inline-fact-reliability-and-producer-generation.md).** Stale header-backend `is_inline` values now decline the transition, recorded as `inline_facts_reliable`. A baseline re-saved by a pre-change build still reads as reliable until re-dumped.  
`false-positive` — A baseline from the pre-fix clang backend compared against a post-fix candidate reports a wave of `FUNC_BECAME_INLINE`; no reliability flag gates `Function.is_inline`. [Full write-up](known-gaps/a-pre-fix-clang-backend-baseline-compares-against-a-post-fix.md)
<!-- no-canary: residual needs a baseline re-saved by a pre-ADR-081 build, which the current dumper cannot produce -->

#### type_base_changed declines on incomplete bases facts but still fires on a PRESENT-but-empty capture gap

**Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** The vtable half is fixed. compare/base_class_diff.py:36-71 diff_bases now gates bases_fact/virtual_bases_fact through compare_facts and declines when a side is NOT_COLLECTED/FAILED/PARTIAL. A PRESENT-but-empty capture gap can still fabricate type_base_changed, as the entry describes. The one shape a header scan produced is closed (2026-12-25): CastXML records a system class-template specialization the header only names as opaque with an empty base list, and `compare/template_instance_absence.py` no longer compares it with the complete one.  
`false-positive` — `type_base_changed` now declines on NOT_COLLECTED/FAILED/PARTIAL bases facts, but a PRESENT-but-empty capture gap still fabricates the finding. [Full write-up](known-gaps/type-base-changed-declines-on-incomplete-bases-facts-but-still.md)
<!-- no-canary: needs a PRESENT-but-empty bases capture of a complete record, which no current extractor produces; only a hand-built snapshot shows it -->

#### Type reachability (direct vs. transitive stdlib references) — computed and wired into `diff_types.py`'s RecordType-based detectors; enum/typedef paths remain unwired

**Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** type_reachability.py is wired into the RecordType detectors (diff_types_surface.py and others), but the enum paths of diff_types.py still call _is_non_abi_surface_type(e.name) directly, as the entry says. Presence no longer depends on it (2026-12-25): `compare/dependency_presence.py` keeps a record, enum or typedef a system header declares out of the added and removed findings.  
`false-positive` — Direct-vs-transitive stdlib reachability is wired into the `RecordType` detectors only; enum and typedef paths still use the bare-name non-ABI-surface check. [Full write-up](known-gaps/type-reachability-direct-vs-transitive-stdlib-references.md)
<!-- no-canary: internal code path (enum detectors call the name heuristic directly); no reduced input shows a different answer -->

#### A system typedef only one DWARF side mentions still reads as removed or added (2026-12-25)

**Status (2026-12-25): OPEN, narrow.** Whether the library uses `uint32_t` is not whether it declares it, so the header lanes no longer report such a typedef when its last use goes (`compare/dependency_presence.py`, from the origin the front end records). A DWARF-only snapshot records no declaring header for a typedef, and the name alone does not prove who declares it, so the finding stays, as RISK. Closing it needs `DW_AT_decl_file` read for typedefs and mapped to a header origin.  
`false-positive` — `size_t n` respelled to `unsigned long n` adds a `typedef_removed` risk finding under DWARF alone; the exit code is 0.
<!-- no-canary: reported as RISK by design while the origin is unread; nothing gates on it -->

#### Closure-parameterized non-ctor functions still churn (func_params_changed) on lambda line shifts; '?' ctor param unexplained

**Status (re-verified 2026-10-12 at `b694ccc2f`): PARTIAL.** Type-level marker fix, ctor/dtor binary-evidence fix and L5 declaration_renamed fix (model.graph_identity.closure_location_free_identity) are recorded as landed. Non-ctor func_params/return churn on an inserted unrelated closure is fixed for exported symbols (`compare/closure_respelling.py`). Still open: the same churn on unexported/inline declarations (`make_guard`, template members, synthetic ctor keys; fails closed, decision proposed in ADR-083 D1), `exported_not_public` noise on identical builds (ADR-083 D2), the mangled-only surface filter gap, and residual (2), the literal '?' ctor parameter (not reproduced on any dump in this work).  
`false-positive` — Non-ctor functions parameterized over a lambda churn when an unrelated closure is inserted earlier in the header; fixed for exported symbols. Still open: inline/unexported declarations and identical-build `exported_not_public` noise (both decisions proposed in ADR-083), the literal `?` ctor parameter (not reproduced), and the mangled-only surface filter gap. [Full write-up](known-gaps/closure-parameterized-non-ctor-functions-still-churn-func.md)
<!-- no-canary: remaining items await ADR-083 rulings; the '?' parameter was not reproduced -->

#### The L5 source graph's own node identities are never renumbered alongside the flat snapshot's closure markers (Codex review on PR #868, fresh evidence)

**Status (2026-10-31): PARTIAL — fixed for every snapshot written from now on; residual for older baselines.** `storage/closure_graph_renumber.py` renumbers the graph's node ids, labels, edge endpoints and attributes with the flat fields' ordinals, on the dump path and on load (a stored graph on its first decode, so ADR-062 D18 laziness is kept). A graph-only closure is numbered after its group's flat ordinals, so the graph never moves a flat ordinal. Residual: a baseline written before this fix whose flat fields are already in `#N` form but whose graph still spells `:line:col` cannot be reconciled (the flat coordinates are gone), so its graph closures are numbered as graph-only.
`false-positive` — a pre-fix baseline's graph closures can still be numbered differently from its flat ones. [Full write-up](known-gaps/the-l5-source-graphs-own-node-identities-are-never-renumbered.md)
<!-- no-canary: residual needs a pre-fix baseline, which the current dumper cannot produce -->

#### Declared-header order is still load-bearing because the driver TU is sequential

**Status (2026-10-12): PARTIAL.** A reorder of a header set is now comparable when both dumps prove the canonical order (ADR-082). Still refused: an unproven declared order, and a macro/pragma leak that changes no declaration (not visible to the witness). The scope-confirmed header growth waiver landed (comparability.py:845,1298 reference _header_sequence_is_scope_confirmed_growth). Still open: the sequential aggregate driver TU itself, so reordering an existing header still refuses. Canonical sorting of the driver TU is measured unsound; the remaining options are in ADR-082.  
`false-positive` — The scope-confirmed header-growth waiver landed, but the aggregate driver TU is still sequential, so reordering an existing header refuses the comparison. Sorting the driver TU is measured unsound (it breaks a valid declared order); removing the refusal alone reports a false BREAKING. [Full write-up](known-gaps/declared-header-order-is-still-load-bearing-because-the-driver.md)
<!-- no-canary: refusal is the deliberate safe answer pending ADR-082's remaining options; sorting was measured unsound (see Do not re-attempt) -->

#### Export-loss ownership: inline-copy proxy and template-specialization owner remain open (see export-loss-ownership-root-cause.md)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** This is a pointer stub to export-loss-ownership-root-cause.md. It still lists two open items: is_inline is used as a proxy, and there is no Itanium type decoder for specialization owners. Not re-verified in code beyond that.  
`false-positive` — Export-loss ownership still uses `is_inline` as a proxy for an inline copy and has no Itanium decoder for template-specialization owners; see `export-loss-ownership-root-cause.md`. [Full write-up](known-gaps/export-loss-ownership-inline-copy-proxy-and-template.md)
<!-- no-canary: pointer stub; each residual is tracked in its own write-up -->

#### Class-template specialization a new header stops enumerating keeps `type_removed` when its origin is unproven (narrowed)

**Status (2026-10-21): NARROWED.** A class-template specialization the new header stops instantiating is no longer reported as removed while the pattern it was instantiated from is still declared. That pattern is either the primary template or a partial specialization. Its members are judged by the new export table (`compare/template_instance_absence.py`). The origin comes from castxml's declaring line or from the clang header graph's AST structure (`buildsource/template_class_origin.py`), which also covers a macro-produced class-head and a partial specialization. Still open, each as a residual false positive:
<!-- no-canary: residual false positives listed in the write-up need specific macro/partial-specialization fixtures not yet reduced -->
- an old snapshot with neither origin record;
- a dump made without clang;
- a dropped explicit instantiation (`template struct Box<double>;`).

`false-positive` — Such a specialization still reports `type_removed` and its members' removals when no producer proved its origin: an old snapshot from before this change and schema v61, a dump without clang (macro-produced class-head, partial specialization), or an explicit instantiation the new header drops. [Full write-up](known-gaps/class-template-specialization-members-a-new-header-stops-enumerating.md)

#### Explicit function and variable instances: removal is castxml-blind and class-scope-ambiguous (2026-10-25)

**Status: NARROWED** (2026-10-25). An explicitly dropped function or static member is a removal on the clang header backend; castxml and two-instances-in-one-TU cases still take the export-loss or unsupported path. [Full write-up](known-gaps/explicit-function-and-variable-instances-removal-is-castxml-blind.md)
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_castxml_dropped_explicit_function_instance_is_not_a_removal -->

#### MinGW toolchain headers are not classified as dependencies (2026-09-23)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** abicheck/extract/declaration_provenance.py:270 _is_toolchain_compiler_include_dir still recognises only lib/gcc/<triple>/<ver>/include, lib/clang, and castxml layouts. provenance.py has no handling for MinGW's <prefix>/<triple>/include.  
`false-positive` — Toolchain include detection knows GCC/clang/castxml layouts but not MinGW's `<prefix>/<triple>/include`, so MinGW headers are not classified as dependencies. [Full write-up](known-gaps/mingw-toolchain-headers-are-not-classified-as-dependencies-2026.md)
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_mingw_triple_include_tree_is_not_a_toolchain_dir -->

#### The clang JSON header backend records no resolved type identities, so a same-leaf record stays `UNKNOWN_UNRESOLVED` under `--contract public` (2026-10-01)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** grep for type_identities under abicheck/extract/headers/clang/ finds nothing, so the clang backend still records no identities.  
`false-positive` — The clang JSON backend records no `type_identities`, so a same-leaf record stays `UNKNOWN_UNRESOLVED` under `--contract public`. [Full write-up](known-gaps/the-clang-json-header-backend-records-no-resolved-type.md)
<!-- no-canary: needs two same-leaf records in different scopes reaching one contract decision; not yet reduced to a CLI fixture -->

#### A library's own `_Float128` API has no correct mangled name from castxml

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** unverified: castxml mangling was not run. The entry records the defect as an unresolved castxml limitation: _Float128 functions read as not exported.  
`false-positive` — Unverified: castxml gives a library's own `_Float128` functions no correct mangled name, so they read as not exported. [Full write-up](known-gaps/a-librarys-own-float128-api-has-no-correct-mangled-name-from.md)
<!-- canary: tests/test_known_gap_canaries_extraction.py::test_castxml_float128_function_is_unmangled_and_read_as_not_exported -->

#### Renaming a Rust crate changes every crate-qualified type name, so an unchanged C surface reads `API_BREAK` on the DWARF path (2026-10-15)

**Status (2026-10-15): OPEN.** Header mode is clean; DWARF mode reports each type as removed and re-added under the new crate name.
`false-positive` — A crate rename with the same C ABI gives `API_BREAK` on DWARF-only compares, because DWARF type names are crate-qualified. [Full write-up](known-gaps/crate-rename-changes-rust-type-identity.md)
<!-- no-canary: needs a Rust toolchain (cargo) to build the renamed crates -->

### Performance

#### Snapshot write peak

`perf` — Writing a snapshot builds the largest section's encoded tree whole (A2.2's record-level remainder).

- [Snapshot write still builds the largest section's tree whole](known-gaps/snapshot-write-still-builds-the-whole-document-tree.md)  
  **Status (2026-10-31): NARROWED.** Sections are encoded and written one at a time (550 -> 286 MiB on a two-section synthetic); a binary-only dump is one section, so its peak barely moves (39.8 -> 37.1 MiB).
  <!-- no-canary: peak-memory residual; measured by scripts/bench_release_memory.py, not assertable as a unit test -->

#### Bundle and multi-library memory

`perf` — Two retention costs on the multi-library path: `read_bundle_facts_package` holds raw JSON and decoded snapshots together, and every member snapshot stores its own copy of the shared header evidence. (`--bundle-facts-out` pinning OLD snapshots per member is closed, see the [archive](archive/known-gaps-closed.md).)

- [`bundle_facts_store.read_bundle_facts_package` holds a bundle's raw JSON and its decoded `AbiSnapshot`s concurrently at peak](known-gaps/bundle-facts-storeread-bundle-facts-package-holds-a-bundles-raw.md)  
  **Status (re-verified 2026-10-09 at `456989f`): OPEN.** abicheck/storage/import_bundle_facts.py:597 export_bundle_facts still returns one whole dict[str, Any] document (no streaming form). It is bounded by DEFAULT_MAX_BUNDLE_DECODED_BYTES, as the entry notes.
  <!-- no-canary: peak-memory residual, bounded by DEFAULT_MAX_BUNDLE_DECODED_BYTES; measured, not asserted -->
- [The release public surface is acquired once, but each member snapshot still stores its own copy of the header evidence](known-gaps/the-release-public-surface-is-acquired-once-but-each-member.md)  
  **Status (re-verified 2026-10-09 at `456989f`): OPEN.** The per-member header evidence is still stored once per member. abicheck/storage/import_bundle_facts.py:107 still has _BUNDLE_FACTS_SCHEMA_VERSION = 3, so it still refuses schema 4.
  <!-- no-canary: storage-size residual (per-member header copies); measured, not asserted -->

#### Interpreter startup dominates a small-input CLI run

**Status (2026-11-08): PARTIAL.** Root command implementations now load on demand.
Fresh-process version and root-help tests assert that the comparison pipeline
is absent from `sys.modules`; help summaries come from the shipped command
source, with a real-command fallback when source cannot be read. Root help,
version and selected-command help were checked byte-for-byte against the
previous entry point. A complete small comparison still imports the detector
pipeline; this change does not eliminate that cost.
[Original write-up](known-gaps/interpreter-startup-dominates-a-small-input-cli-run.md)
<!-- canary: tests/test_performance_boundaries.py::test_cold_cli_does_not_import_analysis_pipeline -->

#### The `clang -M` include-graph pass

`perf` — The include pass is memoized per process only: it is never persisted across runs, never batched, and a warm AST cache does not shorten it.

- [The `clang -M` include-graph pass is per-header and cached only in-process, never across runs](known-gaps/the-clang-m-include-graph-pass-is-per-header-and-cached-only-in.md)  
  **Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** abicheck/buildsource/header_include_memo.py now holds a process-wide memo, keyed in header_graph.py:635-650, so release members and sides no longer re-run the same clang -M set. Still open: the memo lives only in-process (never persisted across runs), and nothing batches per-header invocations.
  <!-- no-canary: performance residual (no cross-run persistence); measured by scripts/check_l2_cli_perf.py -->
- [The `clang -M` include pass is unaffected by a warm AST cache — confirmed at `--repeat 3`](known-gaps/the-clang-m-include-pass-is-unaffected-by-a-warm-ast-cache.md)  
  **Status (re-verified 2026-10-09 at `456989f`): OPEN.** header_include_memo.py is a process-wide memo with no persistent/AST-cache tier, so a new run still recomputes the include graph whatever the warm AST cache holds.
  <!-- no-canary: performance residual; measured at --repeat 3 by scripts/check_l2_cli_perf.py -->

#### A directory `compare` feeds the union `-H` set to every member again: per-member header narrowing was reverted (2026-10-12)

**Status (2026-10-12): OPEN, reopened.** The narrowing from #1554 (`882482c47`) is reverted. It gave each release member the headers its exported names appeared in, decided per side. On a real oneDAL release (2026.0.0 to 2026.1.0, four members) three members stopped being compared: one got a header subset that did not parse (castxml exit 1), and two were refused as NOT_COMPARABLE because each side's assignment followed that side's exports and header set (scope_fingerprint mismatch). The release exit moved from 4 to 16. The union operand is back, and the release gate is again the one that was proven.
`perf` — Every member still parses the whole union `-H` set, so release header work grows with members x headers, and a type from one member's header is parsed by its siblings too. The verdict half is closed: a type that a member's own exports prove unreachable is recorded out of that member's contract, and it gates only through a sibling that reaches it (see the [archive](archive/known-gaps-closed.md)).
<!-- no-canary: the union operand is the proven safe answer after a revert; the residual is cost, measured on a real oneDAL release -->

Do not re-attempt token-claiming. A header's export tokens cannot tell whether it is self-contained: the umbrella header that supplies a prelude is an includer, not an include, so an include-closure does not recover it. Per-side assignment is also not symmetric, so the two sides parse different surfaces. A retry needs include-graph evidence, one assignment shared by both sides, and a castxml failure that is recorded as a FAILED fact, never a silent fall-back. [Full write-up](known-gaps/a-directory-compare-s-per-member-header-narrowing-is-elf-only.md)

#### Multi-library L2 compare scales quadratically with library count

`perf` — Memoization landed (scaling budget 1.7). Step 2 was reverted on 2026-10-12, so every member walks the union header set again; the scaling budget has not been re-measured since the revert.

- [Multi-library L2 compare scales quadratically with library count](known-gaps/multi-library-l2-compare-scales-quadratically-with-library-count.md)  
  **Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** The memoization landed: the libraries budget is 1.7 in scripts/check_l2_scaling_perf.py:103 and header_scan_memo/include memo exist. Still open: every member walks the union header set and runs the per-member field parse (step 2 of entry 73).
  <!-- no-canary: scaling residual; gated as a growth exponent by scripts/check_l2_scaling_perf.py -->

#### A member's peak memory is the clang JSON AST, not the header graph (2026-09-19)

**Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** The 'currently ungated' clause is closed: scripts/check_header_graph_perf.py:267 defines MEMORY_METRICS attach_peak_rss_mib/attach_end_rss_mib. The peak from materialising the clang JSON AST is still open, and the empty-list reduction is a recorded negative result.  
`perf` — A member's attach peak is the clang JSON document plus its parsed tree, not the header graph; the memory metrics are now gated, the peak itself is not reduced. [Full write-up](known-gaps/a-members-peak-memory-is-the-clang-json-ast-not-the-header.md)
<!-- no-canary: peak-memory residual; gated by scripts/check_header_graph_perf.py MEMORY_METRICS -->

#### Python-level AST walks, the side boundary and the snapshot cache dominate large runs (2026-10-11)

**Status (2026-10-11): OPEN.** Location-pass, cache trace and cache write switch landed; threads-on-free-threaded, a faster `json_compact` and pickle protocol 5 were measured on oneDAL and rejected; walk fusion is smaller than profiled (cProfile ~7x); closure renumbering after scoping and the cold GIL member-parallelism A/B remain.  
`perf` — The clang JSON tree is walked at least eight times in Python, snapshots are pickled across the side boundary, and populating the snapshot cache costs ~30 % wall on a 28-member release. [Full write-up](known-gaps/python-level-ast-walks-side-boundary-and-cache-costs.md)
<!-- no-canary: performance residual measured on oneDAL; no assertable unit -->

#### The largest C++ header sets still take minutes and most of 16 GB (2026-12-29)

**Status (2026-12-31): PARTIAL.** Every library of a 100-package conda-forge set now completes with headers on 4 cores and 16 GB (OpenBLAS only with one of its own conflicting headers excluded). The largest stay slow, cold, both sides live: protobuf 1174 s and 9.9 GB, gRPC 452 s and 10.1 GB, Arrow 391 s and 9.1 GB, google-cloud 270 s and 6.8 GB (1352, 593, 468 and 549 s before template chains were cut on 2026-12-30). From debug info alone, GDAL takes 585 s and 6.5 GB and writes a 296 MB JSON report of 19,054 changes (714 s and 986 MB before the 2026-12-30 spelling search and report change); about half of that is reading DWARF. Intel SVS (three header directories) takes 538 to 574 s and 10.9 GB: both sides fit on 16 GB together since 2026-12-31 (983 s before, one after the other), and with less free memory they still take turns. A oneMKL release directory of 28 libraries takes 724 s and 4.4 GB (2300 s and 9.7 GB before).  
`perf` — A sampled profile of one gRPC side is flat: no function holds more than a few percent. The cost is many passes over standard-library declarations, the CastXML and clang runs themselves, and reading them. Garbage collection is about 6%. The memory gate runs protobuf's two sides one after the other.
<!-- no-canary: performance residual; needs the released packages, which are not in the repository -->

### Hygiene

#### The failed-fact x format matrix covers the pair report only (2026-11-13)

**Status (2026-11-13): OPEN.** `tests/test_report_failed_fact_visibility.py` renders every subset of five incomplete-analysis facts (a `failed`/`blocked`/`not_collected` snapshot section, a comparison forced through as not comparable, a partial contract coverage, a `NOT_EVALUATED` finding, an unresolved public surface) into every format a *pair* `compare` writes (JSON, SARIF, HTML, JUnit, review, terminal, full and root-cause Markdown, `--stat`, and the Action comment/job summary). Each format reads them from `report/analysis_caveats.py`. Not yet covered by the same matrix: the release (directory/package) family (`report/render_release_report.py`, whose own failed facts are `bundle_analysis_errors` and failed members), the `compare --no-baseline` audit report, and `aggregate`. Two related limits stay as they are because changing them needs a schema or ADR decision: the JSON report carries the raw facts but not the derived caveat list (an `analysis_caveats` field would be an additive `compare_report` schema change with its version bump), and a run forced through `--diagnostic-comparison` still exits by its verdict (exit `0` for `NO_CHANGE`), which ADR-050 documents as a tentative diff; every format now qualifies it as not a compatibility claim.
`hygiene` — the release, no-baseline and aggregate formats have not been checked against the failed-fact matrix, so one of them could still show a failed fact in one format and drop it in another.
<!-- no-canary: the gap is a missing test over three more renderer families, not a rendered answer to pin; each needs its own multi-member fixture -->

#### The Python 3.15 full-suite lane intermittently hangs until its job timeout (2026-11-09)

**Status (2026-11-09): OPEN.** A `python-compat.yml` `full-suite (py3.15, shard K/3)` job occasionally runs to its 40-minute `timeout-minutes` instead of finishing in its usual 13–16 minutes, in a different shard each time; a re-run passes. Seen twice on #1961's heads, e.g. run 42590529459 attempt 1, job 129070881737 (shard 3/3). 3.13, 3.14 and 3.15t run the same tests without it. The cause is not established. What is known: that job's log was never stored (the logs API returns 404), its suite step was still `in_progress` when the job closed 45 minutes after it started, and pytest-timeout's 600 s per-test valve (`timeout_method` signal) named no test. A normally timed-out job marks its step cancelled and keeps its log, so either the runner stopped responding, or the hang was somewhere a SIGALRM handler cannot run (a main thread blocked in C, the xdist controller, session teardown). Two local full 3.15.0b4 runs at `-n 4` on a 16 GB, 4-CPU host did not hang (21 and 20.5 min; the lowest available memory seen in the first was 8.9 GB). Since this entry, both 3.15 lanes run the suite with three diagnostics, each firing before the next one up: `faulthandler_timeout=540` dumps every thread's Python and C stack from a C watchdog, `timeout_method=thread` kills just the stuck xdist worker (xdist then reports `worker crashed while running <test id>`), and a 30-minute shell `timeout --signal=ABRT` dumps every process's stacks if the hang is outside a test. The log and JUnit are uploaded with `if: always()`. `tests/test_python_compat_workflow.py::test_a_hang_is_diagnosed_inside_the_job_budget` pins that ordering. The next hang should name its test, or, if no artifact appears at all, point at the runner. Prime suspects for that next log: a fork from a multi-threaded xdist worker (`workflows/side_isolation.fork_child`, `workflows/keyed_process_pool`) inheriting a lock held by another thread, and a thread blocked in C. py-spy cannot read 3.15 (`agent-guide/performance.md`), so faulthandler is the dump. Owner: `.github/workflows/python-compat.yml` (diagnostics); the root cause is unowned until a dump names it.
`hygiene` — a required PR lane fails at random after 40 minutes, so a re-run is needed and the run itself proves nothing.
<!-- no-canary: intermittent CI-runner hang that did not reproduce locally; a canary would be flaky by construction -->

#### The catalog evidence-monotonicity gate compares Debug binaries against Release ones (2026-11-06)

**Status (2026-11-06): OPEN.** `tests/catalog_kind_parity.py` gate A pairs the `debug-headers` lane (Debug build) with `build-source` (Release build with debug info), so a kind that only the Debug binary carries (an `-O0` out-of-line instance, a different libc/libstdc++ import set, a NEEDED entry) reads as "lost when build/source evidence was added" although the two lanes compared different binaries. case114/116 carry `lane_kind_exceptions` saying exactly that, and the 2026-11-05 recheck confirmed with `readelf -d` that case114's Debug v1/v2 differ in `NEEDED libc.so.6` while Release v1/v2 do not. Closing it means pairing `build-source` with `release-headers` (same Release binaries, no build/source), which `validate_examples.py` already supports but the catalog nightly does not run, and judging Debug vs Release as its own axis; the Debug/Release exceptions would then go stale and be deleted. `hygiene` — the gate's exceptions document a build-mode difference, not an evidence loss, and a real loss masked by one would be missed.
<!-- no-canary: needs the catalog nightly's lane artifacts; the gate fails on each exception once it goes stale -->

#### A live release capture is not byte-reproducible run to run: member dict key order varies (2026-11-01)

**Status (2026-11-01): OPEN.** Found while measuring the `--bundle-facts-out` spool. Two `compare --bundle-facts-out` runs of one unchanged revision (`8eb4d128a`) over one compiled six-member fixture (`scripts/bench_release_memory.py --members 6 --apis 1800 --records 40`) wrote JSON documents that are equal as JSON values but not as bytes: 72 objects listed their keys in a different order, six per member, among them `elf.versions_required`, `dwarf.structs`, `dwarf.base_types`, `dwarf_advanced.calling_conventions`, `ast_toolchain` and `contract.profile_fields`. The cause is in extraction, upstream of every writer, and not established: some of those maps are built in an order that varies between runs. The writer is deterministic over fixed snapshots (`tests/test_bundle_facts_out_spool.py`, `tests/test_bundle_facts_streaming_write.py`). This settles the question the closed `--bundle-facts-out` retention entry left unverified (it suspected `surface_graph` ordering): the nondeterminism predates that work and is not confined to `surface_graph`. The two archive-form documents from the same runs happened to be byte-identical, so one pair of equal archives proves nothing either way.
`hygiene` — A stored baseline's `stored_sha256` can differ between two captures of the same release, so a digest comparison reads a no-op re-capture as a change.
<!-- no-canary: nondeterministic key order that appears only across processes at six-member scale; a canary would be flaky by construction -->

#### Release report: live and stored operands render different documents

**Status (2026-10-25): PARTIAL — closed for the document shape; the stored JUnit and refused formats below remain.** A stored `BundleFacts` comparison renders the live release document: its JSON is the live release document (release schema 2.5), and JSON, Markdown, JUnit, `oneline` and HTML all come from one live-shaped evaluation of the stored facts (`tests/unit/report/test_release_document.py`, `tests/test_cli_compare_stored_release_parity.py`). Fields a stored comparison cannot compute are explicit `unavailable` markers with a reason, and its receipt is marked `reconstructed_from_stored_facts`. Remaining limits, named rather than hidden: the stored JUnit omits the passing testcase for each unchanged symbol (no old-side inventory); `output.view` `show=`, `sarif` and `review` stay refused for a stored OLD_INPUT.  
`hygiene` — Closed: the stored document now carries the live release shape (schema 2.5, breaking for the stored document). [Full write-up](known-gaps/release-report-live-and-stored-operands-render-different-documents.md) [Full write-up](known-gaps/release-report-live-and-stored-operands-render-different-documents.md)
<!-- no-canary: remaining limits are named refusals and an omitted passing testcase, deliberate until an old-side inventory exists -->

#### A one-sided release member with a damaged native body reads as unmatched (2026-11-01)

**Status (recorded 2026-11-01): OPEN.** A one-sided member that no reader recognizes by content is now `failed` (archive: "An unreadable NEW-only release member..."). The probe reads the format only, so a file with valid ELF, PE or Mach-O magic and a truncated or corrupt body is never extracted when it has no counterpart, and still reads as `not_supplied`. Paired, it fails at extraction as before.
`hygiene` — A one-sided member whose native image is damaged is reported as one-sided rather than unreadable; closing it needs a bounded structural parse of unmatched native members. [Full write-up](known-gaps/a-one-sided-member-with-a-damaged-native-body-reads-as-unmatched.md)
<!-- no-canary: needs a corrupt-body ELF fixture inside a two-sided directory run; not yet reduced -->

#### Public-surface graph: surface_graph vs L5 header_graph node-id namespaces not unified; type_reachability stdlib query unmigrated

**Status (re-verified 2026-10-09 at `456989f`): PARTIAL.** The traversal half is superseded: the closure walk moved to policy/public_surface_closure.py. Still true: abicheck/type_reachability.py is unmigrated, and the compare/surface_graph.py and header_graph node-id namespaces are not unified.  
`hygiene` — The closure walk moved to `policy/public_surface_closure.py`, but `type_reachability.py` is unmigrated and the surface-graph and header-graph node-id namespaces are still separate. [Full write-up](known-gaps/public-surface-graph-surface-graph-vs-l5-header-graph-node-id.md)
<!-- no-canary: internal node-id namespace split; no user-visible wrong answer to pin -->

#### The weekly `Mutation testing` scheduled lane (`.github/workflows/mutation.yml`, job `mutmut (detector core)`) can outgrow its own job timeout before producing a receipt — investigated, partially mitigated, not fully fixed

**Status (re-measured 2026-11-13 at `509cb0d`): PARTIAL.** The lane is split into 16 shards, but `mutation-baseline.json` has never been committed, so drift never gates: the weekly run of 2026-11-09 (run `42650485644`) finished 10 of 16 record shards and 6 hit the 20,700 s mutmut cap (shard 12 measured 194 of its 3,673 mutants), and the gate refuses a baseline that does not partition `only_mutate`.  
`hygiene` — No mutation baseline is committed, so the weekly lane records instead of gating drift; shards are balanced by mutant count, not test cost, and 6 of 16 overrun the job ceiling. Bootstrap path in the [full write-up](known-gaps/the-weekly-mutation-testing-scheduled-lane.md).
<!-- canary: tests/test_mutation_workflow_contract.py::test_no_mutation_baseline_is_committed_yet -->

#### `compare`'s migrated cross-source checks drop `--since`'s changed-path confidence boost

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** workflows/cross_source_hygiene.py:360 is still `def compute_cross_source_evolution(old, new)` with no changed_paths parameter, and checker.py has no changed_paths.  
`hygiene` — `compute_cross_source_evolution` takes no changed paths, so `compare --since` loses the changed-path confidence boost the old scan path applied. [Full write-up](known-gaps/compares-migrated-cross-source-checks-drop-sinces-changed-path.md)
<!-- no-canary: a confidence boost that is not applied; needs a git-history fixture with changed paths, not yet reduced -->

#### `compare --depth binary` skipping matrix-wide `--sources`/`--build-info` is tested only on snapshot operands, which cannot prove it

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** tests/test_scenarios.py:653 test_sc_scan_binary_depth_matrix_args was revived, but per docs/contribute/usecase-registry.yaml:1040-1055 it runs on stored JSON snapshots (tests/scenarios/ci_gating.yaml:120), so it cannot tell 'binary depth skipped collection' apart from 'snapshot inputs always skip it'.  
`hygiene` — The only test runs on stored JSON snapshots, which always skip collection, so it cannot prove that `--depth binary` skips matrix-wide `--sources`/`--build-info`. [Full write-up](known-gaps/compare-depth-binary-skipping-matrix-wide-sources-build-info-is.md)
<!-- no-canary: test-coverage gap (the scenario runs on stored snapshots); the gap is the missing test itself -->

#### ADR-061 gap F: nested `buildsource`/`impact` modules still carry no disposition

**Status (re-verified 2026-10-25): PARTIAL, narrowed.** The compat/* modules are gone. `impact/use_case_impact.py` is deleted (reachability moved to `policy/use_case_reachability.py`), and `buildsource/fact_set.py` and every remaining `impact/*` module (`assessment`, `consumer_graph`, `correlation`, `engine`) are now classified in `architecture/modules.yaml`. Still with no `architecture/*.yaml` entry: `buildsource/build_evidence.py`, `build_output.py`, `evidence_policy.py`, `merge_support.py` and `source_graph.py`.  
`hygiene` — Five nested `buildsource/` modules (`build_evidence.py`, `build_output.py`, `evidence_policy.py`, `merge_support.py`, `source_graph.py`) have no ADR-061 disposition in `architecture/*.yaml`. [Full write-up](known-gaps/adr-061-gap-f-nested-buildsourceimpact-modules-still-carry-no.md)
<!-- no-canary: architecture-ledger debt; check_architecture.py owns the module dispositions -->

#### `internal_leak` is now four `compare/` modules, but its test module is still grandfathered above the test cap (ADR-061 migration, 2026-10-22)

**Status (2026-10-22): PARTIAL.** The physical move and split landed: the detectors are in `compare/internal_leak.py`, the layout walk in `compare/internal_leak_paths.py`, the call-graph walk in `compare/internal_leak_graph.py`, and the subject classification in `compare/internal_leak_names.py`. Each is under the 800-line cap, and nothing re-exports from the old root path. Still open: `tests/test_internal_leak.py` (1933 lines) remains above the 1200-line test cap on its `no_growth` record.  
`hygiene` — the leak rule is owned by `compare/` as four modules, but its main test module is still a `no_growth` grandfather and has not yet been split by behavior axis. [Full write-up](known-gaps/internal-leak-is-now-four-compare-modules-but-its-test.md)
<!-- no-canary: file-size debt; the no_growth record in architecture/debt.yaml already fails on growth -->

#### Source-read licence: enforced at the one consumer, not repo-wide (2026-09-12)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** Both deliberate residuals are still open: scripts/check_ai_readiness.py has no source-read licence gate (grep 'licen' finds only license-header checks), and there are no per-input content digests. The third residual is recorded as closed.  
`hygiene` — The source-read licence is enforced at its one consumer; there is no repo-wide gate and no per-input content digest. [Full write-up](known-gaps/source-read-licence-enforced-at-the-one-consumer-not-repo-wide.md)
<!-- no-canary: missing repo-wide gate; no runtime behaviour differs -->

#### Five SVS-scan report findings not addressed by the change-vs-inventory/depth/exclusion fixes (2026-09-17)

**Status (re-verified 2026-11-21, reproduced through the CLI): OPEN, three of five.** Dropped-header false-clean fixed 2026-11-21; Markdown size fixed 2026-10-23.  
`hygiene` — Verified 2026-11-21: three SVS report items remain open (not-applicable detector vocabulary, partial telemetry, identical-binary channel); dropped public headers now lower assurance status and the 294 KB Markdown default is fixed. [Full write-up](known-gaps/five-svs-scan-report-findings-not-addressed-by-the-change-vs.md)
<!-- no-canary: open items are report-shape changes (detector vocabulary, telemetry, observation channel), not a pinnable wrong answer -->

#### A snapshot is not byte-reproducible across processes

**Status (2026-10-31): NARROWED.** The graph section's node/edge rows are now written in canonical id order (`storage/graph_table_codec.encode_graph_table`), so the observed `surface_graph.nodes` drift cannot reach the bytes whatever its producer; `tests/test_snapshot_byte_reproducibility.py` checks permutation invariance and a cross-process dump under three `PYTHONHASHSEED` values. Residual: no oneDAL-scale corpus is in CI, so another section's ordering is proven only on the generated corpus.  
`hygiene` — Graph rows are canonicalized; byte reproducibility of the other sections is proven only on a generated corpus, not on oneDAL scale. [Full write-up](known-gaps/a-snapshot-is-not-byte-reproducible-across-processes.md)
<!-- no-canary: residual is oneDAL-scale ordering that the generated corpus in tests/test_snapshot_byte_reproducibility.py cannot reach -->

#### Destructive test-helper resets are guarded one helper at a time (2026-09-30)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** No gate guards against rmtree of a caller-supplied path: 40 rmtree call sites remain under tests/ and scripts/, and the entry says the /tmp canary detector is not wired into CI. Not further verified.  
`hygiene` — About 40 `rmtree` sites under `tests/` and `scripts/` are guarded one helper at a time; the `/tmp` canary detector is not wired into CI. [Full write-up](known-gaps/destructive-test-helper-resets-are-guarded-one-helper-at-a-time.md)
<!-- no-canary: test-tooling hygiene; the gap is a missing guard, not a behaviour -->

#### `compare --no-baseline` has no typed Python request, scalar or directory (2026-10-03)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** grep for 'NoBaseline.*Request' in abicheck/ finds nothing, so there is still no typed no-baseline request.  
`hygiene` — There is no typed Python request for `compare --no-baseline`, scalar or directory; only the CLI drives it. [Full write-up](known-gaps/compare-no-baseline-has-no-typed-python-request-scalar-or.md)
<!-- no-canary: missing API surface; a canary would pin the absence of a class -->

#### The clang backend's guard retry still maps an aggregate line to a header (2026-10-03)

**Status (re-verified 2026-10-09 at `456989f`): OPEN.** abicheck/extract/headers/clang/error_header_retry.py:69-79 still maps the aggregate line index to the header. The entry notes it is latent: not broken unless a preamble is added. The writers are now in extract/headers/clang/backend.py:304 and clang_layout_tool.py:203.  
`hygiene` — The clang backend's guard retry maps an aggregate-TU line index straight to a header; latent until a preamble is added to the aggregate. [Full write-up](known-gaps/the-clang-backends-guard-retry-still-maps-an-aggregate-line-to.md)
<!-- no-canary: latent: not broken unless a preamble is added to the aggregate TU -->

#### The agent-eval `base_commit` test checks object presence, not ancestry from the default branch (2026-10-12)

**Status (2026-10-12): OPEN.** `test_manifest_base_commit_exists_in_history` runs `git cat-file -e` only; a manifest pinned to a fetchable but unmerged commit passes.  
`hygiene` — The test named "exists in history" does not check that a task's `base_commit` is reachable from the default branch. [Full write-up](known-gaps/agent-eval-base-commit-test-checks-presence-not-ancestry.md)
<!-- no-canary: test-tooling gap in the agent-eval harness; needs an unmerged-commit git fixture -->


### PE i686 decorated exports without the leading underscore (2026-11-17)

**Status (2026-11-17): OPEN, narrow.** The PE identity decoder (`extract/export_symbol_identity.py`, `msvc_export_function`) strips i686 stdcall/fastcall decoration only from the `_`-prefixed export spelling (`_stdcall_fn@4`). lld writes the same exports without the leading underscore (`stdcall_fn@4`, `@fast_fn@4`), so the leaf name keeps its `@N` and the extern-C reading and entity identity are not decoded for them. Reproducer: a `clang --target=i686-windows-gnu -shared -fuse-ld=lld` DLL exporting a `__stdcall` function; `extract_pe` returns the export as `stdcall_fn@4` with leaf `stdcall_fn@4`. The headerless and header-built PE routes share this decoder, so the fix lands there once. Out of the current Linux focus (i686/PE). Owner: `extract/export_symbol_identity.py`.

<!-- canary: tests/test_pe_noheader_export_identity.py::test_canary_lld_undecorated_i686_stdcall_leaf_is_not_decoded -->

### Moves and private members the headers do not prove harmless (2026-12-25)

**Status (2026-12-25): OPEN, narrow.** `compare/retained_names.py` and `policy/unused_private_members.py` keep a finding whenever the header facts leave a doubt, so these compatible edits are still reported as `API_BREAK` or `BREAKING`: an inline method pulled up to a virtual or template base, or to a base whose class name several namespaces declare; on CastXML, an inline function moved to a sibling namespace when a parameter type is found only in its old one, because CastXML spells the type without its scope; and a private member whose name also appears as a word in a declaration or inline body of its own class, of a class nested in it or of a friend. In the other direction, a class moved to another namespace takes argument-dependent lookup of unconstrained templates left behind (`template<class T> bool operator==(T, T)`) with it, and that source break is not reported; functions and templates that name the class in a parameter are. Without headers, a renamed or moved name that has no symbol is not visible at all. When a namespace version is kept beside a new inline one, an inline function outside of it that takes the versioned type by name is still reported as `INLINE_NAMESPACE_VERSION_BUMPED`, although every old caller compiles and nothing was exported.
<!-- no-canary: the reported edits are conservative answers, and the template case has no finding to pin before a detector for unconstrained templates exists -->

### A member template that became private reads as removed (2026-12-26)

**Status (2026-12-26): OPEN.** The Clang source replay drops a private or protected member template whole, because the template entity has no linker name to record in `SourceAbiTu.non_public_members`. When such a template moves to a non-public section and stays explicitly instantiated, a source-depth comparison adds `uninstantiated_template_removed` to the correct `method_access_changed`, and the exported instantiation counts as unmatched in the L4 coverage. The verdict is right. Closing it needs a non-public template pattern that `_template_instantiation_attribution` can match.
<!-- no-canary: an extra finding beside the correct one; needs a compiled library with an explicit instantiation -->

### A dropped `friend class` of a class that stayed (2026-12-25)

**Status (2026-12-25): OPEN, narrow.** `struct S { friend struct Peer; private: int x; };` that loses the friend declaration refuses a client that defines `Peer`. The source name table records the grant (`FRIEND` rows), and a class that moved is an API break without it (`compare/offered_names.py`), but no finding exists for a class that stayed: `CLASS_TEMPLATE_FRIEND_REMOVED` is about class templates, and most befriended classes that a header only declares are the library's own, which the headers cannot tell. A report needs a change kind with a risk default and an ADR-093 classification.

<!-- canary: tests/unit/compare/test_kept_uses.py::test_canary_a_dropped_friend_class_in_place_is_silent -->

### Wrong answers on real library releases (2026-12-25)

**Status (2026-12-25): OPEN.** Comparing 78 pairs of released libraries ([study](https://github.com/abicheck/abicheck/blob/main/research/standard-space/release-edits/held-out/END-TO-END.md)) showed this. With CastXML, an exported member function reads as `func_became_inline` when the class gets an inline member template of the same name.
<!-- canary: tests/test_real_release_gap_canaries.py::test_a_member_template_makes_its_sibling_look_inline -->

### Real library releases that are compared badly or not at all (2026-12-25)

**Status (2026-12-25): OPEN.** From the same study. (1) Headers that need a compiler option (`-fPIC` for Qt) or an extension Clang lacks (`std::tr2::direct_bases` in Open CASCADE) are dropped, and their edits are missed; the report lists the dropped headers. (2) Headers that move to a versioned include directory make the pair not comparable (heif, openjp2). (3) cpprest and fcl, which include much of Boost, need more than 12 GB. (4) Two instantiations of one function template over unrelated lambdas are paired and read as a parameter change (sdbus-c++). (5) A static assertion that a macro of another library brings into an inline function reads as this library's (GStreamer, from GLib). (6) A release number held by a single macro that no other macro confirms (`X_VERSION` 1807 to 1883) reads as an API break.
<!-- no-canary: needs the released packages, which are not in the repository -->

## Do not re-attempt

Approaches that were tried, measured or reviewed and did not help. Their value is stopping a re-attempt; read the write-up before trying anything similar.

| Approach | Measured result | Evidence caveat | Write-up |
|---|---|---|---|
| Demote a vanished weak/vague-linkage export (`Function.is_inline`, then COMDAT membership) | Both proved a fact about the library's build, not that consumers own a copy; `extern template` breaks the second. Reverted twice. A header fact that a client has the body replaced both (write-up, last section). | — | [Linkage-blind removal — attempted twice, reverted twice. The evidence keeps proving something adjacent to the invariant](known-gaps/linkage-blind-removal-attempted-twice-reverted-twice-the.md) |
| Treat a symbol the new binary still exports as not removed, with no declaration gate | Silences a plain function the header dropped while the binary still exports it (`ns::bar`), a real API removal that reports `func_removed` today. The gate on the primary template's declaration is what keeps it. | — | [Class-template specialization a new header stops enumerating (narrowed)](known-gaps/class-template-specialization-members-a-new-header-stops-enumerating.md) |
| Demote stdlib closure instantiations as "unnameable" | Source nameability is not ABI compatibility; the fix was also dead code for its ELF-only case. Reverted. | — | [A third instance of the same shape (code-review report item 3): demoting a stdlib closure instantiation as "unnameable" — attempted, reverted](known-gaps/a-third-instance-of-the-same-shape-code-review-report-item-3.md) |
| Per-finding evidence-provider downgrade for header-only layout findings | The suspected misattribution does not occur on either header backend; no fix applied. | Premise did not reproduce | [Evidence-provider model — investigated, found not to reproduce as described; no fix applied](known-gaps/evidence-provider-model-investigated-found-not-to-reproduce-as.md) |
| L2 performance bottlenecks found by the full-CLI harness | Frame for the measurement-only perf rows below (`scripts/check_l2_cli_perf.py`). | — | [L2 performance bottlenecks found by the full-CLI harness (measured, not fixed)](known-gaps/l2-performance-bottlenecks-found-by-the-full-cli-harness.md) |
| Share one dependency-header context across a set of libraries | 20 extractions either way; the count is driven by top-level headers. | Original fixture was flawed (shared arm shared nothing); conclusion re-measured on a corrected fixture | [A set of libraries pays full cost per library, and a shared header context does not reduce it](known-gaps/a-set-of-libraries-pays-full-cost-per-library-and-a-shared.md) |
| Four digest/save reductions (`iterencode`, nested hashing, `InMemoryObjectStore.detach`, split `update()`) | Peak unchanged at 474/576 MiB; three reverted, one kept as waste removal. | An 18% "win" for attempt 3 was a measurement artifact; corrected in the entry | [Snapshot digest/save amplification is in the sectioning layer, and four attempts to reduce it bought nothing (2026-09-17)](known-gaps/snapshot-digestsave-amplification-is-in-the-sectioning-layer.md) |
| Drop the release fan-out's `futures` map as results complete | Saves only `Future` wrappers; `results_by_key` holds the same result objects. | — | [The release fan-out's future map is not a last owner, so dropping it saves nothing (2026-09-17)](known-gaps/the-release-fan-outs-future-map-is-not-a-last-owner-so-dropping.md) |
| Release the clang AST before the header-graph build | Peak unchanged (2215 MiB, 0.05%); steady state ~8-12 MiB worse. Kept for mid-attach residency only. | — | [Releasing the clang AST before the graph build does not reduce the peak (2026-09-19)](known-gaps/releasing-the-clang-ast-before-the-graph-build-does-not-reduce.md) |
| m1360 asks not taken (shared stdlib scan, union vocabulary, `loc` strip, derived primary-pass form, forked child) | Each needs a rewrite or an ADR, not a cache. | — | [m1360 performance round: the asks not taken, and why (2026-09-24)](known-gaps/m1360-performance-round-the-asks-not-taken-and-why-2026-09-24.md) |
| A `gcc -aux-info` names-only header frontend for `compare --no-baseline` | On MKL (27,111 functions, same names as castxml) aux-info takes 0.60 s, castxml 1.07 s and clang 2.0 s, against a 77 s cold run. That is at most about a 2% gain, and aux-info is C-only, with no variables and no mangling. | One library (MKL, C); the time is in the Python stages, not the parse | [A `gcc -aux-info` names-only header frontend does not pay for itself (2026-10-22)](known-gaps/a-gcc-aux-info-names-only-header-frontend-does-not-pay-for.md) |
| Canonicalise the declared header order (sort the aggregate driver TU) so a reorder of existing headers stops refusing | Sorted order is the failing order for any header that depends on an earlier one: castxml returns zero declarations, clang raises. Removing the refusal alone reports a false BREAKING on an unchanged library. | — | [Declared-header order is still load-bearing because the driver TU is sequential](known-gaps/declared-header-order-is-still-load-bearing-because-the-driver.md) |

## Deliberate limitations

Deliberate rulings and scope limits, not defects. Changing one needs the decision its write-up names (usually an ADR or maintainer ruling).

| Limitation | Write-up |
|---|---|
| `dump -H <dir>` passes directories as `public_header_dirs` (provenance tagging), matching `compare`; deliberate. | [`dump -H <dir>` changed which channel carries the directory when the ELF `dump` CLI migrated onto the shared typed executor — recorded, deliberately not reverted (ADR-063 Track 1, 2026-09-05)](known-gaps/dump-h-dir-changed-which-channel-carries-the-directory-when-the.md) |
| Only elevated workflows and `action.yml` pin action SHAs; the rest use tags. | [Action pinning is deliberately partial, not a full sweep](known-gaps/action-pinning-is-deliberately-partial-not-a-full-sweep.md) |
| Every CODEOWNERS risk tier resolves to one maintainer. | [CODEOWNERS risk tiers currently all resolve to one person](known-gaps/codeowners-risk-tiers-currently-all-resolve-to-one-person.md) |
| Toolchain-profile `args` trust boundary hardened; the `-stdlib=`/`--target=` change was wrong and reverted. | [Toolchain-profile compiler-family rendering — audited, `args` trust boundary hardened; the `-stdlib=`/`--target=` "fix" itself was wrong and has been reverted](known-gaps/toolchain-profile-compiler-family-rendering-audited-args-trust.md) |
| Scope deferred from that pass (e.g. no `.devcontainer/`). | [Deferred entirely, not attempted this pass](known-gaps/deferred-entirely-not-attempted-this-pass.md) |
| Old `run-plan.json` readers cannot be retrofitted to honour the `gate` block; structurally infeasible. | [`run-plan.json`'s `gate` block is unprotected against an already-shipped, version-skewed reader — investigated end-to-end, confirmed structurally infeasible to close within the document's own shape, not fixed (Codex review, PR #779)](known-gaps/run-planjsons-gate-block-is-unprotected-against-an-already.md) |
| `DEFAULT_SYSTEM_PROVIDERS` is a hand-maintained soname allow-list, not a topology model. | [`DEFAULT_SYSTEM_PROVIDERS` (`bundle_models.py`) is a hand-maintained soname allow-list, not a real topology model for bundle-level system-provider classification -- a tactical fix that has grown, not a designed feature (Codex review on #791, fresh evidence)](known-gaps/default-system-providers-bundle-modelspy-is-a-hand-maintained.md) |
| A behavioural change behind an unchanged declaration is out of scope for declaration detectors (case208). | [Behavioral regressions behind an unchanged declaration](known-gaps/behavioral-regressions-behind-an-unchanged-declaration.md) |
| Extraction failure exits 4 from a directory `compare`, 1 from a single pair; maintainer ruling "keep both". | [A member that fails to extract exits `4` from a directory `compare` but `1` from a single-pair one](known-gaps/a-member-that-fails-to-extract-exits-4-from-a-directory-compare.md) |
| ADR-071's fold excludes per-library overrides, per-member blocks and fold convergence; items 4-5 are residual defects. | [ADR-071's release assurance fold: what it deliberately does not do](known-gaps/adr-071s-release-assurance-fold-what-it-deliberately-does-not-do.md) |
| The compatibility percentage divides findings by symbols (ABICC heuristic, public contract); kept. | [The compatibility percentage counts findings against symbols](known-gaps/the-compatibility-percentage-counts-findings-against-symbols.md) |
| Declarations under an `#ifdef` the parse does not define (e.g. `SYCL_LANGUAGE_VERSION` `sycl::queue&` overloads) are not header-checked by default; the hidden exports are counted in the coverage block (sycl as a named cause), and `-D` plus a user stub header parses them. No stub is bundled. | [`docs/use/dump-compare-flags.md`](../use/dump-compare-flags.md#declarations-behind-ifdef-sycl_language_version) |
| A release binary without debug info disables the DWARF layout detectors by design; layout then comes only from headers. Not a bug. | [Evidence depth](../use/evidence-depth.md) |
| Local-exec TLS in an AArch64 shared object leaves no binary evidence; toolchain limit. | [Local-exec TLS in an AArch64 shared object leaves no binary evidence](known-gaps/local-exec-tls-in-an-aarch64-shared-object-leaves-no-binary.md) |

## `release.libraries` is not applied when both release operands are live

**Status (2026-12-23): OPEN.** `compare OLD_DIR NEW_DIR` with
`release.libraries` in the config parses every member with the run's one `-H`
set and says so in a warning (stderr and the report's `warnings`); before that
warning it ignored the key silently. A stored OLD side
(`compare OLD.bundle-facts.json NEW_DIR`) and `dump --bundle-facts-out` apply
it. The live fan-out would need per-member headers, includes and compile
contexts resolved separately under each SDK root, a rule for a listed library
that only one side ships (the stored route refuses an unknown name), and a
release public surface taken as the union of the members' own surfaces.
Refusing the run instead would break a project that keeps one `.abicheck.yml`
for both routes.
<!-- canary: tests/test_release_libraries_live_warning.py::test_a_live_pair_says_the_key_is_not_applied -->

## Unreached oneDAL profiling hotspots (perf, 2026-10-23)

**Status: OPEN.** No use-case scenario executes any oneDAL-profiled hotspot.
The repository records oneDAL only as whole-run receipts (wall time, peak RSS,
verdict) in [`performance.md`](performance.md) and as the periodic
`scripts/l2_real_profiles.py` profile; neither names the hot functions, so no
function-level list is traceable from the repo. Function-level coverage
needs the oneDAL operands (about 120 build-minutes and 25 GB), which
`usecase_flows.yaml` cannot provide: its flows run against self-contained
catalog cases only. Reach stays unrecorded until a maintainer supplies the
profiled function list and runs `usecase_paths.py record --source flows` against
a built oneDAL tree. The perf-side mapping for the measured hot paths is
`USE_CASES` in `scripts/complexity_bench.py`.
<!-- no-canary: needs the oneDAL operands (about 120 build-minutes and 25 GB) -->

`perf` — oneDAL hot paths (`compare()` over a 125-header-root L2 surface, the
rows in the 2026-09 receipt series) are not exercised by any scenario, so a
regression there shows up only in the manual real-profile lane.
