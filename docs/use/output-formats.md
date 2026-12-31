---
doc_type: reference
audience:
  - library-maintainer
  - ci-owner
level: intermediate
canonical_for:
  - output-formats
lifecycle: active
generated: false
---

# Output Formats

abicheck supports multiple output formats for different use cases:

| Format | Flag | Best for |
|--------|------|----------|
| Terminal | `-o terminal=-` (default for a scalar comparison) | Bounded plain-text local/CI output |
| Review | `-o review=-` | Bounded Markdown PR and step-summary review |
| Markdown | `-o markdown=-` | Complete navigable human report |
| Compact JSON | `-o summary-json=-` | Single two-sided comparison for agents and CI |
| JSON | `-o json=-` | CI pipelines, machine processing |
| SARIF | `-o sarif=-` | GitHub Code Scanning, SAST platforms |
| HTML | `-o html=-` | Standalone reports |
| JUnit XML | `-o junit=-` | GitLab CI, Jenkins, Azure DevOps test dashboards |

All formats support the report filtering options described below.

In addition to report formats, the composite GitHub Action can emit
**GitHub Actions workflow command annotations** (`annotate: true`) that
appear as inline comments on PR diffs, rendered from the persisted
`annotations` report field. See [GitHub PR Annotations](annotations.md) for
details.

## Compact comparison JSON

Export both views of one completed comparison in a single call. Replace
`summary-json=-` with `summary-json=summary.json` to save the summary.

```bash
abicheck compare "old build/libfoo.so" "new build/libfoo.so" \
  --header "old=include v1/foo.h" --header "new=include v2/foo.h" \
  --severity-preset default -o summary-json=- -o json=report.json
jq '.changes[] | select(.kind == "func_removed") | .symbol' report.json
```

In the [summary schema](../reference/schemas/v1/compare_summary.schema.json),
`compatibility_verdict` mirrors the full report's `.verdict`.
`severity_blocking` mirrors `.severity.blocking` and is null without a severity
policy. `gate.exit_code` includes coverage and assurance contributions.
`gate.passed` is true exactly when that code is zero. For instance,
`info-only` can pass a `BREAKING` comparison. A completed comparison can
also emit valid JSON and [exit nonzero](../reference/exit-codes.md).

`change_counts` counts the displayed `.changes` rows by exact kind.
The separate `disposition_counts` include whole-run detected, gating,
non-gating, suppressed, out-of-contract and acknowledged totals, even when
a display filter hides rows. `func_removed.count` counts distinct symbols of that kind. The sorted
`symbols` list holds the first 20 and `truncated` signals more. Use the
full report for every field, including evidence, suppressed findings and
the reasons for the gate decision.

This export accepts a pair of libraries or saved snapshots. Use full JSON
for audits and releases. A dry run produces no summary. Input errors can
leave stdout empty. If analysis aborts with a JSON refusal, the usual full
refusal document replaces the summary. Check `schema_version` before
reading summary fields.

## Next steps for a comparison

A completed two-sided `compare` can suggest up to three actions in priority
order. Terminal, review, full Markdown and HTML reports display the guidance
when available. Full JSON and compact JSON share the same `next_steps`
array. For example, an ABI break can produce this entry even when
`--severity-preset info-only` lets CI pass.

```json
{
  "id": "verify_binary_consumers",
  "message": "Test existing clients against the candidate binary. For comparisons with binary evidence, check affected imports with --used-by.",
  "command": "abicheck compare --help-topic used-by"
}
```

To list suggested actions from a saved report, run
`jq -r '.next_steps[]? | [.id, .message] | @tsv' report.json`.
Use `id` for routing and `message` for display. The suggested command opens
the relevant help entry. The checker never executes it.

Guidance uses the whole comparison, including evidence gaps that can
block a `NO_CHANGE` result. Filtering the displayed findings does not
remove the underlying need for review. An empty or absent array makes
no compatibility claim. Continue to use the verdict and exit decision
for CI. Individual findings retain their own consumer and maintainer advice.

## Redundancy filtering

When a root type change (e.g. struct size change) causes many derived changes
(e.g. 30 `FUNC_PARAMS_CHANGED` entries for functions using that struct),
abicheck automatically collapses the derived changes. The root type change is
annotated with:

- `caused_count` — number of derived changes collapsed
- `affected_symbols` — list of affected interface names

This keeps reports focused on root causes. Use `scope.show_redundant: true` to disable
filtering and see all changes.

### How it appears in each format

**Markdown**: An info note at the bottom:
```
> ℹ️ 12 redundant change(s) hidden (derived from root type changes).
> Use `scope.show_redundant: true` to show all.
```

**JSON**: A top-level `redundant_count` field, and per-change `caused_by_type`
and `caused_count` annotations on root type changes.

**SARIF**: `caused_by_type` and `caused_count` in result `properties`;
`redundant_count` in run-level properties.

**HTML**: A highlighted banner showing the redundant count.

**XML (ABICC compat)**: `<redundant_changes>` element in `<problem_summary>`,
`<caused_by>` and `<caused_count>` elements on individual problems. Both binary
and source sections include their own redundant counts.

**JUnit XML**: Redundant changes are filtered upstream before the formatter
receives them, so derived changes do not appear as test cases. No
JUnit-specific redundancy metadata is emitted.

## Public-header surface scoping

Public-header surface scoping restricts findings to the *public* ABI
surface, plus the types reachable from it.

"Public" is **not** simply "exported AND declared". abicheck models three
independent facts per declaration, each answerable `true` / `false` /
`unknown`:

| Fact | Question |
|---|---|
| `declared_in_headers` | Does a declaration for it exist in the headers this run parsed? |
| `in_public_contract` | Does it belong to the promised public contract for this run's scope/contract selection? |
| `binary_exported` | Does the artifact's export table carry a symbol for it? |

They are reported per finding under `surface_facts` (report schema 4.4). The
distinction is load-bearing, not pedantic: a **public inline or header-only
declaration** is genuinely `declared_in_headers: true`,
`in_public_contract: true`, `binary_exported: false` — it is part of your
public API and has no exported symbol. A two-fact "exported AND declared"
model explains it out of existence. Likewise, a headerless snapshot answers
`declared_in_headers: unknown`, which is not the same as `false`. Changes that fall outside that
surface (e.g. a layout change to an internal struct no public API references)
are **not dropped**: they are moved to an audit ledger so the "why was this
excluded" trail stays inspectable. Internal-type leaks are never filtered.

Scoping is **on by default**. When no public-header surface
can be resolved — e.g. comparing two stripped `.so` files with no header or
DWARF provenance — scoping is automatically a no-op and every finding is
reported, so the default never hides anything it cannot place. Pass
`--contract all` to force the unscoped report for one run (every finding,
regardless of surface; it also turns on per-finding contract evaluation,
adding the `contract_*` fields to the report), or set `.abicheck.yml`'s
`scope.public: false` to keep it unscoped without contract evaluation. (The
former CLI opt-in/opt-out flag pair was removed; scoping was already the
default.)

The ledger is **always** reported — there is no switch. (`--show-filtered`
was removed; the scope/reconciliation ledger, the pattern-modulation ledger
and the `--suppress` audit are unconditional.)

### Widening the surface (`scope.public_symbols`)

Some symbols you *do* guarantee as public can't be seen by header provenance —
hand-written asm stubs, `.def` exports, `extern "C"` shims, or symbols whose
MSVC mangling castxml can't match. The **widening overlay** forces
such symbols back into the public surface so their changes are reported rather
than demoted:

