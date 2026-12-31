# ABI Report: libfoo.so

| | |
|---|---|
| **Old version** | `1.0` |
| **New version** | `2.0` |
| **Verdict** | ⚠️ `COMPATIBLE_WITH_RISK` |
| Breaking changes | 0 |
| Source-level breaks | 0 |
| Deployment risk changes | 1 |
| Compatible changes | 0 |

**Next steps**

- Review the risk findings and test affected clients in the oldest supported runtime environment. `abicheck compare --help-topic dependencies`

## Analysis Confidence

| Field | Value |
|---|---|
| Confidence | MEDIUM |
| Evidence tier | `header_aware` |
| Evidence tiers | `elf`, `header` |
| Coverage gap | Detector 'fingerprint_renames' disabled: neither side was dumped in elf_only_mode (both carry headers or debug info); fingerprint rename matching runs only on stripped, symbol-only dumps |
| Coverage gap | Detector 'kabi' disabled: missing Module.symvers (kABI) metadata |
| Coverage gap | Detector 'pe' disabled: missing PE metadata |
| Coverage gap | Detector 'macho' disabled: missing Mach-O metadata |
| Coverage gap | Detector 'dwarf' disabled: no DWARF debug info on either side |
| Coverage gap | Detector 'python_ext' disabled: missing CPython extension metadata |
| Coverage gap | Detector 'python_api' disabled: missing Python API surface (no .pyi stub recovered) |
| Coverage gap | Detector 'sycl' disabled: missing SYCL runtime (PI plugin) metadata; SYCL header APIs are covered by header parsing, not this detector |
| Coverage gap | Detector 'vtable_layout' disabled: missing DWARF/header type metadata on one side (inheritance) |
| Coverage gap | Detector 'advanced_dwarf' disabled: missing DWARF advanced metadata |
| Coverage gap | Detector 'public_header_files' disabled: requires the public header files of both sides |
| Coverage gap | Detector 'runtime_needed_unresolved' disabled: requires SysV AMD64 ELF evidence |
| Coverage gap | Detector 'imported_symbols_unprovided' disabled: no --follow-deps dependency evidence on the old side |
| Coverage gap | Header analysis without record layout on every compared side: no DWARF layout and no header frontend that computes it (the clang frontend parses declarations but not struct layout, unless the layout companion ran), so struct size, alignment and field offset changes cannot be established; confidence capped at MEDIUM |

## Relationship Coverage

> A relationship missing from the evidence (an export, a debug type, a header declaration, a source-graph edge) is proven absent only where its producer covered the scope; otherwise it is unknown.

| Side | Relationship | Subjects | Present | Proven absent | Unknown | Producers |
|---|---|---|---|---|---|---|
| old | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| old | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| old | `exports` (resolved_join) | declarations | 1 | 0 | 0 | export_table[elf]: ran<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| old | `exports` (resolved_join) | exports | 1 | 0 | 1 | export_table[elf]: ran<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| old | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| old | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `debug_type_of` (resolved_join) | debug_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| new | `debug_type_of` (resolved_join) | header_types | 0 | 0 | 0 | debug_section[debug]: not_run (no_debug_info)<br>header_ast[dependency_headers,headers]: partial (dependency_headers_excluded) |
| new | `in_contract` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |
| new | `owned_by` (derived) | — | — | — | — | ownership_stamp[classified_declarations]: not_run (no_extraction_scope) |

## Blind spots

Compatibility causes witnessed by real compiler runs that this comparison's evidence cannot observe. They are not findings, and they do not change the verdict: a clean result says nothing about them.

| Cause | Would show as | Add to observe |
|---|---|---|
| `abi.funsigned-char.char-sign` | `CHAR_SIGNEDNESS_CHANGED` | build data |
| `cxx.glibcxx-debug.container-layout` | `TYPE_SIZE_CHANGED` | debug info |
| `layout.fpack-struct.record-size` | `TYPE_SIZE_CHANGED` | build data |
| `layout.fshort-enums.enum-width` | `ENUM_UNDERLYING_SIZE_CHANGED`, `TYPE_SIZE_CHANGED` | debug info |
| `layout.fshort-wchar.wchar-size` | `TYPE_SIZE_CHANGED` | debug info |
| `layout.mlong-double-64.long-double-size` (x86_64 only) | `LONG_DOUBLE_ABI_CHANGED`, `TYPE_SIZE_CHANGED` | debug info |
| `layout.mms-bitfields.record-size` (x86_64 only) | `TYPE_SIZE_CHANGED` | build data |

> **Policy**: `strict_abi`

## ⚠️ Deployment Risk Changes

> These changes are **binary-compatible** but may cause the library to fail
> loading on older systems (e.g. a new GLIBC version requirement). Verify
> your target environment before deploying.

- **symbol_leaked_from_dependency_changed**: Symbol '\_ZNSt6thread8_M_startEv' was removed but appears to originate from 'libstdc++.so.6' (a dependency of this library). This is a real ABI change — the library is leaking dependency symbols into its public ABI surface. Consider applying -fvisibility=hidden.


## Disposition audit

| Disposition | Count |
|---|---|
| Detected (raw) | 1 |
| Effective (gating) | 0 |
| … non gating | 1 |
| … suppressed | 0 |
| … out of contract | 0 |
| … unresolved relevance | 0 |
| … deduplicated | 0 |

**Not evaluated:** 13 detector(s) — `fingerprint_renames`, `kabi`, `pe`, `macho`, `dwarf`, `python_ext`, … and 7 more


## Related review groups

1 review group(s) across 1 family; 0 gating finding(s). Per-group members and exact symbols are in the JSON `review_groups`.

### 1. `_ZNSt6thread8_M_startEv`

- **Observed:** Symbol '_ZNSt6thread8_M_startEv' was removed but appears to originate from 'libstdc++.so.6' (a dependency of this library). This is a real ABI change — the library is leaking dependency symbols into its public ABI surface. Consider applying -fvisibility=hidden.
- **Implication:** Symbol originates from a dependency library (e.g. libstdc++, libgcc) that leaked into this library's public ABI surface. The symbol changed between versions — existing consumers are unlikely to be affected directly, but the leak itself is a library quality issue. Apply -fvisibility=hidden to prevent accidental ABI surface enlargement from dependencies.
- **Action:** Hide the symbols that are not public API (-fvisibility=hidden or a version script). Consumers should check how they use it.
- **Gate contribution:** 0 finding(s)
- **Members:** `4a1f6acac2ede3c4`
- **Exact symbols:** `_ZNSt6thread8_M_startEv`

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
