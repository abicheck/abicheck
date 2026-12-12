---
doc_type: how-to
audience:
  - ci-owner
  - library-maintainer
level: intermediate
summarizes:
  - contract-relevance-and-coverage
depends_on:
  - abicheck/frontends/cli/options/contract.py
  - abicheck/contract_pipeline.py
  - abicheck/pack_application.py
lifecycle: active
generated: false
---

# Contract Evaluation

Practical guide to turning on contract-aware gating. For the mental model
(what a "contract" is, the three modes, why this can't hide a break), see
[Contract-Aware Compatibility](../learn/contract-aware-compatibility.md).
For the exact field vocabulary and precedence, see [Compatibility
Evaluation Config](../reference/compatibility-evaluation-config.md).

## Turning it on

```bash
abicheck compare old.so new.so -H include/ \
  --contract public   # or: exports | all
```

Naming a domain is the whole request: `--contract` both turns the evaluator
on and says which evidence it judges against. Omit the flag and nothing about
the run changes.

There used to be a separate `--contract-evaluation` switch, with `--contract`
merely selecting a domain for it. That left two ways to ask for one thing, so
the switch is gone. Its domain-less form — evaluate, but let the domain be
chosen by the project's `.abicheck.yml` (`scope.public`; `public` when unset)
— is now `--contract auto`:

```bash
abicheck compare old.so new.so -H include/ --contract auto
```

Use `auto` when the domain is a project-level decision you have already
recorded elsewhere, and a named domain when this run is asking a specific
question.

A stored-baseline `compare` accepts the same flag, with the same meaning:

```bash
abicheck compare baseline.json build/libfoo.so \
  --contract exports
```

## Reading the result

```bash
abicheck compare old.so new.so -H include/ \
  --contract public -o json=report.json
```

Two things to check in the JSON:

- Per finding: `contract_relevance`, `compatibility_evaluation_status`,
  `compatibility_decision` (`null` for anything `NOT_EVALUATED`).
- Run level: `contract_coverage_failures` (a list, empty when evidence was
  complete) and `contract_coverage_exit_contribution` (`0`/`1`).

Markdown/text output includes a `"Not evaluated (contract)"` count in the
headline summary, and SARIF annotates an excluded finding with a
`contractRelevance` property (severity `note`, not `error`) rather than
dropping it.

Under `--contract public`, a changed enumerator declared by a dependency
requires a public ABI path or a commitment such as `scope.public_symbols`.
The report records baseline paths through fields in public types, exported
function signatures, or public inline functions that pass the enumerator
to an exported function. When the evidence cannot establish a baseline
path or an explicit commitment, the finding reads
`UNKNOWN_UNRESOLVED` with `gate_contribution: 0`. The coverage ledger records
the remaining uncertainty.

## Accepting incomplete evidence deliberately

If a domain's evidence is *known* to be incomplete for some legs of your
matrix (e.g. one lane never gets header input), accept that explicitly
rather than leaving CI red or turning the feature off:

```yaml
# packs/accept-unresolved.yml
id: accept_unresolved
version: 1
kind: contract
assignments:
  contract.unresolved: warn
```

```bash
abicheck compare old.so new.so -H include/ \
  --contract exports \
  --pack packs/accept-unresolved.yml
```

The same setting without a pack file is `.abicheck.yml`'s
`contract: {unresolved: warn}`, applied only when that config is named with
`--config` (see [the config file reference](../reference/config-file.md)).

This zeroes the contract-coverage exit contribution *only* — the failures
stay listed in `contract_coverage_failures`, and it changes nothing about
per-finding compatibility decisions. `contract.unresolved` requires
`--contract`; setting it in a pack without the flag is a usage
error naming the field and the reason.

## Consumer/entrypoint evidence outranks header/export inference

`compare --used-by APP` or `consumers.required_symbols` layered on top of
`--contract` promotes a finding to `IN_CONTRACT` whenever it
matches the app's actual imports or the plugin host's required entrypoints
— stronger evidence than anything a header/export scan alone can infer:

```bash
abicheck compare old.so new.so --used-by ./myapp \
  --contract public
```

This promotion only ever raises a finding toward `IN_CONTRACT` — it never
demotes one, and it recomputes the scoped verdict/gate afterward if it
changed anything. See [Application Compatibility → Why does this consumer
depend on the changed
declaration?](appcompat.md#why-does-this-consumer-depend-on-the-changed-declaration)
for the deeper "why", not just "whether."

## CI recipe: gate only the declared contract, don't hide the rest

```yaml
- name: ABI contract gate
  run: |
    abicheck compare baseline.json build/libfoo.so \
      -H include/ \
      --contract public \
      --pack packs/accept-unresolved.yml \
      --set severity.preset=default \
      -o json=report.json
```

Read `report.json`'s `verdict` for the gated compatibility result and
`contract_coverage_exit_contribution` separately if your pipeline needs to
distinguish "a real break" from "we couldn't prove enough" in its own
messaging — the process exit code already folds both, but a human-facing
summary usually wants to say which one fired.

## Common mistakes

- **Expecting the Python API to infer evaluation from the mode.** The CLI
  does — naming a domain is the whole request. `CompareRequest.contract` takes
  the same values as the CLI, `auto` included, so pass `contract="auto"` (or
  omit it) to leave the domain unstated.
- **Passing `--contract` to `scan` without `--against`.** There is no
  comparison to evaluate, so it is a usage error (exit `64`) rather than a
  silently ignored flag.
- **Suppressing to fix a coverage gap.** `--suppress` cannot reach a
  `CoverageFailure` — give the evaluator the missing evidence (headers,
  build info) or accept the gap explicitly with `contract.unresolved: warn`.
- **Reading `compatibility_decision: null` as "compatible."** It means
  policy never scored the finding — check `contract_relevance` for why.
- **Assuming `exports` mode never benefits from headers.** It does — roots
  come from the export table alone, but the closure that resolves from
  those roots still needs declaration data. See [Contract-Aware
  Compatibility → Three contract
  modes](../learn/contract-aware-compatibility.md#three-contract-modes) for
  the full explanation.

## See also

- [Contract-Aware Compatibility](../learn/contract-aware-compatibility.md) — the mental model
- [Compatibility Evaluation Config](../reference/compatibility-evaluation-config.md) — field reference
- [CI Gating](ci-gating.md) — the full pipeline this stage is one part of
- [Exit Codes](../reference/exit-codes.md) — the exhaustive exit-code contract
- [Aggregate Reports](aggregate-reports.md) — the `contract_coverage` axis at the multi-target level
