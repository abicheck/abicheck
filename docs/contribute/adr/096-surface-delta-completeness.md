# ADR-096: Every Observed Surface Difference Is Explained or Reported — the Unexplained Surface Delta

**Date:** 2026-12-06
**Status:** Accepted (2026-12-12), with the S3 amendment below: D3 ships opt-in, off by default.
Extends ADR-067 ("record before disposing") from policy back to detection,
and ADR-093 (declared observability) from kinds to the snapshot diff.

## Context

abicheck is positioned not only as a gate for breaks but as the tool that
tells a maintainer *what changed* in their API/ABI surface (`vision.md`,
"Change governance and evolution"). Today the guarantee runs one way: a
detector that fires produces a finding, and ADR-067 keeps that finding
visible through every policy disposition. A difference between two
snapshots that **no detector models** produces nothing at all. The report
then reads "no changes" or "compatible" for a pair that did change.

The catalog shows where detectors were written. Of ~445 `ChangeKind`s,
~350 are `BREAKING`, `API_BREAK` or `COMPATIBLE_WITH_RISK`; only 25 are
compatible additions and 59 compatible modifications. Compatible
modifications (a new default argument, `noexcept` or `[[nodiscard]]`
added, a parameter renamed, a deprecation attribute added or removed) are
the changes a "show me the surface delta" user most wants listed, and the
ones most likely to fall through silently.

There is no oracle that says "these two snapshots differ in N places, and
the findings account for M of them".

**Measured example (2026-12-06).** `abicheck dump` of oneDAL 2026.3.0
(`libonedal.so.4` with `oneapi/dal.hpp`) records 2,410 functions and 360
types, but no uninstantiated class template: `kmeans::descriptor<Float,
Method, Task>`, `descriptor_base<Task>` and their accessors (about 167 class
templates and ~1,500 `get_`/`set_` members in the public headers) are not in
the snapshot at all. A change there is invisible to the structural diff as
well as to the detectors, so D1 alone cannot catch it. D6 below addresses
this: the residual is only as complete as the snapshot. A related gap, an
exported instantiation of a public class template missing from the public
contract, was closed by [ADR-049's 2026-12-06
amendment](049-contract-relevance-and-compatibility-configuration.md)
([archive](../archive/known-gaps-closed.md)).

## Decision

### D1 — A structural surface diff is computed beside the detectors

`compare/` gains one checker-independent structural diff over the two
`AbiSnapshot`s: entity identity → field-wise comparison of the serialized
public-surface projection (the same projection storage digests), producing
a set of *surface differences* `(entity_id, field_path, old, new)`. It does
not classify, judge or gate; it only records that something differs.

### D2 — Each finding declares the surface differences it explains

