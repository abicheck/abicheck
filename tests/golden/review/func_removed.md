## ABI review — `libfoo.so` 1.0 → 2.0

**Verdict:** ❌ `BREAKING` — binary (ABI) break — blocks merge under a strict gate
**Policy:** `strict_abi` · **Gate:** FAIL (exit 4)

**Next steps**

- Test existing clients against the candidate binary. For comparisons with binary evidence, check affected imports with --used-by. `abicheck compare --help-topic used-by`

> ⚠️ No binary metadata available; verdict is based on header analysis only

**Evidence:** recorded snapshot facts; no debug-derived layout verification, no source replay.

**Review:** 1 gating finding(s) in 1 gating group(s); 1 retained group(s) total

1. **helper** — Public function removed: helper
   Already-built consumers that use this function fail to load, or crash at the first call when binding is lazy, because the symbol is gone. Rebuilding does not help while the source still calls it. (Evidence note: this run's available evidence does not fully confirm this specific finding -- treat the consequence above as plausible, not confirmed.)
   Action: Restore the export, for example as a deprecated wrapper or alias, or ship the removal under a new major version and SONAME. Consumers that use it must change their source; rebuilding alone is not enough.
   Findings: func_removed

| Category | Count |
|---|---|
| ❌ Breaking (ABI) | 1 |
| ⚠️ API breaks (source) | 0 |
| ⚠️ Risk findings | 0 |
| ✅ Public additions | 0 |
| 🔒 Filtered (internal/private) | 0 |

**Count populations:** 1 detected; 1 retained (1 gating, 0 non-gating); 1 review group(s).

**Public surface:** 0 additions, 1 removals, 0 modifications. Runtime/dependency: 0 finding(s).

**Header/binary consistency:** 0 introduced, 0 resolved, 0 persistent, 0 not evaluated.

**Disposition audit:**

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

**Details:** export the same completed comparison with `-o markdown=abi-report.md -o json=abi-report.json`.
