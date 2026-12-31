# ABI Report: libfoo.so

| | |
|---|---|
| **Old version** | `1.0` |
| **New version** | `2.0` |
| **Verdict** | ⚠️ `COMPATIBLE_WITH_RISK` |
| Breaking changes | 0 |
| Source-level breaks | 0 |
| Deployment risk changes | 2 |
| Compatible changes | 0 |

**Next steps**

- Check the public header paths and include directories for each version, then verify which exports belong to the public API. `abicheck compare --help-topic headers`
- Review the risk findings and test affected clients in the oldest supported runtime environment. `abicheck compare --help-topic dependencies`

> ⚠️ **Analysis incomplete:** public-header scoping could not resolve the public surface and fell back to the full export table; manual review required

## Analysis Confidence

| Field | Value |
|---|---|
| Confidence | MEDIUM |
| Evidence tier | `dwarf_aware` |
| Evidence tiers | `elf`, `dwarf` |
| Coverage gap | Detector 'fingerprint_renames' disabled: neither side was dumped in elf_only_mode (both carry headers or debug info); fingerprint rename matching runs only on stripped, symbol-only dumps |
| Coverage gap | Detector 'kabi' disabled: missing Module.symvers (kABI) metadata |
| Coverage gap | Detector 'pe' disabled: missing PE metadata |
| Coverage gap | Detector 'macho' disabled: missing Mach-O metadata |
| Coverage gap | Detector 'python_ext' disabled: missing CPython extension metadata |
| Coverage gap | Detector 'python_api' disabled: missing Python API surface (no .pyi stub recovered) |
| Coverage gap | Detector 'sycl' disabled: missing SYCL runtime (PI plugin) metadata; SYCL header APIs are covered by header parsing, not this detector |
| Coverage gap | Detector 'unnamed_types' disabled: baseline binary export table not completely read |
| Coverage gap | Detector 'vtable_layout' disabled: missing DWARF/header type metadata on one side (inheritance) |
| Coverage gap | Detector 'advanced_dwarf' disabled: missing DWARF advanced metadata |
| Coverage gap | Detector 'public_header_files' disabled: requires the public header files of both sides |
| Coverage gap | Detector 'runtime_needed_unresolved' disabled: requires SysV AMD64 ELF evidence |
| Coverage gap | Detector 'imported_symbols_unprovided' disabled: no --follow-deps dependency evidence on the old side |
| Coverage gap | No header/AST data; type-level changes may be missed |

## Relationship Coverage

> A relationship missing from the evidence (an export, a debug type, a header declaration, a source-graph edge) is proven absent only where its producer covered the scope; otherwise it is unknown.

| Side | Relationship | Subjects | Present | Proven absent | Unknown | Producers |
|---|---|---|---|---|---|---|
| old | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: ran<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 0 | debug_section[debug]: ran<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `declares` (observed) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `exports` (resolved_join) | declarations | 0 | 0 | 0 | export_table[elf]: failed (export_table_not_read)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `exports` (resolved_join) | exports | 0 | 0 | 0 | export_table[elf]: failed (export_table_not_read)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| old | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| old | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| old | `references` (resolved_join) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: ran<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 0 | debug_section[debug]: ran<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `declares` (observed) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `exports` (resolved_join) | declarations | 0 | 0 | 0 | export_table[elf]: failed (export_table_not_read)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `exports` (resolved_join) | exports | 0 | 0 | 0 | export_table[elf]: failed (export_table_not_read)<br>header_ast[dependency_headers,headers]: not_run (no_header_ast) |
| new | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `references` (resolved_join) | — | — | — | — | header_ast[dependency_headers,headers]: not_run (no_header_ast) |

> **Policy**: `strict_abi`

## ⚠️ Deployment Risk Changes

> These changes are **binary-compatible** but may cause the library to fail
> loading on older systems (e.g. a new GLIBC version requirement). Verify
> your target environment before deploying.

- **symbol_version_required_added**: New symbol version requirement: GLIBC_2.34 (from libc.so.6)
- **runtime_floor_raised**: Runtime floor raised for libc.so.6: GLIBC_2.5 → GLIBC_2.34 (required by: (no import evidence captured)) — `libc.so.6:GLIBC`

## 🛠️ Environment & Toolchain Drift

> The findings below are artifacts of the **build environment** — a
> different compiler, binutils/linker default, or glibc/sysroot —
> rather than a change to the library's declared interface. They also
> appear in their severity sections above; this view groups them by
> root cause. If the source did not change, review the build
> environment first.

- **symbol_version_required_added**: New symbol version requirement: GLIBC_2.34 (from libc.so.6)
- **runtime_floor_raised**: Runtime floor raised for libc.so.6: GLIBC_2.5 → GLIBC_2.34 (required by: (no import evidence captured))


## Disposition audit

| Disposition | Count |
|---|---|
| Detected (raw) | 2 |
| Effective (gating) | 0 |
| … non gating | 2 |
| … suppressed | 0 |
| … out of contract | 0 |
| … unresolved relevance | 0 |
| … deduplicated | 0 |

**Not evaluated:** 13 detector(s) — `fingerprint_renames`, `kabi`, `pe`, `macho`, `python_ext`, `python_api`, … and 7 more


## Related review groups

2 review group(s) across 2 families; 0 gating finding(s). Per-group members and exact symbols are in the JSON `review_groups`.

### 1. `GLIBC_2.34`

- **Observed:** New symbol version requirement: GLIBC_2.34 (from libc.so.6)
- **Implication:** Requires a newer symbol version than old system provides; may fail to load on older systems.
- **Action:** Make sure every supported target ships the new dependency, or drop it. Consumers should check their target systems.
- **Gate contribution:** 0 finding(s)
- **Members:** `35180fb322cb60f6`
- **Exact symbols:** `GLIBC_2.34`

### 2. `libc.so.6:GLIBC`

- **Observed:** Runtime floor raised for libc.so.6: GLIBC_2.5 → GLIBC_2.34 (required by: (no import evidence captured))
- **Implication:** The maximum symbol version this binary requires from a provider library rose (e.g. GLIBC_2.28 → GLIBC_2.34). The binary is interface-identical for existing consumers but no longer loads on runtimes older than the new floor — a deployment-envelope change, typically caused by rebuilding/relinking on a newer distro or sysroot rather than by a source change. Check the listed symbols: a floor pulled up only by symbols like __libc_start_main is a pure relink artifact; a new API symbol means the code now genuinely depends on the newer runtime.
- **Action:** Build against the oldest runtime or OS you support, or announce the raised minimum. Consumers should check their target systems.
- **Gate contribution:** 0 finding(s)
- **Members:** `a564f2a932181d50`
- **Exact symbols:** `libc.so.6:GLIBC`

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
