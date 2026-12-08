# ADR-097: The Header Surface Is Parsed Once and Bound to Each Binary

**Date:** 2026-12-07
**Status:** Accepted (2026-12-07). Step 1 is
implemented: `ParseClass`/`ExportTable` (`model/header_surface_inputs.py`),
`observe()`/`bind()` as an identity seam (`extract/header_surface.py`) and
the D4 equivalence harness (`tests/test_header_surface_equivalence.py`).
Step 2 is implemented: the A decisions are one rule
(`extract/header_binding.py` `bind_export` over a recorded `ExportLookup`),
used by both backends. Step 3 is implemented: the B decision is one rule
(`bind_spelling` over a recorded `SpellingLookup`, with
`exported_cxx_files` splitting castxml's C++-file evidence into its header
part and its export part); the castxml parsers record both spelling
outcomes and the identity each implies, and `rebind_fields()` re-decides
B then A from a neutral surface under the harness. Step 4 is implemented.
The compiler inputs resolve the parse class before observation, and the
in-request observation key includes it. CastXML's supplementary Clang
passes receive the resolved language and target options. Step 5 is
implemented for CastXML. Member dumps and the release public-surface pass
share the observation cache and apply their own export tables. Step 6
routes Clang through the same observation and binding path. Step 7 removes
the parser factory from the surface. The surface now contains only header
facts and per-declaration binding inputs.
Builds on ADR-061 (responsibility packages), ADR-063 (one model, any
cardinality) and ADR-067 (record before disposing).

## Context

Before this migration, a release dump parsed the same header set once for
the release public surface and again for every member library. Each member reran the castxml
XML-to-model parse (`parse_header_ast_fields` → `_parse_header_ast_legacy`)
over the identical AST, because the parsers consulted that member's export
table while they built declarations. A separate neutral parse produced the
shared `SemanticIR`.

**Measured (2026-12-06, oneDAL 2026.3.0, cold, 4 members).** Castxml itself
runs twice in total, both times in the release-surface pass; members reuse
its root. The XML-to-model parse runs 5 times: ~42 s of a ~237 s dump.
Function parsing is ~27 s of that.

Two different questions are mixed in one pass:

1. **Observation.** What do these headers declare under this compile
   configuration? Functions, records, signatures, locations, attributes.
   This depends only on the header set and the compile configuration.
2. **Binding.** Which of those declarations does *this* binary export, and
   under which spelling? This depends on the export table too.

Mixing them repeats (1) per member and makes binding rules live inside two
parser backends (castxml and clang), each with its own copy. It also
inverts ADR-067: a decision derived from the binary is taken while the
observation is being recorded, so the observation is never available on its
own.

### Inventory of export-dependent decisions

Every place where the export table or `exported_symbols` changes the header
parse result (paths under `abicheck/extract/headers/`):

**A — annotation.** The same declaration is emitted; one field value is
derived from exports.

| Site | Output |
|---|---|
| `castxml/location.py` `visibility()` | `Function`/`Variable.visibility` |
| `castxml/location.py` `export_match()` | `exported` surface fact (`ExportMatch`) |
| `castxml/functions.py` ctor/dtor visibility fallback | `visibility` of an unmangled ctor/dtor |
| `castxml/functions.py`, `castxml/dumper.py` `parse_variables` | `exported`, `judged_public` facts |
| `castxml/dumper.py` `_variable_visibility` | variable visibility, CPO linkage fallback |
| `castxml/deleted_comparison_join.py` | `visibility`/`exported` of added deleted comparisons |
| `clang/context.py` `visibility()`, `visibility_and_surface_facts()` | `visibility`, `exported` |
| `clang/functions.py` `parse_clang_functions` | the above. (`record_defaulted_deletion` is not export-dependent: it reads the AST node and `in_friend` and writes `declared_in_headers_fact`, so it stays in observation.) |

**B — selection among candidates.** Exports pick which spelling is recorded.