A finding carries (or its kind's metadata derives) the
`(entity_id, field_path)` coverage it accounts for. ADR-093's declared
relations are reused so a subsumed finding's coverage still counts.

### D3 — The residual is reported, never dropped

`residual = differences − ⋃ explained`. Each residual entry becomes one
finding of a new kind `UNCLASSIFIED_SURFACE_CHANGE` (`COMPATIBLE_WITH_RISK`,
entity from the difference, before/after values verbatim). Its default
verdict means an unexplained change can never read as a clean `COMPATIBLE`
or "no changes", and never manufactures a break (ADR-090's rule: weaker
understanding narrows the conclusion). It goes through the normal
disposition ledger, so it can be suppressed or acknowledged by rule, and
the suppression stays visible.

### D4 — Noise is excluded by declaration, not by omission

Fields that carry no contract meaning (source line numbers, extraction
provenance, ordering of unordered sets) are excluded by an explicit,
reviewed list in `compare/`, each with a reason. A field is never excluded
just because no detector reads it.

### D5 — The residual is a coverage metric

The report's `analysis_caveats` and the JSON report gain
`surface_delta: {differences, explained, unexplained}`. abiforge records
the residual per edit operator (ADR plan WS below), so "which kinds are
missing" becomes a measured list instead of a guess.

### D6 — Snapshot coverage is declared, not assumed

The structural diff sees only what extraction recorded. Each snapshot
declares which declaration families it collected (for example functions,
records, enums, class templates, aliases, macros) with ADR-062 fact status;
`surface_delta` reports a family as `not_collected` instead of counting it
as zero differences. A family that is `not_collected` on either side keeps
the pair from reading "no surface changes".

## Consequences

- A pair that changes only in an unmodeled field stops reading
  `COMPATIBLE`/"no changes"; with default severity it reads
  `COMPATIBLE_WITH_RISK`, exit code unchanged (risk does not gate by
  default). This is the one visible behaviour change and needs a
  migration note.
- Each new residual class found in practice is closed by adding a real
  kind (AGENTS.md "Adding a new ChangeKind"), which removes it from the
  residual; `UNCLASSIFIED_SURFACE_CHANGE` counts should trend to zero.
- Stored-snapshot comparisons must use the same projection; a snapshot
  whose schema lacks a field reports it as not compared, not as a
  difference.

## Implementation slices

1. **S1** `compare/surface_delta.py` (D1, D4) + unit tests on hand-built
   snapshots; report-only `surface_delta` counts, no new kind.
2. **S2** coverage declarations for the most common kinds (D2); measure
   the residual on `examples/` and the abiforge corpus.
3. **S3** `UNCLASSIFIED_SURFACE_CHANGE` (D3), report schema bump, golden
   updates, migration note.
4. **S4** abiforge per-operator residual and a no-op-edit noise lane
   (identical surface must give zero differences).

## S1 measurement (2026-12-09)

`abicheck/compare/surface_delta.py` and
`scripts/measure_surface_residual.py --catalog`, on every catalog case
with the plain `v1/v2` `.c/.h` or `.cpp/.hpp` layout, built with GCC and
dumped with its header (L2): 135 pairs measured, 3 failed to build, 94
skipped for another layout. Matching a finding to a difference is
provisional (finding names against the difference's identity chain, plus a
nine-kind field table for name-less ELF lists), so the residual is a lower
bound.

| | count |
|---|---|
| surface differences | 1686 |
| explained by some finding | 1220 |
| unexplained | 466, in 37 of 135 pairs |
| pairs with differences and zero findings | 4 |

What the residual holds, by class:

- **Out-of-contract changes with no record (4 pairs, the zero-finding
  ones).** `case118`–`case120`, `case184`: internal struct/enum changes
  that public-surface scoping excludes. The exclusion is right; that it
  leaves no visible disposition is the ADR-067 gap this ADR's D3 closes.
- **Typedef entries (338 in 6 pairs).** Mostly `case80`'s transitively
  recorded `std::unique_ptr` internals; also a public typedef *added*
  (`case108`, `case109`, `case111`) with no kind for it — the catalog has
  `TYPEDEF_REMOVED` and `TYPEDEF_BASE_CHANGED` but no addition.
- **Function declarations added/removed (39 in 16 pairs).** Mostly
  implicit special members (`operator=(T&&)`) appearing with a class; a
  finding about the class accounts for them, but no finding names them.
- **ELF symbols (43 in 8 pairs).** Vtable, thunk and RTTI symbols
  (`_ZThn…`, `_ZTv…`) beside a vtable finding that names the class, not
  the symbol.
- **ELF header fields (3).** `osabi` and `has_stack_canary` change with no
  finding (`case116`, `case178`, `case80`).
- **Derived extension facts (14).** Binary purity, call traits, final
  members, RTTI access: derived from facts other findings report.
- **Declaration fields with a finding that names them differently (10).**
  An access, constant or default-argument change whose finding the
  provisional matcher misses.

Consequences for the remaining slices: S2's coverage declarations must
cover owner-to-member (a record finding explains its implicit members and
its vtable/thunk/RTTI symbols) and kind-to-field (ELF lists) explicitly;
typedef addition and the ELF header fields are the candidate new kinds;
the out-of-contract classes are the first users of D3.

## S2 coverage rules (2026-12-09)

`abicheck/compare/surface_coverage.py` replaces the measurement script's
ad-hoc matching with three rules, recorded per difference: `named` (a
finding names the entity), `owner` (a finding names the record that owns
it: a member function, a constructor/destructor placeholder, or `_ZTV`/
`_ZTI`/`_ZTS`/`_ZTT` metadata, read with `model`'s structural Itanium
parsers) and `kind_field` (`KIND_FIELD_COVERAGE`, a declared kind-to-field
table for name-less ELF lists). On the same 135 catalog pairs:

| | S1 | S2 |
|---|---|---|
| explained | 1220 | 1252 (named 1141, owner 89, kind_field 22) |
| unexplained | 466 in 37 pairs | 434 in 29 pairs |

The `owner` rule took eight pairs to zero residual. What remains:

- **typedef entries (338, 6 pairs)** and **out-of-contract type/enum
  changes (19, 9 pairs)**: unchanged; they need D3 and a typedef-addition
  kind, not more matching.
- **`std::` template instantiations (25, 3 pairs)** — `shared_ptr`/
  `unique_ptr` members emitted weak into the library when the pimpl holder
  changed (`case80`, `case126`): a dependency's code, not this library's
  surface. Closed 2026-12-10 as the `dependency_template_instantiation`
  scope reason (below).
- **Thunks (15, 4 pairs)**: closed 2026-12-09 — a `_ZTh`/`_ZTv`/`_ZTc`
  thunk is credited to the class it adjusts into, read with
  `model.export_entity_name.entity_name_components` (which peels the
  call-offset structurally); a thunk into a template specialization stays
  uncredited for the reason below. `owner` 89 → 104, thunk residual 0.
- **Members of class-template specializations (11, 5 pairs)**: the owner
  the parser returns keeps the mangled template arguments
  (`descriptorINS_…EE`), which no finding spells; matching needs the
  demangled specialization.
- **Derived extension facts (14)**, **ELF header fields (3)**, **declaration
  fields whose finding the rules miss (9)**: as in S1.

`KIND_FIELD_COVERAGE` stays in `compare/` until ADR-096 is accepted; then
it moves onto `ChangeKindMeta` as each kind's declared coverage (D2).

### Out-of-scope disposition (2026-12-09)

A difference no rule explains is now checked against the detectors' own
scope and, when excluded, recorded as `scope` with a reason from
`SCOPE_REASONS`: `non_abi_type` (a type or typedef that
`is_non_abi_surface_type` rejects, the predicate the type and typedef
detectors use; `std::` stays in scope for a C++ runtime library) and
`undeclared_typedef_fact` (a `typedef_abi_facts` entry for an alias
neither side declares in its typedef surface — the fact table is recorded
unfiltered: `case126`'s v1 holds 266 glibc facts and an empty typedef
surface; the reserved `__x` names among them are already `non_abi_type`,
the rest, such as `_Atomic_word`, are not). `scope` is counted apart from both explained and
residual, so an exclusion stays visible and never hides a gap; D3 turns it
into a disposed finding. The structural diff also stopped labelling
stored entity-id scopes with each segment's `repr`
(`type:{'kind': 'namespace', …}::S`): they read `type:ns::S`, so `named`
matches scoped types.

| | S2 | + scope |
|---|---|---|
| explained | 1252 | 1252 |
| out of scope | — | 273 (`non_abi_type` 162, `undeclared_typedef_fact` 111) |
| unexplained | 434 in 29 pairs | 161 in 29 pairs |

The rest is the classes listed above minus the typedef entries: derived
extension facts (67, mostly `case80`), ELF symbols (40: thunks and
`std::` instantiations), declarations (19) and out-of-contract
types/enums.

**2026-12-10.** With thunk ownership (`owner` 89 → 104) and a third
reason, `dependency_template_instantiation` — a *weak* ELF symbol whose
owning class is a stdlib/runtime template (`std::shared_ptr<impl>`,
`std::_Sp_counted_ptr_inplace<…>`), judged by the same
`is_non_abi_surface_type` on the first two parsed name components; a
strong (explicitly instantiated) copy, a weak→strong binding change, and
any `std::` symbol of a C++ runtime library stay in scope:

| | + scope | + thunks, instantiations |
|---|---|---|
| explained | 1252 | 1277 (named 1151, owner 104, kind_field 22) |
| out of scope | 273 | 296 (+ `dependency_template_instantiation` 23) |
| unexplained | 161 in 29 pairs | 113 in 25 pairs |

**2026-12-10, residual classes closed.**

- *Header extensions are compared entry by entry.* An extension's name is
  dotted (`abicheck.record_call_traits`), so the structural diff used to
  treat one present on one side only as a single opaque value. Each
  extension is now a family of its own and, below it, every entity-keyed
  map opens at any depth. Outside extensions, an empty table and an absent
  one hold the same (no) entities and are equal: producers omit empty tables.
- *`entity_names` split `mylib::task_group` at its first colon*, producing
  `:task_group`, so a finding about `mylib::task_group` never matched.
  Only a `kind:` prefix is stripped now; a `~ns::T` destructor placeholder
  names `~T`, never the record.
- *Name-keyed extension maps carry their entity as scope subject*:
  `typedef_origins` joins `typedef_abi_facts` as an unfiltered typedef
  index (`undeclared_typedef_fact`), and `record_call_traits`,
  `binary_purity.records` and `binary_purity.unobserved` are keyed by
  record.
- *`outside_public_surface`*: a type or enum the policy layer's
  public-surface closure knows (`all_types`) and reaches on neither side
  (`public_types`). A name the closure does not know -- for example a label
  spelled without its inline namespace -- is never presumed private. The
  measurement script resolves the surface; `compare/` takes it as a
  parameter, as ADR-061 forbids `compare -> policy`.

| | + thunks, instantiations | + extensions, closure |
|---|---|---|
| differences | 1686 | 2251 (extensions opened) |
| explained | 1277 | 1306 (named 1167, owner 117, kind_field 22) |
| out of scope | 296 | 911 (`non_abi_type` 537, `undeclared_typedef_fact` 329, `dependency_template_instantiation` 23, `outside_public_surface` 11, `evidence_collection_changed` 11) |
| unexplained | 113 in 25 pairs | **34 in 15 pairs** |

The 34 are candidate detector or matching gaps, not noise: an
implicitly-declared copy/move assignment appearing with a template
instantiation (`case86`, `case87`, `case229`), declarations whose finding
names them differently (`case66` linkage, `case71`/`case87` constructor
parameters, `case95` typedef-to-builtin parameter type), header constant
values (`case124`), parameter defaults (`case32`), vtable slot contents
(`case185`), ELF header fields (`osabi`, `has_stack_canary`), RTTI base
access (`case72`) and a template-specialization record (`case109`).

Below a header extension, an absent fact means "not collected" and a
present empty one means "observed: none" (`final_member_functions`' empty
`final` list), so the structural diff keeps that difference; coverage
disposes of it as `evidence_collection_changed`, visible and apart from the
residual. Outside extensions producers omit an empty table, and empty and
absent stay the same.

**2026-12-10, scope-aware name matching.** A finding name used to match
any entity sharing its leaf (`a::Widget` explained `b::Widget`'s members,
and a leaf cut at a `::` inside template arguments matched `c>`). Matching
now compares top-level scope components with template arguments kept
(`compare/surface_names.py`): a finding's name matches an entity when it is
a scope suffix of the entity's name, and a member composes with its record
(`enum:Color` / `BLUE` is `Color::BLUE`). Only an unqualified finding still
matches by leaf. On the catalog the residual is unchanged (the same 34
differences; named 1210, owner 74), so no catalog pair relied on a false
leaf match; the rule closes the class for libraries that reuse a name
across namespaces.

**2026-12-10, matching rules and dispositions.** Of the 34, 23 closed as
matching gaps or deliberate dispositions:
- a symbol-keyed difference matches the declared name a finding uses
  (`case124`, `case66`);
- a name-keyed path entry has an owner (`case72`);
- a finding about a type explains a parameter type spelled with it
  (`case95`);
- a template member's owner keeps its template arguments (`case86`,
  `case87`);
