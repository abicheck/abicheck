## ABI review — `libfoo.so` 1.0 → 2.0

**Verdict:** ✅ `COMPATIBLE` — backward-compatible — safe to merge
**Policy:** `strict_abi` · **Gate:** PASS (exit 0)

**Next steps**

- Confirm that the additions are intentional and document the new public API before release. `abicheck compare --help-topic policy`

> ⚠️ No binary metadata available; verdict is based on header analysis only

**Evidence:** recorded snapshot facts; no debug-derived layout verification, no source replay.

**Review:** 0 gating finding(s) in 0 gating group(s); 1 retained group(s) total

1. **helper** — New public function: helper
   New function available; existing binaries are unaffected.
   Action: Confirm that the new API is intentional and documented; once released it has to be kept.
   Findings: func_added

| Category | Count |
|---|---|
| ❌ Breaking (ABI) | 0 |
| ⚠️ API breaks (source) | 0 |
| ⚠️ Risk findings | 0 |
| ✅ Public additions | 1 |
| 🔒 Filtered (internal/private) | 0 |

**Count populations:** 1 detected; 1 retained (0 gating, 1 non-gating); 1 review group(s).

**Public surface:** 1 additions, 0 removals, 0 modifications. Runtime/dependency: 0 finding(s).

**Header/binary consistency:** 0 introduced, 0 resolved, 0 persistent, 0 not evaluated.

**Disposition audit:**

| Disposition | Count |
|---|---|
| Detected (raw) | 1 |
| Effective (gating) | 0 |
| … non gating | 1 |
| … suppressed | 0 |
| … out of contract | 0 |
| … unresolved relevance | 0 |
| … deduplicated | 0 |

**Not evaluated:** 23 detector(s) — `elf_layout`, `fingerprint_renames`, `kabi`, `long_double`, `elf`, `pe`, … and 17 more

**Details:** export the same completed comparison with `-o markdown=abi-report.md -o json=abi-report.json`.