`scope.public_symbols` is a **`.abicheck.yml` key, not a command-line
argument**. The per-run CLI spellings it replaced no longer exist (see
[Upgrading to 0.6 §C3](../start/upgrading-to-0.6.md#c3-header-development-package-inputs)),
so a project states this once:

```yaml
# .abicheck.yml
scope:
  public: true
  public_symbols:
    - my_asm_stub
    - _ZN3foo3barEv
```

```bash
abicheck compare old.so new.so --config .abicheck.yml
```

Entries match **exactly** — the raw symbol, or a qualified name's trailing
`::` segment (so `foo` also matches `ns::foo`). Globs are not supported
(`mylib_*` matches nothing); list each symbol. See
[Config File Reference](../reference/config-file.md#scope).

Matching is on the symbol as recorded on the finding (mangled or demangled),
plus the trailing `::` segment of a qualified name. Widening only ever *keeps* a
finding — it can never hide a break — and only takes effect while
public-header scoping is on (the default, `scope.public: true`). It is the counterpart to suppression, which *narrows*
the surface; the two remain separate, auditable inputs.

### How it appears in each format

Each demoted finding carries a `reason` code explaining why it was excluded:

- `not-exported` — the symbol is known but not in the public export set.
- `non-public-type` — the type is reachable from no public API root. This
  includes a private type only the debug info describes (a struct in `src/`
  that no `-H` header declares); its finding carries
  `surface_facts.declared_in_headers: "false"`, and `--contract all` gates on
  it as a run without headers does. Two things are not recorded: a type debug
  info describes on one side only, which is not evidence of a removal, and a
  type the headers only forward-declare on both sides, whose layout no caller
  can see.
- `private-header` — the declaration originates in a project header outside
  the public-header set.
- `system-header` — the declaration originates in a toolchain/system header
  (`/usr/include`, MSVC, Xcode SDK, …).
- `no-provenance` — a type demoted by reachability while provenance *was*
  available for the snapshot but not for this type, so the demotion is
  reachability-based rather than provenance-confirmed (reduced confidence).

The `private-header` / `system-header` reasons are provenance-derived: they
only appear when the snapshots were produced with a `-H`/`--header`
public-header set -- both `dump` and `compare` derive provenance
from it directly (a file entry tags that header public, a directory entry
tags everything under it); the separate `--public-header-dir` spelling this
paragraph once named was consolidated into the same `-H`/`--header` option
and is gone. Provenance is supported for
ELF, PE (provenance from PDB `LF_UDT_SRC_LINE`), and Mach-O inputs. Without a
public-header set, every declaration's origin is `unknown` and only the
linkage/reachability reasons above are emitted.

### Scope-resolution confidence

The ledger also carries a structured **confidence** in the surface resolution
itself, distinct from the overall verdict confidence:

- `confidence`: `"high"` (a clean header-scoped run) or `"reduced"`.
- `notes`: structured codes explaining any reduction —
  `header-backend-unavailable` (header scoping was requested on a PE/Mach-O
  binary but the header parse failed, so the dump fell back to the export
  table), `export-binding-unresolved` (the headers parsed and were kept, but
  no declaration could be bound to any export), both recorded on the snapshot
  as `scope_fallback`; `mangling-fallback` (the pre-2026-11-09 spelling of the
  latter, which discarded the headers; only older stored snapshots carry it);
  or `no-provenance` (the surface resolved without any declaration
  provenance).

**Text**: an audit block on stderr (the reason is shown in parentheses):
```text
Filtered as non-public ABI surface (1 finding, public-header scoping):
  - type_size_changed: InternalCache (non-public-type)
```

**JSON**: A top-level `surface_scope` object (present only when scoping is
active):
```json
"surface_scope": {
  "enabled": true,
  "confidence": "high",
  "notes": [],
  "out_of_surface_count": 1,
  "out_of_surface_changes": [
    {"kind": "type_size_changed", "symbol": "InternalCache",
     "description": "Size changed: InternalCache (64 → 128 bits)",
     "source_location": null, "reason": "non-public-type"}
  ]
}
```

**SARIF**: A `surfaceScope` object in run-level `properties` with
`confidence`, `notes`, `outOfSurfaceCount`, and `outOfSurfaceChanges` (same
per-finding fields, camelCased; `reason` included when known), present only
when scoping is active.

## `output.view` display filter (`show=...`)

Limit displayed changes by severity, element, or action (AND across dimensions,
OR within each). Does not affect the verdict or exit codes. Set it with the
config key `output: {view: [...]}` in `.abicheck.yml`, or per run with
`--set 'output.view=[...]'`. Repeat the `show=` token to OR further groups of
tokens together.

```bash
abicheck compare old.json new.json --set 'output.view=["show=breaking,functions,removed"]'

# or in .abicheck.yml
# output:
#   view: ["show=breaking,functions,removed"]
```

**Markdown / JSON / HTML**: Changes are filtered before rendering. A note shows
how many changes matched: `> Filtered by: --set 'output.view=["show=..."]' (5 of 42 changes
shown)`. Each OR'd `show=` group is one item of that list, and the note is
the `output.view` config key (`--set` or `.abicheck.yml`) that reproduces it.

**SARIF**: The `show_only` parameter filters which results appear in the SARIF
output.

**JUnit XML**: The `show_only` parameter filters which test cases appear in the
output. Filtered-out changes are omitted entirely.

## One-line summary (`-o oneline=...`)

`--stat` was removed (CLI cleanup phase two, PR 1). For a compact one-line
summary in a CI log, use `-o oneline=...`:

```bash
$ abicheck compare old.json new.json -o oneline=-
BREAKING: 3 breaking, 1 risk, 38 compatible (42 total) [12 redundant hidden]
```

(This used to be reachable only via the built-in `quick` `--profile`;
`--profile` was removed outright in 0.6 — and
`oneline` promoted to a first-class export format instead of losing the
capability.)

For a machine-readable summary, use plain `-o json=...` and read the
`summary` object — it is already present in the full JSON report alongside
`changes`, so there is no separate summary-only shape to ask for:

```bash
$ abicheck compare old.json new.json -o json=-
{"library": "libfoo", "verdict": "BREAKING", "summary": {...}, "changes": [...]}
```

### `summary.change_inventory` — what changed vs. what is standing debt

`breaking`/`source_breaks`/`risk_changes`/`compatible_additions`/
`total_changes` count **every** retained finding, including cross-source
hygiene findings whose problem is present identically on both sides. Those
are standing inventory, not something this comparison observed — `compare()`
already declines to charge one to the verdict, which is why a byte-identical
rebuild could report `verdict: NO_CHANGE` beside `risk_changes: 32`.

`summary.change_inventory` (schema 5.3) is the split, in five
non-overlapping populations:

```json
"change_inventory": {
  "compatibility_changes": 0,
  "compatibility_breaking": 0,
  "compatibility_source_breaks": 0,
  "compatibility_risk": 0,
  "compatibility_compatible": 0,
  "hygiene_introduced": 0,
  "hygiene_resolved": 0,
  "hygiene_persistent": 32,
  "hygiene_not_evaluated": 0
}
```

`compatibility_changes` plus the four `hygiene_*` states equals
`total_changes`. The four `compatibility_*` verdict counters run over the
subset compatibility policy actually scored, so their sum can be lower when
a finding was never evaluated. A CI gate that should not fail on
pre-existing debt reads `compatibility_changes`; the debt itself stays fully
listed in `changes[]` and in `cross_source_evolution`, per the record-before-disposing rule.

The `--stat`/`-o oneline=` one-line summary uses the same population: its
total is `total_changes`, and the standing inventory is its own
`header/binary consistency` clause, so the parts add up to the total. The
`; hygiene: ...` suffix names the states.

```text
NO_CHANGE: no compatibility changes, 32 header/binary consistency (32 total); hygiene: 32 persistent
```

## `output.view: [root-cause]`

Groups findings that share a root cause under one entry, instead of listing
every change individually — e.g. an internal helper's `func_removed` finding
and the `internal_symbol_required_by_public_api` overlay finding that names
it both land in the same group. Supported for the `json`/`markdown`
(the default rendered text output), and `sarif` (as additive `properties`,
see below); `junit` still renders as `full` (no testsuite grouping
equivalent yet — JUnit's `<testcase>` model already groups by symbol, not
by finding). This is a
first slice reusing the existing `Change.caused_by_type` field;
a future slice (G29 Phase 6) will additionally correlate consumer-overlay
findings that don't share a `caused_by_type` today.

```bash
abicheck compare old.json new.json --set 'output.view=[root-cause]' -o json=-
```

```json
{
  "root_causes": [
    {
      "root_cause_id": "ad544909f783ad0d",
      "root": "ns::internal::helper",
      "finding_count": 2,
      "findings": ["... the two grouped Change entries ..."]
    }
  ],
  "root_cause_count": 1,
  "changes": ["... the same findings, flat, for backward compatibility ..."]
}
```

The Markdown/text rendering groups the same way, one `### root` heading per
group instead of the default full mode's severity-bucketed sections:

```bash
abicheck compare old.json new.json --set 'output.view=[root-cause]'
```

```markdown
## Root Causes (1)

### `ns::internal::helper` (2 findings)

- **func_removed**: helper removed
- **internal_symbol_required_by_public_api**: required
```

SARIF keeps its normal one-result-per-finding shape (so every existing
SARIF/code-scanning consumer keeps working unchanged) but adds
`properties.rootCauseId`/`properties.rootCause` to every result — group them
yourself by `rootCauseId` if you want the same buckets JSON/markdown show:

```bash
abicheck compare old.so new.so --set 'output.view=[root-cause]' -o sarif=-
```

```json
{
  "ruleId": "internal_symbol_required_by_public_api",
  "properties": {
    "rootCauseId": "ad544909f783ad0d",
    "rootCause": "ns::internal::helper"
  }
}
```

## `output.view: [impact]`

Renders the `full` report plus an impact summary table showing root changes and
how many interfaces each affects. Available in Markdown and HTML formats.

```bash
abicheck compare old.json new.json --set 'output.view=[impact]'
```

On a directory/package comparison, `output.view: [impact]` computes one impact
table per library (JSON's per-library `impact_table` field; a Markdown
"Impact" section under each library's own findings) instead of the
single-comparison table above — there is no one aggregate table across
libraries, since each library's root-cause changes are its own.

## Several artifacts from the same run

`compare` computes its comparison once, and `-o` is repeatable: every export
renders that same result, so asking for more artifacts never re-runs the
analysis and never changes the verdict or the exit code.

```bash
# A markdown report for humans, plus a JSON artifact for tooling —
# one comparison, two outputs.
abicheck compare old.json new.json \
  -o markdown=- \
  -o json=report.json
```

- One `FORMAT=DESTINATION` operand per export: the format and its
  destination are stated together, so neither half can be given without the
  other, and `-` is the stdout destination.
- At most one export may name `-`: two documents interleaved on one stream
  would produce neither.
- No two exports may resolve to the same destination — the second would
  silently overwrite the first, so it is a usage error, caught before the
  comparison runs.
- Every export renders the same document under the same display options.
  A `show=` token in `output.view` applies to all of them; the complete
  disposition, suppression and `filtered_summary` accounting stays in every
  machine projection regardless, so nothing is hidden by narrowing what is
  displayed.
- Also works for a directory/package (release) comparison: the per-library
  fan-out renders every requested format from the same already-computed
  per-library results, without re-running any library's comparison. Only
  `json`/`markdown`/`junit`/`oneline`/`html` are available there —
  `sarif`/`review` still require a single-pair comparison. See
  [Release HTML report](#release-html-report) for what the release `html`
  page contains.

The bundled GitHub Action uses this to get JSON for its sticky PR comment
without re-running the whole comparison a second time.

---

## Analysis confidence and evidence tier

Every comparison reports how much evidence backed the verdict, so consumers can
calibrate trust. Three related fields appear in the Markdown "Analysis
Confidence" section and the JSON report:

| Field | Type | Meaning |
|-------|------|---------|
| `confidence` | `high` / `medium` / `low` | Overall trust level (does the available evidence corroborate the verdict, and were any detectors disabled). |
| `evidence_tier` | `elf_only` / `dwarf_aware` / `header_aware` | **Canonical, ordered analysis depth.** Key trust decisions off this scalar. |
| `evidence_tiers` | list of strings | Raw data sources that were available (`elf`, `dwarf`, `dwarf_advanced`, `header`, `pe`, `macho`). Retained for backward compatibility. |

The `evidence_tier` scalar collapses the raw sources into a single ordered label
(shallow → deep):

- **`elf_only`** — symbol-table-only. Binary export tables (ELF/PE/Mach-O) are
  present, but there is no DWARF debug info and no header/AST surface. Only
  symbol add/remove and version changes are observable; struct layout, enum
  values, and type changes are **not**.
- **`dwarf_aware`** — DWARF (or equivalent debug info) is present, enabling
  struct layout, enum, and calling-convention analysis, but no header/AST
  surface is available to cross-check declared API intent.
- **`header_aware`** — a parsed header/AST surface (functions/types/enums) is
  present. The richest of the three **artifact** tiers: it can reason about
  declared-but-not-emitted API (default-argument values, `const`/`constexpr`
  constants, `final`, access, ref-qualifiers). It does **not** see macro
  contracts or inline/template **body** changes — castxml/clang's declaration
  AST doesn't model macros or bodies at all; that requires the separate L4
  source-ABI-replay layer below.

These three values correspond to the **artifact** evidence layers **L0–L2**.
The higher layers do **not** promote this scalar, and they differ in what they
produce:

- **`dump --build-info build/`** only bakes the build context into *how* the headers are
  parsed and records `parsed_with_build_context` on the snapshot. On its own it
  adds **no** L3 findings and **no** evidence-coverage table — a plain
  `compare old.json new.json` of two `-p`-dumped snapshots still reports only the
  L0–L2 artifact verdict.
- **Build/source build/source packs (L3/L4)** are what add build-diff/source-diff
  **findings** and the `layer_coverage` table, and only when you pass them at
  compare time via `--build-info` (or a deeper
  `--depth` over `--sources`). These findings follow the authority rule
  — L3/L4 never overrides an artifact-proven verdict.

See [Evidence & Detectability](../learn/evidence-and-detectability.md) for the
full L0–L4 model.

```json
{
  "verdict": "BREAKING",
  "confidence": "high",
  "evidence_tier": "header_aware",
  "evidence_tiers": ["elf", "dwarf", "header"]
}
```

### Per-finding epistemic status (`evidence_status`)

The three fields above describe the comparison as a whole. Each individual
finding in `changes[]` (JSON) or SARIF `results[].properties` can also carry
an `evidence_status` (JSON) / `evidenceStatus` (SARIF) label — *how* that
specific finding was proven, distinct from its `kind`/`severity` (*what* it
is):

| Value | Set when | Means |
|-------|----------|-------|
| `artifact_proven` | the finding's kind is intrinsically a `BREAKING_KINDS` member, **and** this comparison's `evidence_tiers` confirm a real binary was examined | L0/L1/L2 artifact evidence confirms a shipped ABI break. |
| `unattributed` | the finding's kind is intrinsically a `BREAKING_KINDS` member, but this comparison's `evidence_tiers` show only `"header"` — no real binary (ELF/PE/Mach-O/DWARF) was ever examined | The kind's own classification still stands, but this specific run cannot back it with an actual artifact — e.g. a Python-API caller comparing hand-built/loaded `AbiSnapshot` objects. Not a downgrade of the *kind*, only of what *this run* can claim to have proven. |
| `source_contract` | intrinsically `API_BREAK_KINDS` | A source-level break that needs a recompile or a policy decision — not necessarily a shipped ABI break. |
| `contextual_risk` | intrinsically `RISK_KINDS` (`COMPATIBLE_WITH_RISK` under the default policy) | Build/source/deployment context suggests risk without proving a break. |
| `consumer_proven` | *(set explicitly, not derived from the finding's own classification)* | Runtime/`appcompat`/`plugin-check` evidence demonstrated that a **specific** consumer actually depends on what changed — see [Application Compatibility](appcompat.md). |
| `not_checkable` | *(the finding itself)* | The finding **is** the missing-evidence signal (`evidence_required_missing`), not a break — the coverage gap is explicit rather than a silent gap in the report. |

`COMPATIBLE`/`NO_CHANGE` findings (additions, clean comparisons) carry no
`evidence_status` — there is no epistemic strength to qualify.

**`evidence_status` is a function of the finding's `kind`, refined by exactly
one comparison-level fact** — unlike `severity`/the gate/exit code, it
follows *no* verdict-modulation mechanism at all: not the active `--policy`
(a named policy like `plugin_abi` folds every `COMPATIBLE_WITH_RISK` kind
into its breaking set for gating; `sdk_vendor` downgrades source-level
kinds), not a `PolicyFile` kind-set override, not a `PolicyFile`
`evidence_policy` ceiling (the `build_context_drift`/`source_only_findings`/
`graph_risk_findings` knobs), and not a per-finding
`effective_verdict` (pattern modulation, frozen-namespace
escalation). All of those change what *fails the build*, not what evidence
actually proved — and since more than one of them share the same
`effective_verdict` field, there is no reliable way to tell "a detector
individually re-examined this one finding" apart from "an operator's
evidence-tier ceiling swept a whole bucket," so none are trusted. The one
comparison-level signal that *is* trusted is the run's own
`evidence_tiers` — not a gating decision at all, but a positive record of
what was actually examined — which is what distinguishes `artifact_proven`
from `unattributed` above. `severity` answers "does this fail the build
under the active policy?"; `evidence_status` answers "what kind of evidence
backs this finding, full stop?" — the two fields *can* disagree, and that's
by design.

```json
{
  "kind": "func_removed",
  "symbol": "_Z3foov",
  "severity": "breaking",
  "evidence_status": "artifact_proven"
}
```

### Stable finding IDs and structured operation (`finding_id`, `operation`)

Each finding in `changes[]` also carries:

- **`operation`** — a structured `"added"` / `"removed"` / `"modified"`
  classification, derived from the same kind-suffix rule the `show=`
  `added`/`removed`/`changed` tokens already use. Lets a consumer group or
  filter findings by operation without hand-maintaining its own list of
  `_added`/`_removed` kind-name suffixes.
- **`finding_id`** — a stable, deterministic fingerprint (a truncated SHA-256
  hash of `kind`/`symbol`/`old_value`/`new_value`/`source_location`/
  `description`, plus a seventh, conditional input as of schema 2.53 — see
  below) that identifies *this finding* independent of its position
  in the `changes[]` array. Two `compare` runs over the same underlying
  change produce the same `finding_id`, so a consumer can correlate a
  finding across two report runs (e.g. tracking a waiver, or diffing which
  findings are new between two CI runs) without relying on array order or
  index, neither of which abicheck guarantees stays stable release to
  release. `description` is included specifically to disambiguate two
  otherwise-identical findings on the same symbol (e.g. the same
  pointer-depth change reported on two different parameters of one
  function). `finding_id` deliberately excludes policy-derived fields
  (`severity`, `evidence_status`) — the same underlying finding hashes
  identically regardless of the active `--policy`. As of schema 2.53, a
  typedef/constant occurrence-level finding whose identity needs collision
  disambiguation (not itself a reported field) has that internal
  discriminator appended as a seventh hash input; every other finding's id
  is unaffected.

```json
{
  "kind": "func_removed",
  "symbol": "_Z3foov",
  "operation": "removed",
  "finding_id": "3f2a9c8b1d4e5f60"
}
```

### Recommended action per finding (`recommended_action`)

Each finding carries the step a **consumer** of the library has to take. It
depends on what changed as well as on the finding's verdict: a rebuild fixes a
changed struct layout, but not a removed function.

| `recommended_action` | When | Meaning |
|---|---|---|
| `recompile_and_relink_required` | binary break, source still compiles | Rebuild against the new library. |
| `recompile_required` | a value consumers compile in changed | Built binaries keep running with the old value until they are recompiled. |
| `source_change_required` | the entity is gone, or its old use no longer compiles | Change the source that uses it; a rebuild alone is not enough. |
| `verify_deployment_compatibility` | risk that depends on the target system | Check that the systems you deploy to meet the new requirement. |
| `verify_consumer_usage` | risk that depends on consumer code | Check how your code uses the entity. |
| `review_recommended` | verdict `COMPATIBLE`, not an addition | A quality issue: compatible, but worth a look. |
| `no_action_required` | verdict `COMPATIBLE`, an addition or an informational record | Nothing to do. |

`remediation` is the counterpart for the library's **maintainer**: one sentence
on how to avoid or repair the change. It is prose, so do not parse it.

```json
{
  "kind": "func_removed",
  "symbol": "_Z3foov",
  "severity": "breaking",
  "recommended_action": "source_change_required",
  "remediation": "Restore the export, for example as a deprecated wrapper or alias, or ship the removal under a new major version and SONAME."
}
```

### What a finding means (`impact`)

`impact` says what the change means for consumers. When the run's evidence
grades a finding below its kind's usual verdict (`modulation_reason` is set),
`impact` gives the reason for that grade. For example, a function dropped from
the headers but still exported does not claim that programs fail to load.
[Change Kind Explanations](../reference/change-kind-explanations.md) lists the
text, the remedy and the evidence needed for every kind.

### Reviewer guidance for additions (`reviewer_action`)

`recommended_action: "no_action_required"` is accurate for the *old binary
consumer* — nothing to recompile, nothing to relink — but collapses every
addition to the same value even though a reviewer approving new public API
surface almost always has something to check. Findings with
`recommended_action: "no_action_required"` also carry a `reviewer_action`
key with that finer-grained guidance; every other finding omits the key,
since `recommended_action` itself is already reviewer-actionable there.

| `reviewer_action` | When | Meaning |
|---|---|---|
| `review_exhaustive_switches` | kind `enum_member_added` | Old binaries are unaffected, but a source consumer's exhaustive `switch`/sentinel-value pattern may silently miss the new value. |
| `document_stable_replacement` | kind `experimental_graduated` | An unstable API just became part of the stable support contract — document the change, don't just ship it. |
| `confirm_public_api_intent` | every other addition | Confirm the new export was intentional (not an accidental symbol leak) and consider a release note. |

```json
{
  "kind": "enum_member_added",
  "symbol": "Color::PURPLE",
  "severity": "compatible",
  "recommended_action": "no_action_required",
  "reviewer_action": "review_exhaustive_switches"
}
```

### Typed gate summary (`severity.blocking`, `severity.blocking_categories`)

When `--severity-*` configuration is active, the top-level `severity` object
gets two additional fields alongside the existing `config`/`categories`/
`exit_code`:

- **`blocking`** — `true` when the severity-aware exit code is non-zero
  (equivalent to `exit_code != 0`, provided as a named boolean so a consumer
  doesn't have to know the exit-code convention).
- **`blocking_categories`** — the list of category names (`abi_breaking`,
  `potential_breaking`, `quality_issues`, `addition`) that both have findings
  *and* are configured `error` — i.e. the categories actually responsible for
  the non-zero exit code, mirroring SARIF's `properties.severityGate` block.

  `categories` also carries `informational` (schema 6.0): findings that
  record that nothing changed. Its level is always `info`, it is absent
  from `config`, and it never appears in `blocking_categories`.
  `summary.informational` gives the same count without a severity setting.
  As of 6.0, `summary.quality_issues` excludes it; the pre-6.0 value is
  `quality_issues + informational`.

```json
{
  "severity": {
    "config": {"abi_breaking": "error", "potential_breaking": "warning", "quality_issues": "warning", "addition": "error"},
    "categories": {"addition": {"severity": "error", "count": 1}},
    "exit_code": 1,
    "blocking": true,
    "blocking_categories": ["addition"]
  }
}
```

---

### Contract-evaluation report fields (`contract_relevance`, `contract_coverage_failures`)

Under `--contract`, two field groups appear that aren't present
in a plain `compare` report — mental model and command reference:
[Contract-Aware Compatibility](../learn/contract-aware-compatibility.md),
[Contract Evaluation](contract-evaluation.md).

**Per finding** — whether policy actually scored it, and why:

```json
{
  "kind": "func_removed",
  "symbol": "detail::internal_helper",
  "contract_relevance": "PROVEN_OUT_OF_CONTRACT",
  "contract_reason_code": "terminal_authoritative_exclusion",
  "contract_assurance": "complete",
  "compatibility_evaluation_status": "NOT_EVALUATED",
  "compatibility_decision": null,
  "gate_contribution": 0
}
```

Read this as: **the finding is real and detected — `compatibility_decision:
null` means policy never ran on it, not that it was judged compatible.**
`contract_relevance`/`contract_reason_code` say why it was excluded from
scoring; `gate_contribution: 0` confirms it moved neither the verdict nor
the exit code.

**Run level** — the separate question of whether there was enough evidence
to make *any* contract decision at all:

```json
{
  "contract_coverage_failures": [],
  "contract_coverage_exit_contribution": 0
}
```

An incomplete-evidence run looks like this instead. Compatibility itself has
no separate process exit — only the overall exit code does — so read this as:
the compatibility *verdict* stays `NO_CHANGE` (nothing evaluated found a
problem), while `contract_coverage_exit_contribution: 1` independently
floors the overall process exit at `1` by default, because the two axes are
orthogonal:

```json
{
  "verdict": "NO_CHANGE",
  "contract_coverage_failures": [
    {
      "provider": "export_table",
      "side": "old",
      "record_id": "export_table:old",
      "reason": "provider_unavailable",
      "status": "unavailable",
      "completeness": "not_started",
      "mode": "exports",
      "suppressible": false
    }
  ],
  "contract_coverage_exit_contribution": 1
}
```

`suppressible: false` is structural, not a default someone forgot to flip —
a `CoverageFailure` has no `kind`/`symbol`/`source_location` for
`--suppress` to match against, so it cannot silence one even in principle.

---

## JSON schema and stability guarantees

The `compare -o json=...` document is a **stable, machine-readable contract**.
It is described by a versioned [JSON Schema](https://json-schema.org/) (draft
2020-12) that ships inside the package at
`abicheck/schemas/compare_report.schema.json` and is importable:

```python
from abicheck.schemas import (
    REPORT_SCHEMA_VERSION,        # the MAJOR.MINOR this build emits
    COMPARE_REPORT_SCHEMA_PATH,   # pathlib.Path to the .schema.json
    load_compare_report_schema,   # -> dict
)
```

Every JSON report carries a top-level `report_schema_version` field
(`MAJOR.MINOR`) so consumers can detect the contract version they are reading.

> **`run_outcome`.** Every JSON report (`compare`/release, schema 2.48;
> `scan`, schema 1.24; and the not-comparable refusal document alike)
> carries an additive top-level `run_outcome` block —
> `compatibility`/`assurance`/`gate`/`operational`/`lifecycle`, plus
> (schema 2.50) `scope` — its own `schema_version` is `1.1`
> once `scope` is present; a `1.0` block has no `scope` and reads as
> `complete` — the report's independent-axis outcome
> — alongside the unchanged
> `verdict`/`exit_code`/`severity` fields; nothing existing changes
> meaning or is removed. `gate` is an exit-code-free category
> (`none`/`addition_quality`/`potential_breaking`/`abi_breaking`).
> `operational` is an **independent** axis, not proof that no compatibility
> result exists: it is `none` when nothing operational went wrong, and any
> other value (`budget_overflow`/`not_comparable`/`evidence_contract_error`/
> `extraction_error`/`no_comparison_completed`) flags an incomplete part of
> the run — but `compatibility`
> can still be non-`null` alongside it, e.g. a late budget/evidence abort
> that retains an already-completed verdict, or a release/scan set whose
> reported `compatibility` is one member's real result while a *different*
> member independently failed operationally. `compatibility` is `null`
> only when no real comparison ran at all: a resolve-baseline failure, a
> bootstrap/new-target advisory pass, or a not-comparable refusal
> (`operational: "not_comparable"`).

> **Two version numbers, two contracts.** `report_schema_version` (above)
> versions the **comparison report** emitted by `compare`. It is distinct from
> the `schema_version` integer inside a **snapshot** (`.abi.json`) produced by
> `dump` — that one versions the on-disk ABI surface, and its current value
> lives on its own fact-owner page
> ([Snapshot format](../reference/snapshot-format.md)), not here.
> `abicheck dump -o snapshot.abi.json` writes a **snapshot** (carrying `schema_version`),
> not a report, so it has no `report_schema_version`. A report and a snapshot can
> carry different version numbers at the same time; consumers should read
> whichever field belongs to the file they loaded.
>
> **Retired third shape (historical).** Before 0.6 deleted the
> `scan` command outright (no alias, no deprecation window), `scan`'s own
> JSON output emitted a **third, separate shape**: a `ScanOutcome` object (`mode`,
> `level`, `risk`, `verdict`, `exit_code`, …) carrying its own top-level
> `scan_schema_version` field (`MAJOR.MINOR`) — independent of, and not
> interchangeable with, `report_schema_version`. Through `1.30` the typed
> Python `ScanResult.to_dict()` envelope stamped the same value and nested
> the `ScanOutcome` dict under its `report` key; that type was removed in
> 0.6, ahead of the command itself. Nothing produces a new
> `scan_schema_version` report any more, and `abicheck.schemas.
> SCAN_SCHEMA_VERSION` no longer exists. Tooling that reads a **stored,
> previously-generated** scan-shaped report (recognized structurally by its
> own `scan_schema_version` key) still recognizes it as retired input rather
> than silently misreading it as a `compare` report — `pr_comment.py`'s
> `build_model()` raises a clear error naming the replacement, and
> `buildsource/check_report.py`'s schema-stamping leaves a stored
> `scan_schema_version` untouched rather than stamping the current
> `report_schema_version` onto it. There was never a packaged
> `.schema.json` for scan output (unlike `compare`'s
> `compare_report.schema.json`).
>
> `compare` has three report-schema version markers today, one per report
> shape: `report_schema_version` above for a two-sided `compare` report,
> **`audit_report_schema_version`** for `compare --no-baseline -o
> json=...`'s single-build audit document (`AUDIT_REPORT_SCHEMA_VERSION`,
> `abicheck/report/no_baseline_document.py`), and
> **`audit_set_report_schema_version`** for `compare --no-baseline DIR`'s
> N-library `audit_set` envelope ([`audit_set_report.schema.json`](../reference/schemas/v1/audit_set_report.schema.json)),
> whose `members[].report` each carry the single-build audit document
> verbatim and whose root `findings` are every member's findings tagged with
> `member`; `set_findings` holds what the members show together. The audit document
> deliberately carries *only* its own marker and never
> `report_schema_version`: the compare report's schema tells consumers to
> accept any matching MAJOR, so stamping an audit there would be a
> different document wearing the compare report's identity. A consumer
> keys off whichever marker the document it loaded actually carries --
> which is the rule for every report family, not just these two: `aggregate`
> is its own document with its own `aggregate_schema_version` (see
> [`aggregate`'s own report shape](#aggregates-own-report-shape) below), so
> "three markers" is a fact about `compare`, never a discriminator to apply
> across all of abicheck's output.
> `compare`'s own top-level
> `coverage_warnings` field (e.g. a warning that the two compared binaries
> are byte-identical — a possible mistaken input, not a real "no ABI
> differences" result) is omitted when there is nothing to warn about.

```json
{
  "report_schema_version": "8.1",
  "library": "libfoo.so.1",
  "verdict": "BREAKING"
}
```

> **`effective_config_digest`/`effective_config_fields` (schema 2.45; the
> field set itself grew again in 2.46 -- see below).**
> Every `compare`/`compare-release` JSON report carries a
> `sha256:...` fingerprint of the resolved gate/policy/surface/contract
> configuration the comparison actually ran under, alongside the named
> field dict it was hashed from — so two reports (or a report replayed
> later) can be compared for "did the resolved configuration change"
> without a byte-for-byte diff, and a mismatch can be attributed to a
> specific field rather than read as an opaque hash. `effective_config_
> fields["_tier"]` is `"contract"` when the run resolved a full
> `CompatibilityEvaluationConfig` (whenever `--pack` selected a pack, not
> only under `--contract` — real pack identities included) or `"baseline"`
> otherwise (the policy/gate fields every comparison resolves regardless);
> the two tiers are not cross-comparable. See
> `abicheck.effective_config_digest`'s own module docstring for the full
> field set and precedence.

#### Historical: `scan --against`'s report cap and truncation

`scan` was deleted outright in 0.6 (no alias, no deprecation
window); the rest of this subsection is a historical record of a stored,
`scan_schema_version`-keyed report's shape, kept for anyone reading an old
report rather than as a live command reference.

`scan --against`'s `diff` block itemized the comparison's gating findings
(`findings`) and any `--suppress`-silenced ones (`suppressed`), each capped at
20 entries by default so a large diff could not blow up the always-on scan
output — `compare -o json=...` remains the way to see every finding
unconditionally. The cap was raised or lowered per run with `scan
--max-findings N`, or globally via the (now-removed) `ABICHECK_MAX_BASELINE_
FINDINGS` environment variable. **There is no current `compare` equivalent of
this per-run finding cap, and deliberately so** — a machine export is never
truncated, so a plain `compare`/`compare --no-baseline` invocation itemizes
every finding uncapped. In the multi-library/release fan-out
(`compare release-1.0/ release-2.0/`) the *human* summary still bounds each
library's itemized findings, automatically and unconfigurably: complete data
is what a machine export is for, and every library's own complete report is
one export away (`-o json=reports/`).

When either list is actually truncated, the block sets the existing
`findings_truncated`/`suppressed_truncated` booleans (schema 1.8+) and, since
schema 1.10, also `findings_truncated_kinds`/`suppressed_truncated_kinds` — a
`ChangeKind -> count` map of what was cut from that list, so the shape of a
truncated diff (which kinds dominate) is visible without rerunning at a
higher cap. Both maps are absent when nothing was truncated.

Each entry in `suppressed` also carries `suppression_rule` (which
`--suppress` rule matched it) and `pre_suppression_bucket` (the
`breaking`/`api_break`/`risk`/`compatible` bucket the finding would have
counted as had `--suppress` not withheld it) — a suppressed finding's report
entry always says more than "suppressed", so a reader can tell a suppressed
ABI break apart from a suppressed cosmetic note. The retired `scan --against`'s own text output printed the same information: an always-present
`suppressed=N` count in the "Baseline comparison" line, and
`--show-suppressed` itemized each one.

Since schema 1.11, any `findings`/`suppressed` entry for a removal whose ELF
symbol linkage was captured also carries `symbol_binding`
(`global`/`weak`/`local`/`unique`/`other`) — the same field
`compare -o json=...`/SARIF emit (see `binding:` under
[Suppressions](suppressions.md)), so a `binding:`-scoped suppression's
match/no-match was auditable from the retired `scan --against` too.

Since schema 3.5, every `compare -o json=...` report carries an
unconditional top-level `finding_evolution` object: `counts` (one entry per
`FindingEvolution` state — `introduced`/`resolved`/`persistent`/
`not_evaluated`) and `resolved` (findings that no longer appear in this
comparison). A plain, single `compare()` run reports every finding
`not_evaluated` and an empty `resolved` list — evolution is only ever
computed by a caller with the extra context needed to answer it (either an
explicit N>1-comparison chain, or a check migrated onto this model — see
below), never guessed. Authority is unaffected either way: a finding's
`kind`/severity/category never changes based on its `evolution` state.

`private_header_leak` (§3 rows 3-4 of
`docs/contribute/plans/one-comparison-product.md`) is the first cross-source
check (`abicheck/buildsource/cross_source_checks.py`) migrated onto this model: run
per side inside `compare`'s own pipeline rather than only under the
now-retired `scan --against` (0.6 went on to delete the command outright), its own
findings now carry a real, non-default `evolution` value
(reflected in `finding_evolution.counts` above) — `introduced` (absent on
OLD with sufficient evidence, present on NEW), `resolved` (present on OLD,
absent on NEW with sufficient evidence), `persistent` (present on both), or
`not_evaluated` when the side needed to answer lacked the evidence to do so
(never conflate this with "clean" — a pre-existing leak whose baseline had
no header evidence reads as `not_evaluated`, never as `introduced`). Every
other, unmigrated finding kind is unaffected. Authority is unchanged here
too — a `private_header_leak` finding stays `RISK` regardless of its own
`evolution` value; evolution never promotes a finding to `BREAKING`.

Since schema 1.13, the block also carries an always-on `additions` array —
the addition-shaped subset of the `compatible` bucket (new public-API
surface, `ChangeKind`'s `ADDITION_KINDS`), itemized the same shape as
`findings` (`"bucket": "compatible"`) regardless of whether severity policy
made any of them the run's blocking cause. On the retired `scan --against`
shape this was capped independently of `findings`' own budget (the same
`--max-findings`/`ABICHECK_MAX_BASELINE_FINDINGS` cap), with
`additions_truncated` set when that cap was hit, alongside `additions_total`
(the exact, untruncated addition count — `compatible`'s own scalar mixes
additions and quality findings, so it can't answer "how many additions,
exactly" on its own). All three keys were omitted when `compatible` had no
addition-shaped entry. This is what let a `scan --against` PR comment (see
the Action's own `pr-comment`/`pr-comment-on` inputs,
[GitHub Action usage](github-action.md))
render a green "public API additions" section the same way `compare`'s own
JSON report already does via its full `changes` list.

The block also carries `quality` (plus optional `quality_truncated`/
`quality_total`) — `additions`'s exact complement, itemizing the
compatible-but-non-addition subset of `compatible` (a quality-category
change like `func_noexcept_added`, or a policy-demoted removal reclassified
compatible) the same shape and under the same cap as `additions`, so the
comment's "safe" total (which reads the full `compatible` scalar) always has
a matching set of itemized rows to show a reviewer, whichever shape those
findings take.

The block also carries `policy` — the resolved compatibility policy name
(e.g. `"strict_abi"`) that actually classified these buckets, the same fact
`compare`'s own top-level JSON report has always carried. Present on any
real comparison (absent only for the `NOT_COMPARABLE`/audit-only `diff`
shapes, which never reach policy classification).

Since schema 1.14, the block also discloses the active `--policy`
audit trail — previously a `scan --against` JSON reader could see a
downgraded verdict with no way to tell which rule produced it, unlike the
`compare`/report path. `policy_overrides` (a `ChangeKind -> verdict` map)
and `policy_reclassify` (the active, non-expired selector-scoped
`reclassify:` rule set — see [Suppressions](suppressions.md)) mirror
`compare`'s own JSON report byte-for-byte, and `policy_file` names the
source path when either is present. Each `findings`/`additions`/`quality`/
`suppressed` entry also gains an optional `reclassified_by` key naming
which rule actually decided that finding's verdict. All four keys are
omitted when no policy file (or no active rule) applies.

```json
{
  "scan_schema_version": "1.14",
  "diff": {
    "breaking": 25,
    "findings": ["... 20 entries ..."],
    "findings_truncated": true,
    "findings_truncated_kinds": {"func_removed": 5},
    "additions": ["... up to 20 entries ..."],
    "policy_overrides": {"func_removed": "COMPATIBLE_WITH_RISK"},
    "policy_reclassify": [{"to": "COMPATIBLE_WITH_RISK", "binding": "weak"}],
    "policy_file": "policy.yml"
  }
}
```

### Per-finding use-case attribution (`affected_use_cases`)

Under `compare --use-cases MANIFEST`, each `changes` entry carries
`affected_use_cases` (report schema 5.10): the sorted names of the
manifest's use cases whose declared entrypoints can be shown to reach that
finding. It is the report-level `use_case_impact.by_use_case` block read the
other way round, joined on `finding_id`, so a finding listed under a use case
there lists that use case here and vice versa. A finding two use cases reach
lists both and is still one finding in every count.

- `[]` means the attribution ran and no declared entrypoint was shown to
  reach the finding -- absence of proof, not proof the finding is harmless.
- The key is absent entirely without `--use-cases`, so other reports are
  unchanged.
- Under an `output.view` `show=` filter both the block and the per-finding lists describe
  only the displayed findings.

The Markdown report adds an `Affects use cases: ...` note under each
reached finding; the review digest adds the same note under each review group
whose findings a use case reaches, and its fallback impacted-symbol list appends
`(affects: ...)`. SARIF, JUnit and the HTML changes table do not carry it.

### Consumer scope (`used_by`/`required_symbol_contract`/`consumer_scope`)

A `--used-by` or `consumers.required_symbols` compare gates its exit code and
`verdict`/`severity`/`run_outcome`/`summary` on the full library, exactly as
an unscoped compare would (workstream D-S1, since schema 3.0) — a supplied
consumer's own confirmed/potential/unresolved impact is reported *beside*
that result, never in place of it:

- `used_by` — a list of per-app summaries (`app`, `verdict`, `missing_symbols`,
  `missing_versions`, `relevant_change_count`, `symbol_coverage`), one per
  `--used-by` or `consumers.manifests` consumer. A consumer named through
  `consumers.manifests` (Workstream D-S1) additionally carries whichever of
  `platform`/`profile`/`provider_baseline`/`digest` its manifest entry
  supplied, `requirement` (`"required"`/`"advisory"`, omitted when
  `"required"` — the default, matching a bare `--used-by` consumer), and,
  for an unreadable **advisory** consumer, `unreadable: true` plus
  `unreadable_reason` (schema 3.3). An unreadable **required** consumer
  (the default) still aborts the run instead of producing an entry, exactly
  as an unreadable bare `--used-by <path>` always has.
- `consumer_impact_summary` — present under the same condition as `used_by`:
  "N of M consumers affected" (`total`, `evaluated`, `affected`,
  `unreadable_advisory`, `unreadable_paths`) across every supplied consumer
  (schema 3.3). `evaluated` excludes an unreadable-advisory consumer (there
  is no verdict to call affected or not); `affected` counts an evaluated
  consumer whose own verdict is neither `NO_CHANGE` nor `COMPATIBLE`.
  SARIF carries the same numbers as the run-level
  `properties.scopedGate.consumerImpactSummary` object (`total`,
  `evaluated`, `affected`, `unreadableAdvisory`, `unreadablePaths`); JUnit
  carries them as testsuite properties `abicheck.consumer_impact.total`,
  `.evaluated`, `.affected`, `.unreadable_advisory`, plus one
  `abicheck.consumer_impact.unreadable_path` per unreadable advisory
  consumer.
- `required_symbol_contract` — the equivalent single object for
  `consumers.required_symbols`.
- `consumer_scope` — one object stating what a consumer-only assessment would
  have concluded on its own: `verdict`, `scope` (`"used_by"` or
  `"required_symbol"`), and, when the run resolved to the severity exit-code
  scheme, `exit_code`/`exit_code_scheme`. Its own `note` field says plainly
  that it is informational.

`changes`/`summary` still gain any scoped-only synthetic findings a supplied
consumer's own imports surface (e.g. `consumer_required_symbol_removed`,
`pe_ordinal_retargeted`) — those are real, additional facts about the
library from that consumer's point of view, so they are folded in
additively; they never change `verdict` or this run's exit code.

Prior to schema 3.0, a scoped compare's `verdict`/`severity`/`summary`/
`run_outcome` were instead *replaced* by the scoped result, with the
original full-library values preserved as `full_verdict`/`full_severity`/
`full_summary`/`full_run_outcome`. Those four keys are gone as of schema
3.0 — see this schema version's own changelog entry
([report schema version history](../contribute/report-schema-history.md)) for the full migration note.

**Stability policy:**

- **Additive** changes — new optional keys, new enum members, relaxing a
  constraint — bump the **MINOR** component. Existing consumers keep working.
- **Breaking** changes — removing or renaming a key, tightening a type, or
  removing an enum member — bump the **MAJOR** component.

Consumers should accept any report whose `report_schema_version` shares their
expected MAJOR component and **ignore unknown keys** (the schema sets
`additionalProperties: true` precisely so that MINOR additions never break
validation). Validating with the bundled schema requires the optional
`jsonschema` package:

```python
import json, jsonschema
from abicheck.schemas import load_compare_report_schema

report = json.loads(open("report.json").read())
jsonschema.validate(report, load_compare_report_schema())
```

### Baseline provenance (`baseline_provenance`)

When the root GitHub Action resolved the baseline itself (`abi-baseline`), the
compare report (schema 6.8) and the directory/package release report (release
schema 2.8) carry a top-level `baseline_provenance` object with the same values
as the Action's `baseline-*` outputs, so a reader of the JSON report alone can
tell a legacy asset from a baseline-set and see which `project_ref` was checked:

```json
"baseline_provenance": {
  "asserted_by": "action",
  "applies_to": "baseline_operand",
  "source": "baseline-set",
  "asset_name": "abicheck-baseline-release.tar.zst",
  "project_ref": "v1.2.0",
  "generation": 3,
  "profile": "release"
}
```

`source` is `legacy-asset`, `baseline-set` or `direct-path`; `project_ref`,
`generation` and `profile` are `null` unless the source is `baseline-set`.
`asserted_by: "action"` means the CLI copied these values and did not verify
them: it did not fetch the asset or read the archive manifest. The schema
reserves a `members` object (per-member records keyed by member name) for a
later per-member provenance; nothing emits it yet. The block is absent when
the run was not given one, and it never affects `verdict`, `severity` or any
exit code.

The Action passes it as `--set report.baseline_provenance=@FILE`, where `FILE`
is a JSON object with the keys `source`, `asset_name`, `project_ref`,
`generation` and `profile`. Any other caller may pass one the same way; the
block still reads `asserted_by: "action"`, because the CLI checks only the
file's shape. A missing or malformed file, or an unknown key, is a usage error
(exit 64) before any analysis. `compare --no-baseline` and a comparison of a
stored BundleFacts document refuse the key.

When the Action resolves a baseline, its own `--set` replaces any
`report.baseline_provenance` written in `.abicheck.yml`, because `--set` beats
the file. To pass a different file in an Action run, use the Action's `set:`
input: its lines come after the Action's own `--set`, so they win.

### Gate or delta comparison (`delta_baseline`)

With `delta-baseline: main` the root GitHub Action compares the same new side
twice: the **gate**, against the release baseline, whose verdict is the
check's verdict and exit code; and the **delta**, against the default-branch
snapshot of the commit the pull request was built on, which the PR comment
shows ([main-snapshot reference](../reference/main-snapshot.md)). Both reports
carry a top-level `delta_baseline` object (compare schema 7.3, release
schema 3.1) saying which one they are:

```json
"delta_baseline": {
  "asserted_by": "action",
  "comparison_role": "delta",
  "decides_exit_code": false,
  "outcome": "resolved",
  "base_sha": "4f2c...e1",
  "branch": "main",
  "gate_verdict": "BREAKING",
  "operand_match": "loader_name",
  "snapshot_sha": "4f2c...e1"
}
```

`comparison_role` is `gate` or `delta`, and `decides_exit_code` is `true`
exactly for `gate`. `outcome` is the base-snapshot lookup's outcome (the
Action's `delta-outcome` output), or `unsupported_operand` for a
directory/package comparison; a `delta` report is `resolved`, or
`base_built` when `delta-on-missing-base: build` built the base commit in the
PR job after the gate (never on a `gate` report).
`base_sha` is the default-branch commit the delta is measured against (`null`
when none was selected), `branch` the branch the snapshot came from, and
`gate_verdict` -- on the `delta` report only -- the gate's verdict, so a
reader of the delta report alone sees what the check decided. `operand_match`
-- also on the `delta` report only -- says how the snapshot's library was
paired with this PR's library (`declared`, `loader_name`,
`loader_name_version`, `file_name`, `file_name_version`; the Action's
`delta-operand-match` output). `snapshot_sha` -- on a `resolved` record --
names the commit whose stored snapshot was used: `base_sha` itself, or,
under the Action's `delta-base-equivalent-paths`, the nearest first-parent
ancestor of `base_sha` with a snapshot under which no declared path differs
(the `delta-snapshot-sha` output; `null` for every other outcome). The delta report's own `verdict` describes this
PR's changes and never gates. Outcomes decided only after the gate ran --
`rerun_failed`, a failed base build (`base_build_failed`, `base_dump_failed`)
and the operand-identity refusals (`operand_unmatched`, `operand_ambiguous`,
`operand_map_invalid`, `operand_unreadable`) -- are never
recorded: no delta comparison runs then, the gate's block keeps the lookup's
outcome, and the PR comment states the final one.

The block is informational: it never changes `verdict`, `severity` or any exit
code, and it is absent when the run was given none. The Action passes it as
`--set report.delta_baseline=@FILE` (a JSON object with `comparison_role`,
`outcome`, `base_sha`, `branch`, `gate_verdict`); as with
`baseline_provenance`, the CLI checks the shape and the two roles' rules, not
the values, and refuses an unusable file with exit 64 before any analysis.
`compare --no-baseline` and a comparison of a stored BundleFacts document
refuse the key.

### `aggregate`'s own report shape

`abicheck aggregate -o json=-` is a **separate document**, not a
`compare`/`scan` report — it's versioned by its own
`aggregate_schema_version` and describes a fan-in over already-produced
reports rather than one comparison. Its five independent axes
(`compatibility`/`coverage`/`gate`/`contract_coverage`/`analysis_assurance`)
and the `profile_matrix`/`finding_matrix` reconciliation blocks are
documented, with a fully annotated example, in [Aggregate
Reports](aggregate-reports.md) rather than repeated here.

---

## Release HTML report

`compare OLD_DIR NEW_DIR -o html=release.html` (a directory or package
comparison) writes one standalone page rendered from the release JSON
document alone — the same data `-o json=...` writes — so it states nothing
the JSON does not, and asking for it never changes the verdict or the exit
code. It contains:

- the release verdict, exit code and its reasons, and the run outcome;
- one row per compared member (verdict, breaking, source breaks, risk,
  additions, quality) and the libraries found on one side only;
- the comparison scope: completeness, selection, the `scope.on_incomplete`
  policy, both inventories, and every unchecked, out-of-scope,
  inventory-proven removed and inventory-proven added member with its state
  and reason;
- release-level surface changes: every compared member's additions,
  removals and modifications (the single-pair report's grouping, each entry
  naming its library), the aggregate counts, and each library present on one
  side only with its state. A library is shown as `removed` or `added` only
  when the inventory proves it; any other one-sided library says why it is
  not (`unselected`, `expected_not_produced`, `failed`, `unproven`, or a
  support-promise `retired`/`introduced`). The same block is the release JSON's
  `surface_changes` (release schema 2.2) and `libraries[].surface_changes`
  carries each member's own block;
- a **dependency graph**: one box per member (status as text and colour:
  breaking, api break, compatible, no change, unchecked) plus one per needed
  library no member provides (external), and one arrow per recorded
  dependency entry (ELF `DT_NEEDED`, PE import and delay-load DLL names,
  Mach-O load-command install names). Layers follow dependency depth (a
  library that needs nothing recorded sits at the bottom). A dashed arrow
  was recorded on one side only. The same edges are listed in a plain table under the picture,
  and a graph of more than 60 libraries is capped with the omitted counts
  stated;
- release coherence findings (calls between members whose compatibility
  could not be confirmed) and run warnings.

The graph is drawn only from facts the report records: each member's
`libraries[].dependencies` block (release schema 2.4) carries, per side, the
container `format` (`elf`, `pe` or `macho`), the `soname` (ELF `DT_SONAME`,
Mach-O `LC_ID_DYLIB`) and the `needed` list read from that member's
snapshot. A side missing a fact family its snapshot predates names it in
`incomplete`. A member with no format metadata carries a `not_evaluated`
state: the page draws it without edges and says so, rather than reading it
as having no dependencies.

With `--follow-deps` (or `.abicheck.yml`'s `deps.follow`), each member also
carries its transitive walk as `old_dependency_info`/`new_dependency_info`
(release schema 2.6): the same keys and shape a single-pair `compare
--follow-deps` JSON report has. The Markdown release report adds a
"Dependency Analysis" section per member. A side with no walk has no key.

Every compared member also carries `change_counts` (release schema 2.7), and
the document carries a top-level `change_counts` too: the number of findings
per entity (`function`, `variable`, `type`, …) and operation (`removed`,
`modified`, `added`), as `{"unit": "findings", "counted": N, "rows": [...]}`.
A member's block counts its findings before any `output.view` `show=` filter,
leaving out findings the comparison did not introduce (`persistent`,
`resolved` and `not_evaluated` hygiene findings); that is the same set the
member's own single-pair PR comment counts. The
top-level block adds the members' blocks and every `bundle_findings` and
`matrix_findings` entry. The PR comment's "What changed" table reads it, and
counts a declaration that several members report from one shared header once.

The single-pair HTML report gains a **Surface changes** section with the
same additions/removals/modifications grouping as Markdown and the same
per-group cap (12 entries, omitted count stated).

## Release recommendation

Translates the verdict into the maintainer's actual question — *what version do
I release, and do I need to bump the SONAME?* — as a recommended semantic-version
bump (`major`/`minor`/`patch`/`none`) plus a SONAME action. Unconditional in
`json`, `markdown`, and `review` (CLI cleanup phase two, PR 1 removed the
`--recommend` opt-in flag that used to gate it): JSON always carries it under
`release_recommendation`, and Markdown/`review` always render it as a
section — no flag needed. `html` renders only the versioning-policy verdict
described below, and `sarif`/`junit` intentionally omit it — neither
format has a natural slot for a release verdict.

```bash
abicheck compare old.so new.so -H include/
```

The recommendation is **policy-aware** (it honours `--policy` and
`--policy`):

| Verdict | Bump | SONAME |
|---------|------|--------|
| `NO_CHANGE` | none | no bump needed |
| `BREAKING` | major | bump required (or `bump_missing`/`bump_performed` if abicheck observed the soname) |
| `API_BREAK` | major | no bump needed (binary stays loadable) |
| `COMPATIBLE_WITH_RISK` | minor/patch | no bump needed |
| `COMPATIBLE` (additions) | minor | no bump needed |
| `COMPATIBLE` (quality only) | patch | no bump needed |

In **JSON** output the recommendation is always present (no flag needed) under
the `release_recommendation` key, so CI and agents can gate on it — **check
`state` first**, before ever reading `version_bump`:

```bash
abicheck compare old.so new.so -H include/ -o json=- \
  | jq -r '.release_recommendation
      | if .state == "actionable" then
          "release: bump \(.version_bump), soname \(.soname_action)"
        elif .state == "review" then
          "needs human review: \(.rationale)"
        else
          "no confirmed evidence: \(.rationale)"
        end'
# release: bump major, soname bump_required
```

The `elif`/`else` branches never read `.version_bump` — for `"review"` it's
still a real value but unconfirmed against binary evidence, and for
`"unavailable"` it's `null` (schema 2.20+); either way the branch that treats
it as actionable is exactly the one this example skips.

`state` is one of `actionable` (act on `version_bump`/`soname_action`
directly), `review` (a source/API break was found but no binary evidence
confirms a SONAME action either way — `version_bump` is still a real value,
route to a human), or `unavailable` (abicheck had no binary evidence at all
to back a confident bump — **`version_bump` is `null`**, not a
plausible-looking string, so automation that reads `version_bump` without
checking `state` first can silently treat a real, unconfirmed break as "no
action needed" or crash on the unexpected `null`).

`possible_impact` is always a non-null string — the bump abicheck would
recommend if its evidence were sufficient to confirm one. It equals
`version_bump` when `state` is `actionable`; for `review`/`unavailable` it is
the machine-readable form of what `rationale` prose already says (e.g. sizing
a human-review queue), **not** a substitute for checking `state` before
acting — an automated release job must still gate on `version_bump`/`state`,
never on `possible_impact` alone. `rationale` always explains what abicheck
would still recommend even when `state` isn't `actionable`. See the
compare-report [JSON Schema](../reference/schemas/v1/compare_report.schema.json)'s
`release_recommendation` object for the full field contract.

`policy_acceptance` is filled in when the `--policy` file states a
`versioning:` block, and is `null` otherwise. It carries
`accepted`/`enforcement`/`promise`/`detail`: whether the release is
acceptable under the project's own versioning policy. It is entirely
separate from `version_bump`/`soname_action`/`state` and never changes them,
the verdict, the findings or the exit code. The Markdown report adds a
"Versioning policy" row to its release-recommendation table, the review
digest adds a "Versioning policy" line, and the HTML report shows a
"Versioning policy" card under the verdict.
[Rollout and Governance § Versioning policy](../learn/rollout-and-governance.md)
owns the policy model itself.

---

## SARIF Output

abicheck supports [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/) output for integration with GitHub Code Scanning and other SAST platforms.

### Usage

```bash
abicheck compare old.json new.json -o sarif=results.sarif
```

### GitHub Code Scanning integration

```yaml
# .github/workflows/abi-check.yml
name: ABI Check

on: [pull_request]

jobs:
  abi-check:
    runs-on: ubuntu-24.04
    permissions:
      security-events: write  # required by the upload-sarif step below
      contents: read
    defaults:
      run:
        shell: bash -el {0}
    steps:
      - uses: actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10  # v6

      - uses: conda-incubator/setup-miniconda@fc2d68f6413eb2d87b895e92f8584b5b94a10167  # v3
        with:
          activate-environment: abicheck

      - name: Install abicheck
        run: |
          # Avoid Ubuntu's Clang-17 CastXML build; conda-forge supplies a
          # compatible toolchain. The abicheck Action uses a checksum-pinned
          # official Superbuild instead.
          conda install -y -c conda-forge castxml
          pip install abicheck

      - name: Dump ABI (baseline)
        run: |
          abicheck dump lib/libfoo.so.1 -H include/foo.h \
            --label ${{ github.base_ref }} -o old.json

      - name: Dump ABI (PR)
        run: |
          abicheck dump lib/libfoo.so.2 -H include/foo.h \
            --label ${{ github.head_ref }} -o new.json

      - name: Compare ABI
        run: |
          abicheck compare old.json new.json -o sarif=abi.sarif
        continue-on-error: true

      - name: Upload SARIF
        uses: github/codeql-action/upload-sarif@7188fc363630916deb702c7fdcf4e481b751f97a  # v4
        with:
          sarif_file: abi.sarif
```

!!! warning "Pin every action in this job to a commit SHA"
    This job grants `security-events: write` for the upload-sarif step, so
    every `uses:` here runs with that permission's token — a repointed or
    compromised mutable tag (`@v4`, `@v3`) would run with it too. Pin to a
    full commit SHA, keeping the release tag in a trailing comment for
    auditability (as above). See [Versioning](github-action.md#versioning).

### Severity mapping

| ABI Change | SARIF Level |
|-----------|-------------|
| Function/variable removed | `error` |
| Type size/layout changed | `error` |
| Return/parameter type changed | `error` |
| Function/variable added | `warning` |

### SARIF document structure

```json
{
  "$schema": "https://raw.githubusercontent.com/.../sarif-schema-2.1.0.json",
  "version": "2.1.0",
  "runs": [{
    "tool": { "driver": { "name": "abicheck", "rules": [...] } },
    "results": [{
      "ruleId": "func_removed",
      "level": "error",
      "message": { "text": "Function foo() removed" },
      "locations": [{
        "physicalLocation": { "artifactLocation": { "uri": "libfoo.so.1" } },
        "logicalLocations": [{ "name": "_Z3foov" }]
      }],
      "properties": {
        "caused_by_type": null,
        "caused_count": 0
      }
    }]
  }]
}
```

A directory or package `compare` writes one run per library, plus one per
source of findings that belong to no single library (cross-library,
build-matrix, release public surface). Each result's
`properties.releaseMember` names the library, or `<bundle>`,
`<build-config matrix>` or `<release public surface>`.

### Suppressed findings

A `--suppress`-silenced finding still appears in SARIF `results` — dropping
it would leave zero trace of what was withheld — but is marked via the
standard SARIF `suppressions` property (spec §3.27.24) instead of the plain
result levels used above, so a conformant consumer (GitHub Code Scanning
included) knows to keep it out of the default active-alerts view while still
recording it:

```json
{
  "ruleId": "func_removed",
  "level": "error",
  "message": { "text": "Function foo() removed" },
  "suppressions": [
    { "kind": "external", "justification": "suppressed by --suppress rule: intentional" }
  ]
}
```

`properties.suppressedCount` at the run level still reports the total, for a
consumer that only wants the count.

---

## JUnit XML Output

abicheck can produce JUnit XML reports for CI systems that display test results
in their standard dashboards — GitLab CI, Jenkins, Azure DevOps, CircleCI, and
others.

### Usage

```bash
abicheck compare old.json new.json -o junit=results.xml
abicheck compare release-1.0/ release-2.0/ -o junit=abi-tests.xml
```

### How it works

ABI changes are mapped to JUnit test cases:

- Each **library** in a bundle `compare` (directory/package inputs) becomes a `<testsuite>`
- In a bundle `compare`, findings that belong to no single library get a
  `<testsuite>` of their own: `<bundle>` (cross-library), `<build-config matrix>`
  and `<release public surface>`
- Each **exported symbol or type** that was checked becomes a `<testcase>`
- **BREAKING** and **API_BREAK** changes produce `<failure>` elements
- **COMPATIBLE** changes (additions, no-change) are passing test cases
- **COMPATIBLE_WITH_RISK** changes pass by default (unless their per-kind
  severity is overridden to `"error"`)
- Unchanged symbols from the old library also appear as passing test cases,
  so the pass-rate is meaningful
- When a symbol has multiple breaking changes, the `<testcase>` contains
  multiple `<failure>` children (one per change)

### Severity mapping

| ABI Verdict | JUnit Outcome |
|-------------|---------------|
| BREAKING | `<failure type="BREAKING">` |
| API_BREAK | `<failure type="API_BREAK">` |
| COMPATIBLE_WITH_RISK (severity=warning) | Pass |
| COMPATIBLE | Pass |

### Classname groups

Test cases are grouped by `classname` for CI dashboards that support
hierarchical display:

| Element | classname |
|---------|-----------|
| Functions | `functions` |
| Variables | `variables` |
| Types (struct/class/union) | `types` |
| Enums | `enums` |
| ELF metadata (SONAME, etc.) | `metadata` |

### JUnit XML structure

```xml
<?xml version="1.0" encoding="UTF-8"?>
<testsuites name="abicheck" tests="47" failures="3" errors="0">
  <testsuite name="libfoo.so.1" tests="47" failures="3" errors="0">
    <!-- Passing: no ABI change detected -->
    <testcase name="_ZN3foo3barEv" classname="functions" />

    <!-- Failure: binary-incompatible change -->
    <testcase name="_ZN3foo3bazEi" classname="functions">
      <failure message="func_param_type_changed: parameter 1 type changed from int to long"
               type="BREAKING">
parameter 1 type changed from int to long
(int → long)
Source: include/foo.h:42
      </failure>
    </testcase>

    <!-- Failure: removed symbol -->
    <testcase name="_ZN3foo6legacyEv" classname="functions">
      <failure message="func_removed: Function foo::legacy() was removed"
               type="BREAKING">
Function foo::legacy() was removed
      </failure>
    </testcase>

    <!-- Passing: addition is compatible -->
    <testcase name="_ZN3foo9new_thingEv" classname="functions" />
  </testsuite>
</testsuites>
```

### CI integration examples

#### GitLab CI

```yaml
abi-check:
  script:
    - abicheck compare old.so new.so -H include/ -o junit=abi-results.xml || true
  artifacts:
    when: always
    reports:
      junit: abi-results.xml
```

#### Jenkins (JUnit plugin)

```groovy
stage('ABI Check') {
    steps {
        sh 'abicheck compare old.so new.so -H include/ -o junit=abi-results.xml'
    }
    post {
        always {
            junit 'abi-results.xml'
        }
    }
}
```

#### Azure DevOps

```yaml
- task: CmdLine@2
  inputs:
    script: |
      abicheck compare old.so new.so -H include/ -o junit=abi-results.xml
  continueOnError: true

- task: PublishTestResults@2
  inputs:
    testResultsFiles: 'abi-results.xml'
    testResultsFormat: 'JUnit'
```

---

## Evidence coverage and metrics (build/source pack)

A compare or scan that carries build/source evidence reports what each
layer covered, alongside the findings (moved here from
[Source & Build Data](../learn/build-source-data.md), which keeps the
narrative).

Every compare run that involves a pack prints an **evidence-coverage table** so
you can tell which findings are artifact-proven vs. build-context-only:

```text
Evidence coverage:
  L0 binary metadata         present, high confidence
  L1 debug info              present, high confidence: DWARF
  L2 public header AST       present, high confidence: header-scoped
  L3 build context           present, high confidence: cmake+ninja, 142 compile units, 1 target
  L4 source ABI replay       present, high confidence: clang extractor, scope=target, parsed 142/142 TUs
  L5 source graph summary    not_collected
```

The same rows are emitted as a structured `layer_coverage` array in the
`-o json=...` report (schema `report_schema_version` 2.0+; the key was
`evidence_coverage` in 1.x), so machine consumers can key off layer status
and confidence.

### Evidence metrics (timing & finding split)

Alongside the coverage table, a pack-aware compare prints an **evidence-metrics
summary** so CI can tune which evidence mode to run by cost and
signal:

```text
Evidence metrics:
  collection time            0.0142s
  findings                   artifact-backed=3, source-only=0, build-context-drift=1
```

The same numbers are emitted as a structured `evidence_metrics` object in the
`-o json=...` report (schema `report_schema_version` 2.1+), keyed by the D9
metric names:

```json
"evidence_metrics": {
  "extractor.duration_seconds": 0.0142,
  "coverage.build_context.present": true,
  "coverage.source_abi.mode": "not_collected",
  "coverage.graph.mode": "not_collected",
  "findings.artifact_backed.count": 3,
  "findings.source_only.count": 0,
  "findings.build_context_drift.count": 1,
  "findings.evidence_required_missing.count": 0,
  "findings.demoted_by_surface.count": 0,
  "findings.suppressed_with_reason.count": 0
}
```

`artifact-backed` findings are proven by the binary/debug/header tiers (L0–L2);
`source-only` and `build-context-drift` come from the optional L3–L5 layers and
never override an artifact-backed verdict. Both blocks are additive and present
only when build-info/source facts were involved in the compare.

### Blind spots (`knowledge`)

Some compatibility causes are known from real compiler runs: `-fpack-struct`
shrinks records, `-fshort-enums` narrows enums, and so on. abicheck ships
those causes as a witnessed knowledge pack. When a cause needs evidence the
comparison did not have, the JSON report lists it under `knowledge.blind_spots`
(schema 7.13), and the Markdown report adds a **Blind spots** table:

```json
"knowledge": {
  "pack_digest": "025ffcc1b5f650d8",
  "evidence": ["B", "H"],
  "blind_spots": [
    {
      "rule": "layout.fshort-enums.enum-width",
      "predicts": ["ENUM_UNDERLYING_SIZE_CHANGED", "TYPE_SIZE_CHANGED"],
      "observable_at": ["{B,D}"],
      "missing": ["D"]
    }
  ]
}
```

`evidence` uses the atoms `B` (binary), `D` (debug info), `H` (public headers),
`BD` (build data), `S` (sources) and `G` (source graph). An atom counts as
present when either side carried it. `missing` is the smallest set of atoms
that would let the run observe the cause. A blind spot is not a finding: it
never changes the verdict or the exit code, and a clean result says nothing
about the causes it lists. The key is absent when nothing is blind, for
example when both sides carry DWARF, and on a comparison with no binary on
either side, where binary-level causes are out of scope rather than blind.

### Predictions vs observations (`knowledge.predictions`)

When a comparison records a change to a flag the pack knows, for example
`-fpack-struct` added, the report says which findings that change should
cause and whether this comparison shows them (schema 7.14). The flag change
is read from build data (each `build_changes` entry names the build option)
or from the compiler switches the binaries' DWARF `DW_AT_producer` strings
record, which gcc writes by default with `-g` (the entry's `option` is
`DW_AT_producer` and `old`/`new` are the matching switches, `null` when
absent). So a plain binary-plus-DWARF comparison gets predictions too. The Markdown report adds a **Predictions vs
observations** table.

```json
"predictions": [
  {
    "rule": "layout.fshort-enums.enum-width",
    "flag": "-fshort-enums",
    "build_changes": [{"option": "enum_size", "old": "int", "new": "short"}],
    "predicted": [
      {"kind": "ENUM_UNDERLYING_SIZE_CHANGED", "outcome": "unobservable_here", "missing": ["D"]},
      {"kind": "TYPE_SIZE_CHANGED", "outcome": "unobservable_here", "missing": ["D"]}
    ],
    "toolchain_scope": "unknown"
  }
]
```

`toolchain_scope` says how far the rule's witnesses reach for the run's
compiler: `witnessed` (a witnessed version), `extrapolated` (declared for
that compiler, but not run on that version) or `unknown` (the comparison
does not know which compiler built the library). The Markdown table labels
the last two next to the rule. A rule that does not cover the run's compiler
gives no entry. The run's compiler is the one the new library records in its
DWARF producer or `.comment`.

Each predicted kind gets one outcome:

- `confirmed`: the comparison recorded a finding of that kind, or one the
  catalog relates to it (`STRUCT_SIZE_CHANGED` from header evidence is the same
  fact as `TYPE_SIZE_CHANGED`).
- `not_observed`: the comparison could see that kind and recorded none. The
  flag changes only the types it affects, such as records with padding or
  enums without a fixed underlying type, so this does not contradict the
  rule: no affected type surfaced.
- `unobservable_here`: no evidence the comparison had can show that kind;
  `missing` names what to add. abicheck expected a change it cannot see, and
  does not claim that the change is absent.

A build-flag finding triggers its prediction even when a policy suppressed
it. Predictions never add, remove or reclassify a finding and never change the
verdict or the exit code. When the section holds only predictions,
`blind_spots` is an empty list.

### Probable causes (`knowledge.probable_causes`)

When recorded findings match the pattern of a cause that abiforge witnessed
on real compilers, the `knowledge` object lists that cause (schema 7.15). The
Markdown report adds a **Probable causes** section above the predictions.

```json
"probable_causes": [
  {
    "rule": "cxx.glibcxx-dual-abi.remangle",
    "findings": [
      {"kind": "GLIBCXX_DUAL_ABI_CHANGED", "symbol": "<glibcxx-dual-abi>"},
      {"kind": "FUNC_REMOVED", "symbol": "_ZN3lib4makeB5cxx11Ev"},
      {"kind": "FUNC_ADDED", "symbol": "_ZN3lib4makeEv"}
    ],
    "consumer_outcome": "link_failure",
    "remedy": "Build every release with the same _GLIBCXX_USE_CXX11_ABI value; consumers must match it.",
    "toolchain_scope": "unknown"
  }
]
```

Two causes are known. `cxx.glibcxx-dual-abi.remangle` explains a libstdc++
dual-ABI flip: the re-mangled exports, their added twins and the `cxx11` tag
changes. `symbols.default-visibility-hidden.unexported` explains several
declared functions or variables losing their export in one release
(`FUNC_VISIBILITY_CHANGED`/`VAR_VISIBILITY_CHANGED`, at least two symbols):
the new build compiled them hidden, by `-fvisibility=hidden` without an export
macro on them or an export macro left undefined. One hidden function is an
ordinary deliberate change and is not attributed.

`findings` lists the explained findings, the anchor finding first, whatever
their disposition. `consumer_outcome` is what the witness showed for
consumers built against the old release. `toolchain_scope` is as for
predictions. A cause never adds, removes or reclassifies a finding and never
changes the verdict or the exit code.

### What is being checked — and what is not, and why

Right below the coverage table, every pack-aware compare prints a **capability
report** that translates the available evidence into the concrete *check
categories* it enables — and, for each disabled category, the precise reason.
This makes the cumulative picture explicit as you add inputs (binary → +debug
info → +headers → +build data → +sources):

```text
Checks enabled for this scan (and why others are not):
  [on]  Symbol presence & linkage (added/removed/SONAME) — from the binary's dynamic symbol table
  [on]  Type layout, members, vtables, signatures — from DWARF/PDB debug info
  [on]  API decls absent from the symbol table; public-surface scoping — from the public header AST
  [on]  Build-flag & toolchain drift (visibility, std, ABI flags) — from build-system data
  [off] Macros, default args, inline/template/constexpr bodies — no sources/clang: source-only API changes are not detected
  [off] Impact / call / reachability graph — no graph evidence: cross-symbol impact is not analyzed
```

Each category is gated on exactly one evidence layer, so a `[off]` line tells you
exactly which input (or tool) to add to enable it — e.g. installing clang and
passing `--sources` (L4 source-ABI replay) turns on the macro / default-argument / inline-body /
template-body / constexpr checks.

### Header parse context

`header_parse_context_drift` fires when the new side carries a public-header AST
that was **not** parsed with the build's ABI-relevant flags. To avoid this,
dump the snapshot with the build's compile database — `abicheck dump … --build-info build/`
records `parsed_with_build_context` on the snapshot, and a later `compare`
honors it and suppresses the drift finding.
