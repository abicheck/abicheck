# ABI Report: libfoo.so

| | |
|---|---|
| **Old version** | `1.0` |
| **New version** | `2.0` |
| **Verdict** | ❌ `BREAKING` |
| Breaking changes | 1 |
| Source-level breaks | 0 |
| Deployment risk changes | 0 |
| Compatible changes | 0 |

**Next steps**

- Check the public header paths and include directories for each version, then verify which exports belong to the public API. `abicheck compare --help-topic headers`
- Test existing clients against the candidate binary. For comparisons with binary evidence, check affected imports with --used-by. `abicheck compare --help-topic used-by`

> ⚠️ **Analysis incomplete:** public-header scoping could not resolve the public surface and fell back to the full export table; manual review required

## Analysis Confidence

| Field | Value |
|---|---|
| Confidence | MEDIUM |
| Evidence tier | `header_aware` |
| Evidence tiers | `header` |
| Coverage gap | Detector 'elf_layout' disabled: missing ELF or Mach-O symbol metadata on one side |
| Coverage gap | Detector 'fingerprint_renames' disabled: missing ELF metadata on both sides |
| Coverage gap | Detector 'kabi' disabled: missing Module.symvers (kABI) metadata |
| Coverage gap | Detector 'long_double' disabled: missing ELF metadata on one side |
| Coverage gap | Detector 'elf' disabled: missing ELF metadata |
| Coverage gap | Detector 'pe' disabled: missing PE metadata |
| Coverage gap | Detector 'macho' disabled: missing Mach-O metadata |
| Coverage gap | Detector 'tls_checks' disabled: missing ELF metadata |
| Coverage gap | Detector 'protected_visibility' disabled: missing ELF metadata |
| Coverage gap | Detector 'symbol_version_alias' disabled: missing ELF metadata |
| Coverage gap | Detector 'vtable_identity' disabled: missing ELF metadata |
| Coverage gap | Detector 'abi_surface' disabled: missing ELF metadata |
| Coverage gap | Detector 'dwarf' disabled: no DWARF debug info on either side |
| Coverage gap | Detector 'elf_deleted_fallback' disabled: missing ELF metadata |
| Coverage gap | Detector 'python_ext' disabled: missing CPython extension metadata |
| Coverage gap | Detector 'python_api' disabled: missing Python API surface (no .pyi stub recovered) |
| Coverage gap | Detector 'sycl' disabled: missing SYCL runtime (PI plugin) metadata; SYCL header APIs are covered by header parsing, not this detector |
| Coverage gap | Detector 'unnamed_types' disabled: missing binary export table on one side |
| Coverage gap | Detector 'vtable_layout' disabled: missing DWARF/header type metadata on one side (inheritance) |
| Coverage gap | Detector 'advanced_dwarf' disabled: missing DWARF advanced metadata |
| Coverage gap | Detector 'public_header_files' disabled: requires the public header files of both sides |
| Coverage gap | Detector 'runtime_needed_unresolved' disabled: requires SysV AMD64 ELF evidence |
| Coverage gap | Detector 'imported_symbols_unprovided' disabled: missing ELF metadata |
| Coverage gap | No binary metadata available; verdict is based on header analysis only |

## Relationship Coverage

> A relationship missing from the evidence (an export, a debug type, a header declaration, a source-graph edge) is proven absent only where its producer covered the scope; otherwise it is unknown.

| Side | Relationship | Subjects | Present | Proven absent | Unknown | Producers |
|---|---|---|---|---|---|---|
| old | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 1 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `declares` (observed) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `exports` (resolved_join) | declarations | 0 | 0 | 0 | export_table[export_table]: not_run (no_export_table)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `exports` (resolved_join) | exports | 0 | 0 | 0 | export_table[export_table]: not_run (no_export_table)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| old | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| old | `references` (resolved_join) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 1 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `declares` (observed) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `exports` (resolved_join) | declarations | 0 | 0 | 0 | export_table[export_table]: not_run (no_export_table)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `exports` (resolved_join) | exports | 0 | 0 | 0 | export_table[export_table]: not_run (no_export_table)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `references` (resolved_join) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |

> **Policy**: `strict_abi`

## ❌ Breaking Changes

- **enum_member_value_changed**: Enum member value changed: Color::GREEN (`1` → `5`)
  > old: Color in unknown header (owner: unresolved).
  > new: Color in unknown header (owner: unresolved).
  > The available declarations do not establish a product ABI dependency on this value.
  > Old binaries use stale numeric values; logic comparisons and switch statements silently break. (Evidence note: this run's available evidence does not fully confirm this specific finding -- treat the consequence above as plausible, not confirmed.)


## Disposition audit

| Disposition | Count |
|---|---|
| Detected (raw) | 1 |
| Effective (gating) | 1 |
| … non gating | 0 |
| … suppressed | 0 |
| … out of contract | 0 |
| … unresolved relevance | 0 |
| … deduplicated | 0 |

**Not evaluated:** 23 detector(s) — `elf_layout`, `fingerprint_renames`, `kabi`, `long_double`, `elf`, `pe`, … and 17 more


## Related review groups

1 review group(s) across 1 family; 1 gating finding(s). Per-group members and exact symbols are in the JSON `review_groups`.

### 1. `Color::GREEN`

- **Observed:** Enum member value changed: Color::GREEN
- **Implication:** Old binaries use stale numeric values; logic comparisons and switch statements silently break. (Evidence note: this run's available evidence does not fully confirm this specific finding -- treat the consequence above as plausible, not confirmed.)
- **Action:** Give released enumerators fixed values and append new ones at the end; restore the old numbering. Consumers must rebuild against the new version.
- **Gate contribution:** 1 finding(s)
- **Members:** `ce32f08fb82f7c7f`
- **Exact symbols:** `Color::GREEN`

---
## Legend

| Verdict | Meaning |
|---------|---------|
| ✅ NO_CHANGE | Identical ABI |
| ✅ COMPATIBLE | No incompatible ABI/API changes — may include additions and quality findings (backward compatible) |
| ⚠️ COMPATIBLE_WITH_RISK | Binary-compatible; verify target environment |
| ⚠️ API_BREAK | Source-level API change — recompilation required |
| ❌ BREAKING | Binary ABI break — recompilation required |

_Generated by [abicheck](https://github.com/abicheck/abicheck)_