- `inline_namespace_moved` covers qualified spellings (`case71`), and a
  constructor finding explains its record's call traits (`case111`);
- dispositions `benign_elf_osabi` (`case178`, `case80`) and
  `specialization_not_instantiated` (`case87`, `case109`).

One was a missing kind: an added parameter default had no finding at all,
so `param_default_value_added` now reports it (`case32`).

Catalog: **11 unexplained in 5 pairs** (named 1218, owner 82, kind_field
24). They are:
- implicit special members of a new template specialization (`case229`);
- moved-namespace and changed-default spellings inside copy/move
  constructor parameters (`case71`, `case87`);
- a vtable slot now resolving to a new override (`case185`);
- `has_stack_canary` (`case116`).

## Real-library measurement (2026-12-11)

`measure_surface_residual.py --pair` on released library pairs (binary +
public headers, castxml):

| Library | Versions | Differences | Unexplained before | Unexplained after |
|---|---|---|---|---|
| zstd | 1.5.7 → 1.6.0 | 245 | 0 | 0 |
| libpng | 1.6.58 → 1.6.59 | 10 | 5 | 0 |
| fmt | 12.1.0 → 12.2.0 | 415 | 133 | 1 |
| oneTBB | 2023.1.0 → 2023.2.0 | 115 | 1 (of 47: duplicate keys hid 68) | 0 |
| oneDAL | 2026.2.0 → 2026.3.0 | 179 | 0 | 0 |
| spdlog | 1.16.0 → 1.17.0 | 20 | 2 | 0 (1 before the access-widening kinds) |

