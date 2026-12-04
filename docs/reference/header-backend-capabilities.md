---
doc_type: reference
audience:
  - library-maintainer
  - contributor
canonical_for:
  - ast-frontend-resolution
level: advanced
lifecycle: active
generated: false
---

# Header-Backend Capabilities (CastXML vs. direct-clang vs. hybrid)

abicheck's L2 (header) evidence layer has two interchangeable parsers behind
one backend selector, plus a merge of the two.

> **There is no `--ast-frontend` flag.** The backend selector, and the whole
> compile-context family this page's exception box discusses, are
> `.abicheck.yml` keys only — `compile.frontend`,
> `compile.ast_frontend_fallback`, `compile.allow_unsupported_castxml`. No CLI
> override survives on any command, and there is no per-side spelling. The
> resolution semantics below (auto/fallback/device-context rejection) are
> unchanged; only the spelling moved. The column headings below keep the
> historical flag spelling as the *name of each backend*; read
> `compile.frontend: castxml` wherever a table says `--ast-frontend castxml`.
> See [Dump & Compare Flags](../use/dump-compare-flags.md) and the
> [Config File Reference](../reference/config-file.md).

| `--ast-frontend` | What runs | When to pick it |
|------------------|-----------|-----------------|
| `castxml` (default) | CastXML's XML dump, produced by its own bundled real compiler | The default. It is the only backend that computes record layout on its own. |
| `clang` | `clang -ast-dump=json`, parsed by `dumper_clang.py` | A host with clang but no CastXML, or headers CastXML chokes on. |
| `hybrid` | Both, merged castxml-first with per-fact provenance | Recovering facts each backend alone gets wrong — notably CastXML's synthesized constructor/destructor keys. |
| `auto` | Resolves to `castxml` (or the `ABICHECK_AST_FRONTEND` pin) and never silently switches producer; it falls back to `clang` for a recognized toolchain-version mismatch, an unsupported CastXML release, or a direct-include-guard failure only when you opt in with `--allow-ast-frontend-fallback` (or `ABICHECK_ALLOW_AST_FALLBACK=1`) | The usual choice when you don't care, as long as CastXML is installed — with no opt-in and no CastXML at all, it fails asking you to install one or pick `clang` explicitly. |

> **Exception: `--frontend-context device`.** CastXML has no SYCL/DPC++
> host/device context concept, and `hybrid` (castxml+clang merge) has none
> either, so a non-`host` `--frontend-context` under `auto` **resolving to
> castxml** — whether that's `--ast-frontend auto` spelled out, or no
> `--ast-frontend` flag at all, with no `ABICHECK_AST_FRONTEND` pin —
> skips CastXML and routes straight to `clang`, no
> `--allow-ast-frontend-fallback` opt-in needed, since this isn't the
> toolchain-error fallback above, it's `auto` recognizing CastXML can't
> satisfy the request at all. Any way of **pinning** the resolved backend
> away from plain castxml-or-clang is rejected outright instead: an
> **explicit** `--ast-frontend castxml`, `auto` pinned to castxml via
> `ABICHECK_AST_FRONTEND=castxml` (an env pin is honored the same as an
> explicit flag, not silently overridden by the device request), and
> `hybrid` — explicit or `auto` pinned via `ABICHECK_AST_FRONTEND=hybrid`
> — all reject a non-`host` context. Explicit `--ast-frontend clang`
> satisfies it directly, and so does `auto` pinned to clang via
> `ABICHECK_AST_FRONTEND=clang` — resolving to `clang` either way skips
> the castxml/hybrid rejection paths entirely, the same as picking clang
> outright. On `compare`, the per-side `--ast-frontend old=`/
> `--ast-frontend new=` overrides count the same way for their own side
> only: `--ast-frontend old=castxml` pins the old side exactly like a
> shared `--ast-frontend castxml` would, rejecting a device context on
> that side even while the new side (left at `auto`, unpinned) routes to
> clang normally.

The two parsers produce the **same** `AbiSnapshot` fields, but not the same
*values* for every field — and a comparison that mixes producers is a real,
supported scenario (a persisted baseline dumped on one host, compared on
another). This page is the per-fact contract for that.

> **Comparability, not just curiosity.** Where the two backends disagree about
> whether a fact is *knowable*, a naive comparison reports the difference as an
> ABI change. Every such fact is either populated on both sides, gated by a
> per-declaration producer check (`fact_provenance.py`), or gated by a
> snapshot-level reliability flag — see [Snapshot Format](snapshot-format.md)'s
> schema-version history for which mechanism guards which fact.

### C++26 embedded resources

Use `compile.frontend: clang` for public headers that initialize
`constexpr unsigned char` arrays with `#embed`. With a Clang version that
accepts the directive, abicheck compares the complete initialized values of
list-initialized arrays of up to 64 elements on targets with eight-bit bytes.
Changes to the resource can produce `constant_changed` with the same
header and ELF exports. CastXML 0.8.0 with bundled Clang 20.1.8 aborts when
serializing the embed expression.

## Fact matrix

The tables below are generated from `scripts/backend_capabilities.py`, which
also carries the reasoning for each row. `tests/test_backend_capability_matrix.py`
re-derives what each parser *actually* populates — by reading
`dumper_castxml.py`/`dumper_clang.py` with `ast` — and fails if the published
claim and the code disagree, so this page cannot silently go stale the way a
hand-typed table would.

<!-- BEGIN GENERATED: backend-capability-matrix -->
<!-- The tables in this section are GENERATED by scripts/gen_backend_capability_matrix.py — do not edit by hand. Run `python scripts/gen_backend_capability_matrix.py` to regenerate. The data (and the reasoning behind each row) lives in scripts/backend_capabilities.py. -->

Across the 186 fields of the 6 declaration types the two header-AST backends build, 156 are facts a header parse can carry at all. Of those, **33 differ between the two backends**: 12 only CastXML's own parse populates, 9 only direct-clang's does, and the rest a difference of precision rather than presence. (A 🔧 row counts for neither — the plain parse computes it on neither backend.)

| Cell | Meaning |
|------|---------|
| ✅ Yes | The backend's own parse populates this fact. |
| ⚠️ Partial | Populated, but narrower or less precise than the sibling backend's value — the note says how. |
| 🔧 Companion tool | Populated only when the optional LibTooling layout companion (`ABICHECK_CLANG_LAYOUT_TOOL`, G28 Phase 4) is configured; the plain `clang -ast-dump=json` parse computes no record layout. |
| ❌ No | The backend omits this constructor keyword. Constructor bridges and later passes can still populate the field. |
| — n/a | No header-AST backend populates it — another layer owns the fact (DWARF, the ELF symbol table, the provenance pass), or nothing does. |

