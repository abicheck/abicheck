---
doc_type: how-to
audience:
  - ci-owner
level: intermediate
summarizes:
  - verdicts
lifecycle: active
generated: false
---

# Severity Configuration

abicheck classifies every detected change into one of four configurable
**issue categories**, each with a severity level that controls exit codes and
report presentation. A fifth, fixed category, `informational`, holds findings
that record that nothing changed. It never affects the exit code. Severity is layered on top of the overall
[verdict](../learn/verdicts.md) — it doesn't replace it.

> Severity is the last step of the CI gating pipeline (classify → suppress →
> severity → exit code), and any active severity setting — a `--severity-*`
> flag or a severity value in `.abicheck.yml` — switches `compare` to the
> severity-based exit-code scheme. See [CI Gating](ci-gating.md) for how it
> combines with policies, suppressions, and baselines.

---

## Issue categories

Every `ChangeKind` is assigned to exactly one of these categories:

| Category | What it covers | Default severity |
|----------|---------------|------------------|
| **abi_breaking** | Clear ABI/API incompatibilities (e.g. `func_removed`, `type_size_changed`) | `error` |
| **potential_breaking** | Source-level breaks and deployment risk (e.g. `enum_member_renamed`, `symbol_version_required_added`) | `warning` |
| **quality_issues** | Problematic behaviors that don't break compatibility (e.g. `visibility_leak`, `soname_missing`, `func_noexcept_added`) | `warning` |
| **addition** | New public API surface (e.g. `func_added`, `type_added`, `enum_member_added`) | `info` |
| **informational** | Findings that record that nothing a consumer can act on changed: a reconciliation proving a declaration identical (`declaration_identity_unchanged`, `declaration_coordinates_shifted`), or an aggregate roll-up of findings reported on their own (`public_surface_grew`, `public_surface_shrank`) | `info`, **fixed** |

`informational` is not configurable. No preset, `severity:` key or override
can make it an error, so `--set severity.preset=strict` never fails a run on it.
The `severity: {informational: …}` key is rejected as unknown (exit 64). The
findings still appear in every report: the `changes` list,
`summary.informational`, and `severity.categories.informational`.

The category assignment is based on canonical kind sets defined in
`checker_policy.py` and respects the active `--policy` (e.g. `sdk_vendor`
downgrades `enum_member_renamed` from `potential_breaking` to `quality_issues`).

## Severity levels

Each configurable category can be set to one of three levels:

| Level | Report presentation | Exit code impact |
|-------|-------------------|------------------|
| `error` | Flagged prominently with badge | Contributes to non-zero exit code |
| `warning` | Shown as a warning with badge | Does **not** affect exit code |
| `info` | Informational, neutral | Does **not** affect exit code |

## CLI options

### Presets

```bash
# Use the default preset (explicit)
abicheck compare old.json new.json --set severity.preset=default

# Strict: everything is an error (exits non-zero on any finding)
abicheck compare old.json new.json --set severity.preset=strict

# Info-only: purely informational (always exits 0)
abicheck compare old.json new.json --set severity.preset=info-only
```

### Per-category overrides

`severity.preset` is the whole per-run CLI surface. Individual categories
are set in `.abicheck.yml`'s `severity:` block — one spelling, not a flag and
a config key saying the same thing — and a per-category value overrides
whatever the preset assigns that category:

```yaml
# .abicheck.yml — default preset but fail on API additions too
severity:
  preset: default
  addition: error
```

```yaml
# Strict preset but ignore quality issues
severity:
  preset: strict
  quality_issues: info
```

```yaml
# Only fail on binary ABI breaks, everything else informational
severity:
  preset: info-only
  abi_breaking: error
```

`compare` discovers `.abicheck.yml` from the working directory, or takes one
explicitly:

```bash
abicheck compare old.json new.json --config .abicheck.yml
```

Available keys, each `error`/`warning`/`info`:
- `severity.abi_breaking`
- `severity.potential_breaking`
- `severity.quality_issues`
- `severity.addition`

### Presets reference

See [Severity presets](../reference/exit-codes.md#severity-presets) for the
exact `abi_breaking`/`potential_breaking`/`quality_issues`/`addition` level
each preset assigns — that table is the authority `compare`'s exit-code
computation follows; this page only documents how to select and override it.

## Exit codes

When any severity setting is active — `severity.preset`, or a severity
value in `.abicheck.yml` — the exit code is computed from the severity
configuration instead of the legacy verdict system. See
[Severity-aware exit codes](../reference/exit-codes.md#severity-aware-exit-codes-with-any-severity-setting)
for the exact code-to-condition table; the highest applicable code wins.
Without any active severity setting (no `--severity-*` flag and no config
severity value), the legacy verdict-based exit codes apply (see
[exit codes reference](../reference/exit-codes.md)).

## Report output

### Markdown

When severity is configured, the markdown report includes:

1. **Severity Configuration table** — shows the configured level, finding count,
   and exit impact for each category.
2. **Section badges** — each change section header includes the severity level
   badge (e.g. `## ❌ Breaking Changes ❌ \`ERROR\``).

### JSON

The JSON output includes a `severity` object when severity is configured:

```json
{
  "severity": {
    "config": {
      "abi_breaking": "error",
      "potential_breaking": "warning",
      "quality_issues": "warning",
      "addition": "info"
    },
    "categories": {
      "abi_breaking": {"severity": "error", "count": 2},
      "potential_breaking": {"severity": "warning", "count": 1},
      "quality_issues": {"severity": "warning", "count": 0},
      "addition": {"severity": "info", "count": 3},
      "informational": {"severity": "info", "count": 1}
    },
    "exit_code": 4
  }
}
```

## Policy interaction

The severity system respects the active policy (`--policy`). For example,
under `sdk_vendor`, kinds that are downgraded from `API_BREAK` to `COMPATIBLE`
are reclassified from `potential_breaking` to `quality_issues` or `addition`
accordingly.

This means `--policy sdk_vendor --set severity.preset=default` will **not** exit
non-zero for changes that the `sdk_vendor` policy downgrades — for example,
kinds moved from `potential_breaking` to `quality_issues` or `addition` are
demoted to `warning` or `info` under the `default` preset. However, the
`strict` preset maps **all** categories (including `quality_issues` and
`addition`) to `error`, so `--policy sdk_vendor --set severity.preset=strict` will
still exit non-zero for any detected changes, even those the policy downgrades.
The one exception is the fixed `informational` category, which never gates.

## GitHub Action

The GitHub Action supports severity configuration via inputs:

```yaml
- uses: abicheck/abicheck@v0.10.0
  with:
    old-library: libfoo-v1.json
    new-library: libfoo-v2.json
    severity-preset: strict         # fail on new API additions too
```

Per-category overrides are not Action inputs and are not `extra-args`
either — they live in the repository's own `.abicheck.yml`, which the Action
picks up from the checkout:

```yaml
# .abicheck.yml, committed alongside the workflow
severity:
  quality_issues: error
  potential_breaking: info
```

```yaml
- uses: abicheck/abicheck@v0.10.0
  with:
    old-library: libfoo-v1.json
    new-library: libfoo-v2.json
```