Closed classes: records sharing one identity key are compared as a
multiset instead of the last one winning (oneTBB); a
compiler-generated member is owned by its parameter's header spelling of
the record (fmt, oneTBB); an unexported or placeholder member of a record
the public-surface closure does not reach is `outside_public_surface`
(fmt); a change to `noexcept_unobserved` is `evidence_collection_changed`
(fmt); a `typedef_version_sentinel` rotation explains its successor
typedef's own map entries as well (libpng). Integer-literal suffixes
are deliberately *not* normalized in name keys: for `template<auto N>`,
`Tag<1>` and `Tag<1u>` are distinct specializations. The catalog residual is unchanged (11).

The fmt remainder is the removal of a non-exported inline function
template instance in `fmt::detail` (`to_unsigned<long long>`): a free
function, so no record closure applies. It is kept as an honest residual.

spdlog adds two: `elf.soname` was not in the kind-field table although
`soname_changed` reports it (closed), and a field whose access widened
from `private` to `protected` (`ansicolor_sink<>::target_file_`) has no
finding at all -- `FIELD_ACCESS_CHANGED` reports narrowing only, and
widening has no kind for fields or methods (only `var_access_widened`).
That description gap is closed by the COMPATIBLE kinds
`field_access_widened` and `method_access_widened` (2026-12-12), which
bring the spdlog residual to 0.