| Site | Output |
|---|---|
| `castxml/functions.py` (extern-"C" override) | `mangled = name`, `is_extern_c_override`; the identity is built from it |
| `castxml/dumper.py` `parse_variables` | the same rule for variables |
| `castxml/cxx_header_evidence.py` `cxx_only_files()` | guard for both: a file whose guessed C++ mangling is exported is provably C++ |

**C — parse shape.** Exports change what is parsed or which tool runs.

| Site | Decision |
|---|---|
| `toolchain.py` `_resolve_force_cpp`, `ast_config.py` `_exported_symbols_indicate_cpp` | C or C++ language mode, as the last tie-break after syntax, `-std` and header signals |
| `castxml/backend.py`, `clang/backend.py`, `gcc/backend.py` | pass that language mode to the primary parse and every join re-run |
| `clang/abi_target.py` (`--target` token) | Itanium vs MSVC C++ ABI on Windows triples; the AST and layout differ |
| `castxml/clang_semantics_join.py`, `vector_join.py`, `variable_template_join.py` | target and language mode of each join's clang re-run |
| `castxml/return_by_value.py` `has_exported_record_argument` | whether the record-traits clang join runs at all |
| `clang/layout_tool.py` `_binary_abi_target` | the layout tool's `--target`; must agree with the parse |

**D — plumbing and cache keys.** `castxml/probe.py` (already keys on the
export slice that can flip the language mode), `manifest.py`,
`backend_protocol.py`, `castxml/context.py`, `castxml/dumper.py`,
`clang/backend.py` `parse()`.

## Decision

### D1. Two stages with a typed boundary

```text
HeaderSurface = observe(header set, compile configuration, parse class)
MemberFacts   = bind(HeaderSurface, export table)
```

- **`HeaderSurface`** (type in `model/`, produced in `extract/`) holds every
  declaration the headers make, with all binding *candidates* and no
  binding *decisions*. For each function and variable it holds:
  - the guessed mangled name;
  - the bare name;
  - `symbol_candidates` (the Mach-O underscore form included);
  - access, `deleted` and `artificial` flags, which the ctor/dtor fallback
    needs;
  - the linkage signal the variable CPO fallback reads;
  - whether the declaring file is C++-only from header evidence alone (the
    namespace and C++-only-tag part of `cxx_only_files`).
- **`bind()`** is a pure function in `extract/` with no access to the AST.
  Every A and B decision above becomes one named rule over those candidates
  and the export table. `record_defaulted_deletion` and its
  `declared_in_headers_fact` provenance stay in `observe()`: they need the
  AST node and `in_friend`, and depend on no export.
- Both backends (castxml, clang) produce the same `HeaderSurface`, and the
  binding rules exist once.

### D2. The parse class: exports may choose a surface, never shape one

A C decision is taken *before* observation, from the export table, as a
small value — the **parse class**:

- **language mode** (`c` / `c++`);
- **C++ ABI target token** (none / Itanium / MSVC).

`observe()` is keyed on it. A target override that leaves the compiler's
options alone uses the default ABI class. A release whose members agree
on the parse class (the normal case) observes once. Members that disagree get one surface
per distinct class, never one per member. `castxml/probe.py` already shows
that only the export slice correlating with the headers' declared
identifiers can flip the language mode, so the **language** component is
computed from that slice. The **ABI** component is not: today
`clang/abi_target.py` `exported_cxx_abi` reads the full export table and
returns no ABI when Itanium and MSVC names coexist, so an unrelated MSVC
export can drop the target override without changing the correlated slice.
The ABI component is therefore computed from the full export table.

The record-traits join stops depending on exports. It runs when a function
or callback from the library's headers passes a record by value. The
dependency-header predicate keeps explicitly supplied and project headers
in this decision. A declaration confined to a toolchain dependency (for
example, `div` in `stdlib.h`) cannot trigger a full supplementary Clang
parse by itself. Signatures in the library's headers can still trigger the
join when they use a dependency record by value. Once the join runs,
`castxml/records.py` stores `trivial_for_calls` on every record it resolves.
The surface keeps exactly that, and `bind()` applies no export-only
retention. Where the join now runs for a member that would have skipped
it, the extra traits are a D4 correction recorded by extractor generation
138 and tested by `test_castxml_call_traits_do_not_require_an_exported_record_slot`.
A re-dump can add previously unobserved traits to records resolved by the
join. The join then runs once per surface.