### `Function`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `mangled` | ✅ Yes | ✅ Yes | ✅ Yes | castxml cannot always recover a real mangled name for a constructor/destructor and synthesizes a placeholder key; a hybrid merge reconciles those against clang's real Itanium name (`workflows.dump.hybrid_identity.match_synthetic_ctor_dtor`). |
| `return_type` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `params` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `visibility` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_virtual` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_noexcept` | ⚠️ Partial | ✅ Yes | ⚠️ Partial | castxml writes no `noexcept`, so the castxml backend reads it from the clang AST of the same header (`extract/headers/castxml/clang_semantics_join.py`). Without clang, or for a function the join does not cover, a function declared in a header that spells `noexcept`/`throw`/`nothrow` is `None` (not observed): the detector declines it and the assurance rollup names the dimension. C++20 concept/constraint tables (`AbiSnapshot.cxx_concept_constraints`) come from the same join. |
| `is_noexcept_fact` | ✅ Yes | ❌ No | ✅ Yes | Fact[bool] sibling of is_noexcept: the castxml backend passes it explicitly (NOT_COLLECTED when its clang join did not read a specification the header spells); the clang backend passes the bool and the bridge derives Fact.present. Stored as the abicheck.noexcept_unobserved extension fact, not a record key. |
| `is_extern_c` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `vtable_index` | ✅ Yes | ❌ No | ✅ Yes | castxml numbers each virtual's slot; the clang backend passes `None` even though it reconstructs the vtable itself (`extract/headers/clang/vtable.py`), so slot-order findings need castxml. |
| `source_location` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_static` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_const` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_volatile` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_pure_virtual` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_deleted` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `deleted_from_dwarf` | — n/a | — n/a | — n/a | Set from DWARF's `DW_AT_deleted` (`dwarf_snapshot.py`). |
| `is_inline` | ✅ Yes | ✅ Yes | ✅ Yes | Inline linkage, explicit or implicit. castxml's frontend resolves implicit inline before emitting; clang's JSON emits its `inline` key only for the written keyword, so the clang backend reconstructs the implicit forms (`extract/headers/clang/inline_semantics.py`). This row read _FULL/_FULL while the two actually disagreed on every constexpr/in-class declaration. |
| `access` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `return_pointer_depth` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `elf_visibility` | — n/a | — n/a | — n/a | Read from the binary's own symbol table (`dumper_elf_symbols.py`). |
| `ref_qualifier` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_explicit` | ✅ Yes | ✅ Yes | ✅ Yes | CastXML bridges from the observed is_explicit_fact in Function.__post_init__. |
| `module_export` | ❌ No | ⚠️ Partial | ❌ No | The Clang module export pass records a primary module name and direct import visibility for C-linkage functions after parsing. CastXML supplies no module export observation. *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `is_explicit_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Fact[bool \| None] sibling of is_explicit. Both backends now construct it directly as an explicit kwarg -- Fact.present(is_explicit) for a Constructor/Method/Converter (castxml) or CXXConstructorDecl/CXXConversionDecl (clang), Fact.not_applicable() otherwise -- since a kind where `explicit` is conceptually inapplicable is a confirmed non-gap, not missing evidence the generic bridge should read as NOT_COLLECTED (Codex review, PR #982). |
| `is_hidden_friend` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_hidden_friend_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_explicit_fact -- see that row's own note. |
| `source_header` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `source_header_fact` | — n/a | — n/a | — n/a | Fact[str \| None] sibling of source_header, mirroring RecordType/EnumType/Variable.source_header_fact exactly -- another layer (provenance.tag_provenance()) owns it. |
| `origin` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `is_variadic` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_variadic_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_explicit_fact -- see that row's own note. |
| `contract_attributes` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `contract_attributes_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_explicit_fact -- see that row's own note. |
| `exception_spec` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `exception_spec_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_explicit_fact -- see that row's own note. |
| `deprecated` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `deprecated_fact` | ❌ No | ❌ No | ❌ No | Fact[str \| None] sibling of deprecated. NONE for both backends because neither names the keyword -- each passes the real value and the dataclass's own __post_init__ bridge derives the Fact, the same honest reading this matrix already records for every other bridge-derived sibling. Availability is carried by AbiSnapshot.clang_deprecation_facts_reliable. |
| `is_override` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C backend audit, from a real `OverrideAttr` child node (`dumper_clang._clang_method_is_override`). |
| `is_override_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Same shape as is_explicit_fact above: both backends now construct it directly as Fact.present(is_override) for a kind in their own OVERRIDE_ELIGIBLE_KINDS set, Fact.not_applicable() otherwise (Codex review, PR #982). |
| `is_final` | ✅ Yes | ✅ Yes | ✅ Yes | The `final` virt-specifier of a virtual member function: castxml's `attributes` token, clang's `FinalAttr` child node (`clang_method_is_final`); None for a non-virtual declaration. |
| `hidden_friend_owner` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `hidden_friend_owner_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Same shape as is_explicit_fact -- both backends now construct it directly as Fact.present(owner) for a real hidden friend, Fact.not_applicable() otherwise (Codex review, PR #982). |
| `elf_binding` | — n/a | — n/a | — n/a | Read from the binary's own symbol table (`dumper_elf_symbols.py`). |
| `declared_in_headers_fact` | — n/a | — n/a | — n/a | The three facts `Visibility` used to conflate, split (see `abicheck/model/surface_facts.py`): this one is "a header this run parsed declares this entity". Both header-AST backends assert it (`extract/surface_fact_producers.header_ast_surface_facts`); a producer with no header evidence leaves it unknown, never False. |
| `in_public_contract_fact` | — n/a | — n/a | — n/a | "Belongs to the promised public contract for this run's scope selection." Both backends assert it positively from a confirmed export; the stronger, scope-aware evidence is added by `provenance.tag_provenance` from a real public-header set, which is another layer's contribution, and a non-public origin is never written as a confirmed negative. |
| `binary_exported_fact` | — n/a | — n/a | — n/a | "The artifact's export table carries a symbol for this entity." Both backends resolve it from the same export-table lookup their `visibility` already used; unknown -- not False -- for a header-only dump, which has no export table to have been absent from. |
| `elf_binding_fact` | — n/a | — n/a | — n/a | Fact[SymbolBinding \| None] sibling of elf_binding, mirroring Variable.elf_binding_fact exactly -- another layer (dumper_elf_symbols._populate_elf_visibility) owns it, kept in sync explicitly since it sets elf_binding by attribute assignment, never re-running __post_init__. |
| `constexpr_function_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Explicit non-immediate functions; CastXML uses the Clang semantic join or a proven negative. |
| `is_inline_fact` | ❌ No | ❌ No | ❌ No | Fact[bool] sibling of is_inline, bridge-derived on both backends the same way is_restrict_fact is; guarded by the stale 'inline' fact family (model.snapshot_reliability). |
| `template_param_defaults_fact` | ❌ No | ⚠️ Partial | ❌ No | Schema v64. clang records the spelled default of each parameter of a function template's pattern (`extract/headers/clang/function_template_defaults.py`); a default whose spelling is not read leaves the pattern NOT_COLLECTED. castxml emits no function-template pattern, so this fact stays NOT_COLLECTED there; both backends also record every template's defaults in `AbiSnapshot.cxx_template_defaults` from the clang AST (castxml through its clang join), which is what a castxml run compares. *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `explicit_instantiation_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Schema v65. clang reads how the header declared an instance (explicit instantiation declaration/definition, explicit specialization, or absent) from a text AST pass gated by a header prefilter (`extract/headers/clang/explicit_instantiation.py`); PARTIAL because a class-template scope is spelled by its bare name, so two instances of one template in a translation unit read UNSUPPORTED. Template-enabled CastXML reports the instantiation kind directly. With older producers only an explicit specialization is recognizable from its template<> line. |
| `member_kind_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Both backends read it from the declaration's AST node kind (`extract/headers/member_kind.py`): clang's FunctionDecl / CXXMethodDecl / CXXConversionDecl / CXXConstructorDecl / CXXDestructorDecl, castxml's Function / OperatorFunction / Method / OperatorMethod / Converter / Constructor / Destructor, with `static` splitting static from non-static members. |
| `is_compiler_generated` | ✅ Yes | ⚠️ Partial | ✅ Yes | CastXML reads its `artificial="1"` XML attribute. Clang records generated equality from defaulted member and hidden-friend comparisons, including deleted hidden friends. Other implicit declarations are omitted. |
| `is_compiler_generated_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_explicit_fact -- see that row's own note. |
| `entity_id` | ✅ Yes | ✅ Yes | ✅ Yes | The parse-time `model.identity.EntityId` carrier. Both backends resolve one from the typed scope path they record during their own walk. Runtime-only -- never serialized, so a reloaded snapshot carries None; a hybrid merge does not backfill it, so a hybrid snapshot keeps castxml's. |
| `ownership_fact` | — n/a | — n/a | — n/a | Owner/contract/rule id, stamped after the parse by `extract.ownership_stamp` from the declaring file -- neither backend's parser sets it, and it is identical for both. Persisted in `AbiSnapshot.extraction_scope`. |
| `resolved_pack_index_return` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Both frontends resolve supported concrete pack-index returns for stable C-linkage exports. CastXML joins Clang type evidence to its own declaration. The declarations-section extension preserves the resolved spelling in saved snapshots. |
| `return_type_identities_fact` | ✅ Yes | ⚠️ Partial | ✅ Yes | Schema v54: the qualified names of the records/enums this type slot resolves to, walked through castxml's own id-referenced type graph (`extract/headers/castxml/type_resolution.type_identities`). clang is `PARTIAL` since extractor generation 52: `-ast-dump=json` gives a slot only as a `qualType` string, so `extract/headers/clang/type_identity.py` resolves it by scoped lookup over the parse's own records, enums, aliases and using-directives, and records `PRESENT` only for a slot naming exactly one record/enum unambiguously. A builtin, a template instance, an ambiguous lookup or anything else stays NOT_COLLECTED (never an empty `PRESENT`), and the public-surface walk falls back to the spelling-only answer for it (docs/contribute/known-gaps.md). |
| `return_by_value_fact` | ✅ Yes | ⚠️ Partial | ✅ Yes | Schema v70: whether the return type is a record passed by value (`Fact[bool]`). castxml reads it from its type graph (`extract/headers/castxml/return_by_value.py`): a Struct/Class/Union is by value; a pointer, a reference or a fundamental/enum is not. clang is `PARTIAL`: `-ast-dump=json` gives only the desugared `qualType`, so `extract/headers/clang/type_identity.py` decides it from the declarator and the unambiguous record/enum declaration of the desugared return type; an ambiguous or unresolved name stays NOT_COLLECTED. |
| `return_type_abi_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Schema v69 Fact[AbiFundamental] sibling: the fundamental ABI fact (encoding, size, alignment, lanes) of this slot. Both header backends record it for builtins only; a non-fundamental type stays NOT_COLLECTED. |

### `Variable`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `explicit_instantiation_fact` | ❌ No | ⚠️ Partial | ❌ No | Schema v65: the same clang text-pass evidence as Function.explicit_instantiation_fact, for a static data member of an explicitly instantiated class template and a namespace-scope variable template instance. castxml does not record the declaration kind. *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `mangled` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `type` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `visibility` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `source_location` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_const` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_static` | ✅ Yes | ✅ Yes | ✅ Yes | PR #1024 review: mirrors Function.is_static exactly (same castxml static="1" XML attribute / clang storageClass == "static" AST field) -- closes tu_merge._variable_key's own documented plain-C/extern "C" static-vs-external identity gap. |
| `value` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | clang side: const initializers, plus inline arithmetic variables (VarDecl.inline), extractor generation 30. castxml side wired in G31 Phase C continued (schema v24), restricted to `is_const` (mirroring `_iter_public_constants`'s own filter a few methods below — an unevaluated, non-const initializer can be an arbitrary runtime expression like `init="f()"`, verified empirically, which is not the "compile-time constant" this field's own docstring promises). No reliability flag needed: `diff_types_abicc_parity._diff_var_values` already declines per-pair unless BOTH sides are non-`None`, so a legacy blanket-`None` side is silently skipped rather than misread. A public constant's value ALSO reaches a snapshot through `AbiSnapshot.constants` — the two are independent paths, not a duplication of one another. |
| `access` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired at extractor generation 54 from the walk's access context (the specifier in force, else the record default); `compare.declaration_facts.records_variable_access` declines a clang snapshot older than that. castxml side wired in G31 Phase C continued (schema v24), reusing the same structured `access` attribute already read for `Function`/`TypeField` — verified against real castxml output that a static class member's `<Variable>` element carries it too. `diff_symbols._diff_var_access` never compares a "hybrid" snapshot — see `the stale 'castxml_var_access' fact family (model.snapshot_reliability)`'s own docstring) and gates on that reliability flag for the pre-v24-legacy-baseline case. |
| `access_fact` | ❌ No | ❌ No | ❌ No | Fact[AccessLevel] sibling of access. NONE for both backends because neither names the keyword -- each passes the real value and Variable.__post_init__'s bridge derives the Fact. Availability is carried by the stale 'castxml_var_access' fact family (model.snapshot_reliability). |
| `elf_visibility` | — n/a | — n/a | — n/a | Read from the binary's own symbol table (`dumper_elf_symbols.py`). |
| `source_header` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `source_header_fact` | — n/a | — n/a | — n/a | Fact[str \| None] sibling of source_header, mirroring RecordType.source_header_fact/EnumType.source_header_fact exactly -- another layer (provenance.tag_provenance()) owns it. |
| `origin` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `alignment_bits` | ❌ No | ⚠️ Partial | ❌ No | castxml passes no literal alignment_bits keyword: it constructs alignment_bits_fact (see that row), which the bridge copies here. clang reads only an explicit `alignas`/`__attribute__((aligned))` override, never a type's natural alignment — a tracked gap that leaves `exported_object_alignment_reduced` without corroboration on a clang-only host (see `dumper_clang.py`'s module docstring). *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `alignment_bits_fact` | ⚠️ Partial | ❌ No | ⚠️ Partial | Fact[int \| None] sibling of alignment_bits. castxml writes no align on a Variable or Typedef, so its parse records the type's natural alignment: PRESENT only when neither the variable's file nor a typedef's in its type chain spells an alignment specifier (extract/headers/castxml/variable_alignment.py), else PARTIAL, a lower bound that never vetoes an address reduction (extractor generation 51). clang passes the legacy alignment_bits keyword, which the generic bridge_legacy_and_fact in __post_init__ turns into this fact, so its NONE reflects literal-keyword evidence only, not runtime behavior. |
| `deprecated` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `deprecated_fact` | ❌ No | ❌ No | ❌ No | Same shape as Function.deprecated_fact -- see that row's own note. |
| `elf_binding` | — n/a | — n/a | — n/a | Read from the binary's own symbol table (`dumper_elf_symbols.py`). |
| `initializer_hex` | — n/a | — n/a | — n/a | Generation 82: read from the exported object's own file-backed, non-writable section by the ELF path, not from a header backend. |
| `declared_in_headers_fact` | — n/a | — n/a | — n/a | The three facts `Visibility` used to conflate, split (see `abicheck/model/surface_facts.py`): this one is "a header this run parsed declares this entity". Both header-AST backends assert it (`extract/surface_fact_producers.header_ast_surface_facts`); a producer with no header evidence leaves it unknown, never False. |
| `in_public_contract_fact` | — n/a | — n/a | — n/a | "Belongs to the promised public contract for this run's scope selection." Both backends assert it positively from a confirmed export; the stronger, scope-aware evidence is added by `provenance.tag_provenance` from a real public-header set, which is another layer's contribution, and a non-public origin is never written as a confirmed negative. |
| `binary_exported_fact` | — n/a | — n/a | — n/a | "The artifact's export table carries a symbol for this entity." Both backends resolve it from the same export-table lookup their `visibility` already used; unknown -- not False -- for a header-only dump, which has no export table to have been absent from. |
| `elf_binding_fact` | — n/a | — n/a | — n/a | Fact[SymbolBinding \| None] sibling of elf_binding -- another layer (dumper_elf_symbols._populate_elf_visibility) owns it, kept in sync explicitly since it sets elf_binding by attribute assignment, never re-running __post_init__. |
| `entity_id` | ✅ Yes | ✅ Yes | ✅ Yes | The parse-time `model.identity.EntityId` carrier. Both backends resolve one from the typed scope path they record during their own walk. Runtime-only -- never serialized, so a reloaded snapshot carries None; a hybrid merge does not backfill it, so a hybrid snapshot keeps castxml's. |
| `ownership_fact` | — n/a | — n/a | — n/a | Owner/contract/rule id, stamped after the parse by `extract.ownership_stamp` from the declaring file -- neither backend's parser sets it, and it is identical for both. Persisted in `AbiSnapshot.extraction_scope`. |
| `type_identities_fact` | ✅ Yes | ❌ No | ✅ Yes | Schema v54: the qualified names of the records/enums this type slot resolves to, walked through castxml's own id-referenced type graph (`extract/headers/castxml/type_resolution.type_identities`). clang resolves only function parameter/return slots (`extract/headers/clang/type_identity.py`, extractor generation 52); this slot stays NOT_COLLECTED on clang and the exact public-surface walk falls back to the spelling-only answer (docs/contribute/known-gaps.md). |
| `type_abi_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Schema v69 Fact[AbiFundamental] sibling: the fundamental ABI fact (encoding, size, alignment, lanes) of this slot. Both header backends record it for builtins only; a non-fundamental type stays NOT_COLLECTED. |

### `TypeField`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `type` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `offset_bits` | ✅ Yes | 🔧 Companion tool | ✅ Yes | clang's JSON AST computes no record layout; the field offset arrives only from the optional layout companion tool, or from DWARF via `dumper_layout_backfill.py`. |
| `is_bitfield` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `bitfield_bits` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_const` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_const_fact` | ❌ No | ❌ No | ❌ No | Fact[bool] sibling of is_const, and the phase's first case-(a) conversion. NONE for both backends because neither names the keyword: each passes the real is_const value and TypeField.__post_init__'s generic bridge derives Fact.present(...) from it -- the same honest reading this matrix already records for RecordType's own bridge-derived case-(b) siblings. Availability for this field is carried by the stale 'header_cv' fact family (model.snapshot_reliability), not by either backend's own construction. |
| `is_volatile` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_volatile_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_const_fact -- see that row's own note. |
| `is_mutable` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_mutable_fact` | ❌ No | ❌ No | ❌ No | Same shape as is_const_fact -- see that row's own note. DWARF (outside this matrix's own header-AST scope) states Fact.unsupported() explicitly here: it has no DW_AT for `mutable` at all, so its blanket False is a producer limitation, not a determined fact. |
| `access` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `default` | ✅ Yes | ⚠️ Partial | ✅ Yes | Both populate it (clang side in G31 Phase C, schema v20), but the VALUES are not cross-comparable: castxml keeps the verbatim source expression where clang falls back to a structural fingerprint, so the detector requires the same producer on both sides rather than merely a known one. |
| `default_fact` | ❌ No | ❌ No | ❌ No | Fact[str \| None] sibling of default. NONE for both backends for the same reason as is_const_fact -- each passes the real value and TypeField.__post_init__'s bridge derives the Fact. Availability is carried by AbiSnapshot.clang_field_initializer_facts_reliable. |
| `deprecated` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `deprecated_fact` | ❌ No | ❌ No | ❌ No | Same shape as default_fact -- see that row's own note; guarded by the stale 'clang_deprecation' fact family (model.snapshot_reliability) instead. |
| `type_identities_fact` | ✅ Yes | ❌ No | ✅ Yes | Schema v54: the qualified names of the records/enums this type slot resolves to, walked through castxml's own id-referenced type graph (`extract/headers/castxml/type_resolution.type_identities`). clang resolves only function parameter/return slots (`extract/headers/clang/type_identity.py`, extractor generation 52); this slot stays NOT_COLLECTED on clang and the exact public-surface walk falls back to the spelling-only answer (docs/contribute/known-gaps.md). |
| `type_abi_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Schema v69 Fact[AbiFundamental] sibling: the fundamental ABI fact (encoding, size, alignment, lanes) of this slot. Both header backends record it for builtins only; a non-fundamental type stays NOT_COLLECTED. |

### `RecordType`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `kind` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `size_bits` | ✅ Yes | 🔧 Companion tool | ✅ Yes | castxml runs a real compiler and computes layout; the plain clang AST parse leaves it `None` so the layout detectors skip an unknown-vs-unknown comparison (DWARF stays the layout authority). |
| `alignment_bits` | ✅ Yes | 🔧 Companion tool | ✅ Yes | Same layout split as `size_bits`. |
| `fields` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `bases` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `bases_fact` | ✅ Yes | ✅ Yes | ✅ Yes | `Fact[list[str]]` sibling of `bases`. Both backends construct it directly (`model.record_layout_facts()`) alongside `bases` itself, opaque records included. |
| `virtual_bases` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `virtual_bases_fact` | ✅ Yes | ✅ Yes | ✅ Yes | `Fact[list[str]]` sibling of `virtual_bases` — see `bases_fact`. |
| `base_access_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Base name -> access specifier (public/protected/private). Both header backends read it (castxml `<Base access>`, clang's base `access`); a base with no recognised specifier makes the whole map not collected. DWARF does not record it. Activates `BASE_CLASS_ACCESS_NARROWED`. |
| `cxx_direct_bases_fact` | ✅ Yes | ⚠️ Partial | ✅ Yes | Ordered direct-base identities, virtuality and access. CastXML follows base declaration IDs in XML. Direct Clang records a list when every base resolves through its supported lexical or alias lookup. Unresolved lists remain unknown. |
| `vtable` | ✅ Yes | ✅ Yes | ✅ Yes | clang's is a reconstruction over the AST (`extract/headers/clang/vtable.py`, G31 Phase C, schema v21) rather than a compiler-emitted table; castxml's comes from its own bundled compiler. Both are transitively inherited across bases. |
| `vtable_fact` | ✅ Yes | ✅ Yes | ✅ Yes | `Fact[list[str]]` sibling of `vtable` — see `bases_fact`. |
| `source_location` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_union` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_opaque` | ✅ Yes | ✅ Yes | ✅ Yes | Closed in PR #719: `parse_types` previously skipped every non-definition record entirely (so an opaque handle type `struct A;` alone was *absent* from a clang snapshot rather than present with `is_opaque=True`, unlike castxml). Now emits an opaque stub for a forward-declaration-only identity, collapsing to the definition (never opaque) when both a forward decl and a definition share one identity in the same TU — verified against real clang 18 output that both land as separate `CXXRecordDecl`/`RecordDecl` nodes. No explicit hybrid backfill needed: castxml sees the identical header text, so its own real `is_opaque` already answers correctly for a type present on both backends; a clang-only opaque entity reaches a hybrid snapshot correctly via the ordinary clang-only-append path. |
| `is_final` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `is_final_fact` | ✅ Yes | ✅ Yes | ✅ Yes | `Fact[bool \| None]` sibling of `is_final`. Same convention as `bases_fact`/`vtable_fact` above: both backends construct it directly, as an explicit kwarg (`Fact.present(is_final)`) rather than relying on `RecordType.__post_init__`'s generic legacy-value bridge, since `is_final` is always a concrete bool on the header-AST path (never a placeholder), matching `is_final`'s own row. |
| `is_template_pattern` | ❌ No | ✅ Yes | ✅ Yes | castxml emits template *instantiations*, never the uninstantiated pattern, so it has nothing to mark. OR-merged by the hybrid merge since PR #719 (a plain bool, not an Optional tri-state -- castxml's own `False` is never itself the backfill trigger the way a `None` is elsewhere in this table) -- verified against real castxml 0.6.3 + clang 18 output that this is empirically inert for the current producer pair, since a clang template pattern never shares a type_map_key with any castxml-matched concrete type; a pattern reaches a hybrid snapshot only through the clang-only append path, which already preserves the flag on its own. |
| `has_anonymous_aggregate_fields` | ❌ No | ✅ Yes | ✅ Yes | clang flattens an anonymous struct/union into its parent and records that it did, which `dumper_layout_backfill.py` uses when matching DWARF fields. OR-merged by the hybrid merge since PR #719 (same plain-bool OR-merge as `is_template_pattern` above, not the `None`-check pattern) -- unlike that field this one is not provably inert: an opaque/incomplete castxml record could legitimately reach the merge with an empty `fields` list for a genuinely anonymous-aggregate-only record, where clang's `True` is the only signal available. |
| `source_header` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `source_header_fact` | — n/a | — n/a | — n/a | `Fact[str \| None]` sibling of `source_header`. Same non-header ownership as the legacy field — `provenance.tag_provenance()` keeps both representations in sync via an explicit post-construction update (mirroring `resolve_vptr_offset_bits()`'s pattern), since it sets `source_header` by plain attribute assignment, which never re-runs `RecordType.__post_init__`'s bridge. |
| `origin` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `data_size_bits` | ⚠️ Partial | 🔧 Companion tool | ⚠️ Partial | The tail-padding-excluded size. castxml's parse derives it from the emitted size and member/base offsets under the Itanium POD-for-layout rule (`extract/headers/castxml/data_size.py`), leaving it unknown where GCC and Clang disagree (a constructor defaulted or deleted on first declaration, a `[[no_unique_address]]` member, a possibly hidden deleted member); plain clang computes none, it arrives from the layout companion tool. |
| `data_size_bits_fact` | ❌ No | ❌ No | ❌ No | `Fact[int \| None]` sibling of `data_size_bits`. Unlike `bases_fact`/`vtable_fact`/`is_final_fact`, neither backend passes this keyword literally at `RecordType(...)` construction — it is correctly derived by the generic `bridge_legacy_and_fact` bridge in `__post_init__` from whatever legacy value the constructor call (or a later `replace_with_fact_sync` layout backfill — `dumper_layout_backfill.py`, `clang_layout_tool.py`) actually supplies, so `NONE` here reflects literal-keyword evidence, not runtime behavior (see fact_registry.py's own entry for this field's real, correct availability semantics). |
| `is_standard_layout` | ⚠️ Partial | ✅ Yes | ✅ Yes | A semantic trait clang computes independent of any layout pass (`definitionData.isStandardLayout`, present only when true). castxml derives it tri-state from [class.prop]/3 over the fields, access specifiers, bases and virtual members it emits (`extract/headers/castxml/record_traits.py`), unknown where a base cannot be resolved. Activates `STANDARD_LAYOUT_LOST`. |
| `is_standard_layout_fact` | ❌ No | ❌ No | ❌ No | `Fact[bool \| None]` sibling of `is_standard_layout`. Same shape as `data_size_bits_fact` above — derived by the generic `__post_init__` bridge, not a literal constructor keyword, so `NONE` reflects scan evidence only. |
| `trivial_for_calls` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Confirmed C++ call triviality of a complete record. CastXML joins the Clang semantic pass. |
| `is_trivially_copyable` | ⚠️ Partial | ✅ Yes | ✅ Yes | clang computes the trait; castxml derives it tri-state from the special members it emits (`extract/headers/castxml/record_traits.py`); a first-declaration `= default` member is trivial. Activated `TRIVIALLY_COPYABLE_LOST`. |
| `is_trivially_copyable_fact` | ❌ No | ❌ No | ❌ No | Same shape as `is_standard_layout_fact` — see that row's own note. |
| `vptr_offset_bits` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Both backends apply the same `0`-if-polymorphic heuristic — the Itanium primary-base rule — so neither tracks a secondary vtable's placement under multiple inheritance. Only DWARF reads the compiler's own artificial vptr member for a real offset. |
| `vptr_offset_bits_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | `Fact[int \| None]` sibling of `vptr_offset_bits`. Unlike `bases_fact`/`virtual_bases_fact`/`vtable_fact`, this one is `PARTIAL` on both backends, not `FULL` — `Fact.partial(...)`, not `Fact.present(...)` — matching `vptr_offset_bits`'s own row exactly: the wrapped value is still the `0`-if-polymorphic Itanium primary-base heuristic, which does not track a secondary vtable's placement under multiple inheritance, so the wrapper states that caveat rather than asserting full determination (a review round on the PR that added this row caught the earlier `FULL` claim contradicting the legacy field's own row one line above it). |
| `base_offsets` | ✅ Yes | 🔧 Companion tool | ✅ Yes | Same layout split as `size_bits`. |
| `qualified_name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `cxx_designator_order` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Clang reads direct member declaration order for supported C++ aggregates. CastXML uses the Clang semantic join. Both leave the value unknown for unsupported declarations. |
| `qualified_name_fact` | ✅ Yes | ✅ Yes | ✅ Yes | `Fact[str \| None]` sibling of `qualified_name`. Both backends construct it directly (`Fact.present(qualified_name)`), unlike `data_size_bits_fact`/`is_standard_layout_fact`/etc — `qualified_name`'s own `None` return is overwhelmingly a genuine, confirmed 'no enclosing scope' determination on both header-AST paths (a real cycle/depth-cap walk failure on the castxml side is a pathological, essentially unobserved edge case — see the construction site's own comment), so relying on the generic bridge's coarser None-means-omitted default would misreport confirmed evidence as not collected for the common case. |
| `is_abstract` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C backend audit, from `definitionData.isAbstract` (`dumper_clang._clang_record_is_abstract`) — real semantic computation (an inherited-and-unoverridden pure virtual counts), not just a direct-declaration check. |
| `is_abstract_fact` | ❌ No | ❌ No | ❌ No | `Fact[bool \| None]` sibling of `is_abstract`. Deliberately NOT constructed as an explicit `Fact.present(is_abstract)` keyword the way `is_final_fact` is -- `is_abstract` is genuinely `None` on castxml for an opaque/incomplete record (no member list to judge from), so an explicit `Fact.present(None)` there would misreport a real not-collected case as a confirmed determination. The generic `__post_init__` bridge already gets this right (`None` legacy value -> `not_collected()`, a real bool -> `present(...)`), so `NONE` here reflects literal-keyword scan evidence only, not runtime behavior. |
| `deprecated` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `deprecated_fact` | ❌ No | ❌ No | ❌ No | Same shape as Function.deprecated_fact -- see that row's own note. |
| `specialization_declared_fact` | ✅ Yes | ❌ No | ✅ Yes | Schema v61. castxml gives an implicit instantiation the primary template's location and an explicit/partial specialization its own, so the declaring header line says which one a `Box<double>` record is (`extract/headers/castxml/specialization.py`). The clang backend does not set it; NOT_COLLECTED keeps the existing removal path. |
| `template_param_defaults_fact` | ❌ No | ⚠️ Partial | ❌ No | Schema v62. clang records the spelled default of each parameter of a class-template pattern, for type, non-type and template-template parameters (`extract/headers/clang/template_param_indexes.py`); a default whose spelling is not read (for example `sizeof(T)`) leaves the whole pattern NOT_COLLECTED. castxml emits no pattern record for an uninstantiated template, so it never sets this; it compares the same defaults from `AbiSnapshot.cxx_template_defaults`, read from the clang AST of the header by its clang join (`extract/headers/clang/template_default_entries.py`). *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `entity_id` | ✅ Yes | ✅ Yes | ✅ Yes | The parse-time `model.identity.EntityId` carrier. Both backends resolve one from the typed scope path they record during their own walk. Runtime-only -- never serialized, so a reloaded snapshot carries None; a hybrid merge does not backfill it, so a hybrid snapshot keeps castxml's. |
| `ownership_fact` | — n/a | — n/a | — n/a | Owner/contract/rule id, stamped after the parse by `extract.ownership_stamp` from the declaring file -- neither backend's parser sets it, and it is identical for both. Persisted in `AbiSnapshot.extraction_scope`. |

### `EnumType`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `members` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `underlying_type` | ✅ Yes | ⚠️ Partial | ✅ Yes | clang reads `fixedUnderlyingType` — the REAL, correct value for a fixed enum (`enum E : short`) — but hard-codes `"int"` for an unfixed enum (Codex review, PR #719, follow-up), since clang's AST JSON exposes no compiler-selected-underlying-type fact for the unfixed case at all; the true value can differ (e.g. `unsigned int`, chosen from the member value range). castxml reads the `<Enumeration type=...>` id, which resolves to the real compiler-picked underlying integer type either way — fixed or implementation-chosen (verified against real castxml 0.6.3 output) — so it stays `_FULL`. Not hybrid-backfilled (see `hybrid_backfilled` above), but since castxml itself is now a real producer, hybrid inherits a real answer instead of the previous silent `int` default. No diff detector reads this field — `enum_underlying_size_changed` is computed from DWARF — but `tu_merge.py`'s ODR conflict check does. |
| `source_location` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `source_header` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `source_header_fact` | — n/a | — n/a | — n/a | Fact[str \| None] sibling of source_header, mirroring RecordType.source_header_fact -- another layer (provenance.tag_provenance()) owns it, kept in sync explicitly since it sets source_header by attribute assignment, never re-running __post_init__. |
| `origin` | — n/a | — n/a | — n/a | Set after parsing by `provenance.apply_provenance()` from the public-header set (`-H`/`--header`, plus `.abicheck.yml`'s `scope.public_header_dirs`), not by either backend. |
| `is_scoped` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `is_scoped_fact` | ❌ No | ❌ No | ❌ No | Fact[bool \| None] sibling of is_scoped, guarded by the same clang_deprecation_facts_reliable flag its own conversion batch shares. NONE for the same bridge-derived reason as Function.deprecated_fact. |
| `deprecated` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v19). |
| `deprecated_fact` | ❌ No | ❌ No | ❌ No | Same shape as Function.deprecated_fact -- see that row's own note. |
| `qualified_name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `qualified_name_fact` | ✅ Yes | ✅ Yes | ✅ Yes | Fact[str \| None] sibling of qualified_name, mirroring RecordType.qualified_name_fact -- both backends construct it directly as Fact.present(qualified_name). |
| `entity_id` | ✅ Yes | ✅ Yes | ✅ Yes | The parse-time `model.identity.EntityId` carrier. Both backends resolve one from the typed scope path they record during their own walk. Runtime-only -- never serialized, so a reloaded snapshot carries None; a hybrid merge does not backfill it, so a hybrid snapshot keeps castxml's. |
| `ownership_fact` | — n/a | — n/a | — n/a | Owner/contract/rule id, stamped after the parse by `extract.ownership_stamp` from the declaring file -- neither backend's parser sets it, and it is identical for both. Persisted in `AbiSnapshot.extraction_scope`. |

### `Param`

| Fact | CastXML | direct-clang | hybrid | Notes |
|------|---------|--------------|--------|-------|
| `name` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `type` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `resolved_callable_type` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Direct callable pointer aliases are resolved from the Clang parameter's desugared type. |
| `resolved_member_pointer_reference` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Resolved type for supported lvalue and rvalue references to member pointers. |
| `resolved_member_pointer_type` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Resolved type for supported by-value member pointers and pointers to member pointers. |
| `member_pointer_owner` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Declaring class. |
| `callback_noexcept_observed` | ⚠️ Partial | ❌ No | ⚠️ Partial | The CastXML Clang join marks direct callback parameters whose literal exception specification it observes and, for direct member pointers, their ref-qualifier. The Clang frontend reads them in the type spelling. |
| `kind` | ✅ Yes | ✅ Yes | ✅ Yes | Schema v45: the value/pointer/reference/rvalue-ref classification. castxml resolves it structurally from its own type graph (`extract/headers/castxml/type_resolution.top_level_param_kind`); clang has only the rendered `qualType` spelling to work from (`extract/headers/clang/param_kind.py`, same spelling-heuristic status as its sibling `pointer_depth`). Before this batch, neither backend populated it at all -- see `the stale 'param_kind' fact family (model.snapshot_reliability)`. |
| `kind_fact` | ❌ No | ❌ No | ❌ No | Fact[ParamKind] sibling of kind, bridge-derived on both backends the same way is_restrict_fact is; guarded by the stale 'param_kind' fact family (model.snapshot_reliability). |
| `default` | ✅ Yes | ⚠️ Partial | ✅ Yes | Same representation split as `TypeField.default`: a real source expression from castxml, a placeholder/fingerprint from clang. Parameters are never merged field-by-field, so a hybrid snapshot carries castxml's `params` verbatim for any matched function. |
| `pointer_depth` | ✅ Yes | ✅ Yes | ✅ Yes | — |
| `resolved_pack_index_type` | ❌ No | ⚠️ Partial | ❌ No | Clang's parameter constructor resolves supported concrete alias declarations for C-linkage functions. CastXML attaches the resolved spelling after constructing the parameter. Hybrid keeps CastXML's parameters on matched declarations. |
| `is_restrict` | ✅ Yes | ✅ Yes | ✅ Yes | clang side wired in G31 Phase C (schema v22). castxml was the only producer before that, so a cross-backend comparison of unchanged headers reported `param_restrict_changed` for every `restrict` parameter. |
| `is_restrict_fact` | ❌ No | ❌ No | ❌ No | Fact[bool] sibling of is_restrict, bridge-derived on both backends the same way Variable.access_fact is; guarded by AbiSnapshot.clang_restrict_facts_reliable. |
| `is_va_list` | ❌ No | ⚠️ Partial | ❌ No | castxml does not pass this legacy bridge field; it constructs `is_va_list_fact` directly (row below): since extractor generation 91 the parameter's written type (`original_type`, else `type`) is followed through its typedef chain to `__builtin_va_list` (`extract/headers/castxml/type_resolution.param_is_va_list`), which is target-independent. clang side wired in G31 Phase C continued (schema v23), x86-64 System V spelling only; an unrecognized target's real `va_list` still reads `False`. `diff_symbols._diff_param_va_list` compares only a same-producer pair (`"clang"` or `"castxml"`), never `"hybrid"` or a mix. *(hybrid keeps castxml's answer: the merge does not backfill this fact, so only a clang-only declaration carries it.)* |
| `is_va_list_fact` | ✅ Yes | ⚠️ Partial | ✅ Yes | `Fact[bool]` sibling of `is_va_list`, constructed directly by both backends: castxml `Fact.present` since generation 91 (`unsupported` before, never compared), clang `Fact.partial` around the same x86-64-System-V-only determination. |
| `trivial_for_calls_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Both frontends require an identifiable by-value record and affirmative Clang special-member evidence. Missing evidence leaves the parameter unclassified. |
| `type_identities_fact` | ✅ Yes | ⚠️ Partial | ✅ Yes | Schema v54: the qualified names of the records/enums this type slot resolves to, walked through castxml's own id-referenced type graph (`extract/headers/castxml/type_resolution.type_identities`). clang is `PARTIAL` since extractor generation 52: `-ast-dump=json` gives a slot only as a `qualType` string, so `extract/headers/clang/type_identity.py` resolves it by scoped lookup over the parse's own records, enums, aliases and using-directives, and records `PRESENT` only for a slot naming exactly one record/enum unambiguously. A builtin, a template instance, an ambiguous lookup or anything else stays NOT_COLLECTED (never an empty `PRESENT`), and the public-surface walk falls back to the spelling-only answer for it (docs/contribute/known-gaps.md). |
| `type_abi_fact` | ⚠️ Partial | ⚠️ Partial | ⚠️ Partial | Schema v69 Fact[AbiFundamental] sibling: the fundamental ABI fact (encoding, size, alignment, lanes) of this slot. Both header backends record it for builtins only; a non-fundamental type stays NOT_COLLECTED. |

<!-- END GENERATED: backend-capability-matrix -->

## Graph edges: what each backend can see

The L2 header-only semantic graph (`buildsource/header_graph.py`, always built
since G31 Phase A) is **not** produced by whichever backend produced the
snapshot. `service._attach_header_graph` always folds
`type_graph.parse_clang_ast_types()` / `call_graph.parse_clang_ast_calls()`
over a `clang -ast-dump=json` tree:

| Snapshot backend | Where the graph's edges come from | Cost |
|------------------|-----------------------------------|------|
| `clang` | The same AST the snapshot was parsed from — returned by `dumper_cache`'s in-process memo (G31 Phase C), not re-read. | No second parse. |
| `castxml` | A genuine second `clang` invocation, since the castxml path never calls `_clang_header_dump`. | One extra AST pass per dump. |
| `hybrid` | The clang sub-dump runs inside `dumper_cache.ast_memoize_scope()`, and the memo slot outlives that scope (it is cleared only on failure), so the attach that follows consumes the same parsed AST whenever its own resolved headers/includes/toolchain hash to the same key. | Usually none; a second invocation only if that key differs. |
| *(clang absent)* | Nothing: the graph degrades to declaration-visibility nodes with **no type or call edges**, and the dump still succeeds. | — |

Which edge kinds are reachable from headers at all is a separate question from
which backend supplies them, and is bounded by what a declaration can show:

| Edge kind | Available from headers alone? |
|-----------|------------------------------|
| `SOURCE_DECLARES`, `DECL_HAS_TYPE`, `TYPE_INHERITS`, `TYPE_HAS_FIELD_TYPE` | Yes — a base class, a field type, and a parameter/return type are declaration-level facts. |
| `DECL_CALLS_DECL`, `DECL_REFERENCES_DECL` | Only for declarations whose **body** is written in a header (inline, template, `constexpr`). An out-of-line function contributes no call edges. |
| Build-level kinds (`TARGET_HAS_SOURCE`, `compile_unit`/`build_option` nodes, …) | No — there is no `BuildEvidence` in a header-only world. Use `--sources`/`--build-info` (L3–L5). |

## Why CastXML can't do all graph edges

Not a schema oversight — a difference in what the two tools are *for*.

CastXML emits a **declaration** dump: every class, function, typedef and enum
in the translation unit, with types resolved and layout computed, and nothing
at all about statements or expressions. Function bodies are not represented in
its XML in any form. So the declaration-level edge kinds in the table above are
all derivable from a CastXML dump in principle, but the two body-dependent ones
(`DECL_CALLS_DECL`, `DECL_REFERENCES_DECL`) have no possible source there: the
call being recorded is a statement inside an inline function, and that
statement does not exist in the output.

That is why abicheck does not attempt a CastXML graph extractor and instead
sources every edge from clang, which keeps full statement/expression nodes in
its AST. The consequence to plan around is the "*(clang absent)*" row above: a
CastXML-only host produces a snapshot with complete layout facts and a graph
with **no edges**, not a graph built a different way.

The same reasoning bounds the *fact* matrix. CastXML's schema exposes what its
own compiler computed about declarations, which is why it wins on layout
(`size_bits`, `offset_bits`, `base_offsets`) and loses on semantic traits clang
computes but never lays out (`is_standard_layout`, `is_trivially_copyable`) —
the latter were dead detectors on every backend until the clang parser was
wired to them in G31 Phase C.

## How to extend clang parsing

Five ways to get more out of clang, in the order it is usually worth trying
them. All but the first are additions to today's design, not replacements.

| Approach | What it buys | What it costs | Use it when |
|----------|--------------|---------------|-------------|
| **JSON AST dump** (`clang -ast-dump=json`, today's backend) | Everything the AST prints: declarations, qualifiers, attributes, initializer expressions, statement nodes for header-defined bodies. Pure-Python consumer, unit-testable with no clang installed. | Output is a *printed* form — some facts are absent (record layout) and others are spelled rather than structured. Large trees are expensive to serialize and re-parse. | The default. Nearly every fact in the matrix above was closed this way. |
| **`clang.cindex`** (libclang Python bindings) | A cursor API over the same AST, plus a few computed queries the printer never emits. | Adds a hard dependency on a matching libclang shared library — precisely the install problem the pure-JSON backend exists to avoid. | Rarely worth it here; prefer the companion tool below when a computed fact is needed. |
| **LibTooling companion** (`contrib/clang-layout-tool/`, G28 Phase 4) | Anything the real compiler computes: `ASTRecordLayout` sizes/offsets, `VTableContext` slot indices and secondary-vtable placement. | A C++ tool to build, version, and ship; opt-in via `ABICHECK_CLANG_LAYOUT_TOOL`. | A fact that is *computed*, not printed. This is the only route to the 🔧 rows in the matrix. |
| **Preprocessor callbacks** (`PPCallbacks`, via the tool above) | Macro definitions/uses and `#if` conditionals as first-class facts, rather than reconstructed from a `clang -M` depfile. | Same C++ tool cost; needs a decision about how macro facts enter the model. | The macro/config dependency work (G29 Phase 5) and Phase C's open "preprocessor/build-context reconciliation" item. |
| **`VTableContext`** (via the tool above) | The real vtable layout, including a secondary base's vptr offset under multiple inheritance — the one thing the matrix's `vptr_offset_bits` row says neither backend knows. | Same C++ tool cost, plus a model field that can express more than one vptr. | Closing the multiple-inheritance vptr gap listed below. |

The rule of thumb the matrix bears out: if clang *prints* the fact, close it in
`dumper_clang.py`; if clang only *computes* it, it belongs in the LibTooling
companion. Guessing which one applies is what produced the two reverted G31
Phase C attempts recorded in `AGENTS.md` — verify against real
`clang -ast-dump=json` output before wiring a fact up.

## Known gaps

Each of these is a documented consequence of the matrix, not a bug awaiting a
quick patch. They are listed here so a reader can tell "abicheck cannot see
this" apart from "abicheck saw no change".

- **Default template arguments read through the clang AST.** CastXML emits no
  record for an uninstantiated template, so a castxml run reads every
  template's defaults (class, function, alias and variable templates; type,
  non-type and template-template parameters) from the clang AST of the same
  header (`AbiSnapshot.cxx_template_defaults`), as the clang backend does, and
  both report a header-only change as `template_param_default_changed`
  (`API_BREAK`). Without clang, the castxml run reads `partial` with the gap
  `template-parameter defaults (castxml cannot record them)` whenever the
  header text spells a default; a default spelled through a macro is missed
  there. See
  [known-gaps](../contribute/known-gaps/without-clang-castxml-misses-a-macro-spelled-template-default.md).
- **Secondary vtable placement under multiple inheritance.** Both backends
  apply the same `0`-if-polymorphic heuristic for `vptr_offset_bits`, so a
  secondary base's own vtable pointer at a non-zero offset is invisible to
  either. DWARF reads the compiler's artificial vptr member and does know the
  primary offset for real; the multiple-inheritance case needs both a model
  field that can hold more than one vptr and the `VTableContext` route above.
- **`EnumType.underlying_type` on an unfixed enum, clang backend only.**
  CastXML (and therefore hybrid, which inherits castxml's real answer here)
  reads the compiler-picked underlying integer type correctly either way —
  fixed or implementation-chosen. clang reads the real value only for a
  *fixed* enum (`enum E : short`); for an unfixed enum it hard-codes `"int"`,
  since clang's AST JSON exposes no compiler-selected-underlying-type fact
  for that case at all (Codex review, PR #719 follow-up) — the true value can
  differ (e.g. `unsigned int`, chosen from the member value range). No diff
  detector reads the field (`enum_underlying_size_changed` is computed from
  DWARF), but `tu_merge.py`'s ODR-conflict check does, so a multi-TU
  `"clang"`-producer dump can still miss an underlying-type conflict on an
  unfixed enum.
- **Facts a hybrid merge does not inherit from clang.** A hybrid snapshot is
  castxml-based: only the fields `dumper_hybrid.py` explicitly backfills take
  clang's value. `is_template_pattern`, `has_anonymous_aggregate_fields` and
  `underlying_type` are not on that list, so for a declaration both backends
  saw, clang's answer is dropped. (For a declaration only clang saw, the whole
  entry is appended verbatim and the facts survive.)
- **Opaque types — closed.** clang's `parse_types` previously skipped every
  non-definition record entirely, so a forward-declared handle type
  (`struct Session;` with no definition in the public headers) was simply
  absent from a clang snapshot, where CastXML emitted it with
  `is_opaque=True`. Closed in PR #719: clang now emits an opaque stub for a
  forward-declaration-only identity too (see the `is_opaque` matrix row
  above for the exact collapsing rule when both a forward decl and a
  definition share one identity in the same TU).
- **All three model fields this section used to flag as "nothing populates"
  now have a producer.** `Param.is_va_list` (schema v23) and
  `Variable.value`/`Variable.access` (schema v24), each closed in a G31
  Phase C continued pass — see the matrix rows above for the exact scope
  and gates each carries. `param_became_va_list`/`param_lost_va_list` are
  reachable on real input for a `"clang"`-producer pair specifically (NOT
  `"hybrid"` — see `diff_symbols._diff_param_va_list`'s own docstring),
  though still unreachable for castxml (no producer there) or on an
  unrecognized target's real `va_list`. `var_access_changed`/
  `var_access_widened` are reachable for a `"castxml"`-producer pair
  specifically (also not `"hybrid"`, for the identical coverage-shift
  reason). `var_value_changed` needed no equivalent gate — it was already
  protected by `diff_types_abicc_parity._diff_var_values`'s existing
  per-pair None-skip.

## See also

- [Snapshot Format](snapshot-format.md) — the schema version history, including
  which version each backend-parity fix landed in and the reliability flag it
  brought with it.
- [Evidence and detectability](../learn/evidence-and-detectability.md) — what
  each evidence layer (L0–L5) buys, of which this page details one layer's two
  producers.
- [Platform support](platforms.md) — the sibling host-OS × binary-format
  matrix, generated the same way.