## Second real-library measurement (2026-12-12)

Thirteen more released pairs from conda-forge linux-64 (binary + public
headers, castxml), measured against `main` and again with the rules below:

| Library | Versions | Differences | Unexplained before | Unexplained after |
|---|---|---|---|---|
| sqlite | 3.54.1 → 3.55.0 | 1 | 0 | 0 |
| lz4 | 1.10.0 → 1.11.1 | 126 | 0 | 0 |
| libuv | 1.51.0 → 1.52.1 | 22 | 2 | 1 |
| libcurl | 8.23.0 → 8.24.0 | 473 | 0 | 0 |
| libxml2 | 2.15.3 → 2.15.4 | 17 | 0 | 0 |
| OpenSSL libssl | 4.0.4 → 4.1.0 | 117 | 6 | 0 |
| spdlog | 1.16.0 → 1.17.0 | 20 | 0 | 0 |
| yaml-cpp | 0.7.0 → 0.8.0 | 1007 | 5 | 0 |
| jsoncpp | 1.9.6 → 1.9.7 | 116 | 2 | 0 |
| snappy | 1.2.2 → 1.3.1 | 44 | 1 | 0 |
| abseil libabsl_strings | 20260107.1 → 20260526.0 | 1807 | 0 | 0 |
| re2 | 2025.08.12 → 2025.11.05 | 387 | 105 | 9 |
| protobuf | 7.35.1 → 7.36.2 | 1775 | 77 | 2 |