### D3. Storage and reuse

`HeaderSurface` is cached in `storage/` under a digest of the inputs: the
inputs of the castxml/clang AST key, the dependency manifest, the public
declaration scope, the parse class and an `observe()` version. The release
public-surface pass and its member dumps read the same entry. A warm
release with unchanged headers reuses the declarations and supplementary
facts in that entry, then binds them for each member. Release and
comparison requests publish observations they can reuse across members.
A standalone dump can read an existing observation. On a miss it uses
the observation for its single binding pass and leaves reuse of the
result to the whole-snapshot cache.

### D4. Equivalence is the acceptance criterion

For every input, `bind(observe(X, class(E)), E)` must equal today's
export-bound parse of `X` with exports `E`. The equivalence is checked
field by field over the snapshot, identities included. A differential test
runs it over:

- the example catalog (`catalog/ground_truth.json` cases);
- the field-shapes corpus;
- the edit-corpus PR tier;
- recorded oneDAL, oneDNN and MKL releases, once per member.

A difference is either a bug in the migration or a documented
correction (with its own changelog entry and ground-truth update). It is
never silently accepted.

CastXML members that bind a different linker spelling rebuild their
SemanticIR when the selected identity or duplicate membership changes.
Extractor generation 139 records the correction for older release dumps
that could retain the neutral identities after binding.

## Migration

Each step is its own PR and keeps the full suite green. No step changes
output.

1. **Surface type and the differential harness.** Add `HeaderSurface` and
   `bind()` as an identity: the surface wraps today's neutral parse, and
   `bind()` re-runs the legacy parser. Add the equivalence harness from D4.
2. **Move A decisions** (visibility, `ExportMatch`, `judged_public`, the
   ctor/dtor fallback, CPO linkage, deleted comparisons) from the parsers
   into `bind()`, one rule per commit, under the harness.
3. **Move B decisions** (the extern-"C" override for functions and
   variables). `cxx_only_files` splits into its header-evidence part, which
   stays in the surface, and its export part, which moves to `bind()`.
   Identity construction moves after binding.
4. **Parse class (D2).** Compute the language mode and ABI target before
   observation. Key `observe()` on them. Make the record-traits join
   export-independent.
5. **Cache (D3)** and wire the release public-surface pass and member
   dumps to one surface.
6. **clang backend** produces `HeaderSurface`; its binding code is deleted.
7. **Delete** the export-bound legacy parse, the neutral-factory seam and
   `exported_dynamic`/`exported_static` on the parser contexts.

## Consequences

- One XML-to-model parse per release and parse class instead of N+1.
  Estimated cold oneDAL saving: ~30 s of the ~42 s parse time. A warm run
  with unchanged headers skips the parse entirely.
- Binding rules live in one place, are shared by both backends and are
  testable without a compiler.
- A scalar `dump` of one library is the one-member case of the same path
  (ADR-063): `observe()` then `bind()`. It costs one extra linear pass over
  the declarations.
- The record-traits clang join may now run for a surface where no member
  would have needed it. That run happens once per surface, not per member.
- Step 3 moves identity construction after binding. Anything keyed on a
  function's identity during parsing must move with it. The harness is what
  proves it did.

## Alternatives considered

- **Keep the per-member parse; share pure helper caches across members.**
  This saves part of the time (~10–15 s on oneDAL) and leaves both the
  coupling and the duplicated binding rules in place. Rejected as the
  long-term shape. It is still a valid stopgap.
- **Parse neutrally, then rewrite declarations per member.** This is
  "slower and lossy" (the `parse_header_ast_fields` docstring) only if the
  neutral parse drops candidates. D1 makes keeping every candidate the
  surface's contract, and D4 checks it.