Total 198 → 12. The fmt remainder of the first round is also closed (0).
The catalog residual drops from 11 to 9: case229's two removed
`mylib::Box<int, long>::operator=` records are inline, unexported template
instance members (`inline_instantiation_not_emitted`).

Closed classes:

- `hidden_unexported_declaration` (out of scope): a function or variable
  record on one side only that the header backend resolved to `hidden`,
  the binary does not export, and no public-contract evidence places in
  the surface -- a dependency's or internal header's declaration (abseil
  inside re2 and protobuf). All three facts are read from the record; an
  unknown one is never taken as the negative.
- `inline_instantiation_not_emitted` (out of scope): an inline,
  unexported template instance (a function template's or a class template
  specialization member's) the library stopped or started emitting. Every
  consumer that uses it emits its own copy (protobuf, fmt).
- `deprecation_message_only` (out of scope): deprecated on both sides,
  only the message text changed (OpenSSL).
- `bare_typedef_index_collision` (out of scope): an entry of the
  bare-name typedef indexes (`typedefs`, `typedef_origins`) whose leaf no
  library alias in the qualified index changed; the bare key merges
  same-named standard-library member typedefs (`other`, `type`,
  `string_view`). Judged only when the qualified index moved at all.
- `rpath_changed`, `runpath_changed` and `rpath_type_changed` explain
  their `elf.rpath`/`elf.runpath` fields (libuv, yaml-cpp, jsoncpp).
- A `func_params_changed` finding explains the added record and ELF symbol
  of the function's new mangling when that symbol demangles to the same
  name with exactly the finding's new parameter list; an overload added in
  the same release stays unexplained (protobuf).

Remaining: libuv's `uv_cpu_info_s::model` changed from `char *` to
`const char *`, a source break no kind reports (a field's pointee
qualifier; closed by `field_pointee_qualifier_changed`). re2's nine rows
are typedefs and designator orders of abseil's headers, which changed
because the two conda builds link different abseil releases: an input
difference, kept as an honest residual. protobuf's two rows are removed
inline instances of `TaggedInternalMetadataResolver<1>::FindArena<...>`
whose mangled names (a pointer-to-member non-type template argument) the
demangler does not decode, so the instance rule cannot read them; they stay
residual rather than being guessed.

## Amendment 2026-12-12 — S3 ships opt-in

Accepted by the maintainer on the measured residual (catalog: 11 of 2255
differences; six real libraries: 1). D3's finding is built but reached only
through the `.abicheck.yml` key `assurance.unclassified_surface: true`
(`--set assurance.unclassified_surface=true`, typed
`CompareRequest.unclassified_surface`); the default stays off, so the
Consequences' behaviour change does not happen yet. The default flips in a
later amendment, on residual data from real libraries.

What S3 built:

- `UNCLASSIFIED_SURFACE_CHANGE` (`COMPATIBLE_WITH_RISK`), one finding per
  residual `(entity, field)`; the symbol is `<entity>#<field path>` and the
  before/after values are quoted (cut at 240 characters).
- `workflows.surface_residual.residual_findings` computes it inside
  `compare()` after the detectors and cross-source checks, before the
  disposition ledger, so suppression and acknowledgment rules apply to it
  and stay visible.
- An out-of-scope difference keeps its reason as a coverage diagnostic and
  does not become a finding.

Not built yet: release/package members (the key is pairwise only), D5's
`surface_delta` report counts (no report schema change in S3) and D6's
per-family collection status.

## Alternatives considered

- **Only add more detectors.** Never reaches a guarantee: without an
  oracle nobody knows what is still missing.
- **Report the raw structural diff as the primary output.** Loses the
  classification and impact users rely on; the residual design keeps
  findings primary and the raw diff as the safety net.
