# ADR-049: Contract Relevance and Compatibility Configuration

**Date:** 2026-07-21
**Status:** Accepted (2026-07-26) — Phases 0–7 implemented. Phase 7's
default flip landed 2026-10-05: contract evaluation runs on every
comparison; with no `--contract` (or `auto`, with no `scope.public` legacy
alias) the domain is evidence-adaptive — `public` when header evidence
closes on every compared side, else `exports` when the export table does,
else `all` (`abicheck/policy/contract_default_mode.py`). The default never
drops what it cannot place: header silence falls back to the observed export
table, and a finding still `UNKNOWN_UNRESOLVED` is scored as `all` scores it,
so less evidence narrows a conclusion but never turns an observed change into
`NO_CHANGE` (see Revision history, 2026-10-07). Phase 0's vocabulary (`abicheck/contract_relevance_types.py`)
and Phase 1's typed config, precedence resolver, pack manifests, and
per-field front-end wiring (`abicheck/compatibility_evaluation_config.py`,
`abicheck/compatibility_evaluation_resolver.py`,
`abicheck/compatibility_evaluation_packs.py`,
`abicheck/compatibility_evaluation_wiring.py`,
`abicheck/compatibility_evaluation_frontend.py`) are in place.
Phase 2's identity primitive (`abicheck/finding_identity.py`) is fully
wired — `diff_filtering.py`'s cross-detector dedup key resolves through
`resolve_change_identity`, and `diff_symbols.py`'s own old/new function and
variable matching joins through `SymbolIdentityIndex`. Phase 3's evaluator
(`abicheck/contract_evaluation.py`) is stamped onto findings under
`compare --contract` (the standalone `--contract-evaluation` switch was
later removed — naming a domain, including `auto`, is now itself the
request; see `cli_options.resolve_contract_evaluation`), in all three
domains — `exports` gained its evidence provider
(`abicheck/export_surface.py`), so it no longer raises. Phase 4 persists
the evidence ledger and contract context and replays/re-evaluates from it
(`abicheck/contract_evidence_collect.py`, `contract_context.py`,
`contract_replay.py`); Phase 5 routes the `compare` CLI through one
resolved config (`abicheck/cli_compare_receipt.py`; the MCP `abi_compare`
tool this phase originally also routed, and `mcp_compare_receipt.py`, no
longer exist — the MCP server was retired, see
[ADR-021](021-mcp-security-model.md)), adds the unsuppressible coverage
ledger (`contract_coverage_ledger.py`) and applies `--pack` manifests
(`pack_application.py`); Phase 6 selects the evidence domain
(`compare --contract public|exports|all`). Phase 7's coverage-exit slice
landed (`abicheck/contract_coverage_exit.py`), **and (2026-09-02) the
contract decision is now authoritative, not shadow, when `--contract` is
given**: `abicheck/contract_pipeline.py`'s `ContractEvaluationStage` runs
*before* `checker._compute_verdict_for`, so a finding labelled
`PROVEN_OUT_OF_CONTRACT` is excluded from scoring rather than merely
annotated after the fact — every call site that computes or recomputes a
verdict routes through the same stage, including the surface-metric and
pattern-verdict follow-on passes that append findings after the first one
(ADR-068 D4/Phase 5 later removed the `--surface-metrics`/`--pattern-verdicts`
flags and made both computations unconditional; the passes themselves, and
their need to re-classify, are unchanged). `aggregate` already folds the
coverage ledger into its own exit axis
(`workflows/aggregate/fold.py`'s `contract_coverage_exit`). **Still
open:** flipping `--contract` (a resolved contract mode) on by default for
every run — see `docs/contribute/plans/public-contract-default.md`'s
"Work breakdown" for per-phase detail. The CLI passes
`contract_evaluation=True` on every run (`resolve_contract_evaluation`
always returns `True`, `abicheck/frontends/cli/options/contract.py`); the
Tier-1 core `checker.compare()` keeps its `False` default, unchanged from
before Phase 7, so a direct caller opts in explicitly.
**Verified:** main@21428eff on 2026-09-12

Re-read against the code at that commit, claim by claim. Every module this
paragraph names exists (`contract_relevance_types.py`, the five
`compatibility_evaluation_*.py`, `finding_identity.py`,
`contract_evaluation.py`, `export_surface.py`,
`contract_evidence_collect.py`, `contract_context.py`,
`contract_replay.py`, `cli_compare_receipt.py`,
`contract_coverage_ledger.py`, `pack_application.py`,
`contract_coverage_exit.py`, `contract_pipeline.py`); `mcp_compare_receipt.py`
is gone, as claimed. Phase 2's wiring holds — `diff_filtering.py` resolves
through `resolve_change_identity` and `diff_symbols.py` joins through
`SymbolIdentityIndex`. The standalone `--contract-evaluation` switch is
absent from the CLI and `cli_options.resolve_contract_evaluation` still
resolves (re-exported from `frontends/cli/options/contract.py`, where the
implementation now lives). `workflows/aggregate/fold.py` still exposes
`contract_coverage_exit`. The "Still open" claim holds: `--contract` remains
opt-in, and `compare --help` still documents the without-`--contract` case as
unchanged. One drift was found and corrected in the paragraph above rather
than certified: it named `--surface-metrics`/`--pattern-verdicts`, two flags
ADR-068 D4/Phase 5 removed.

**Recording the sha correctly is the recurring defect here — this is the
third receipt and the first two both got it wrong.** `12a5c927` and then
`3930cfce` each named a commit on the branch that added the receipt, which
stops being reachable from `origin/main` once that branch merges, turning a
required job permanently red on `main`. Record the `origin/main` commit whose
tree you actually read, never a branch-local one; `git merge-base
--is-ancestor <sha> origin/main` before committing is the whole check.
**Decision maker:** napetrov

## Context

A detector fact and a release promise are not the same thing. Today the built-in
`strict_abi`, `sdk_vendor`, and `plugin_abi` policies map `ChangeKind` to a
compatibility verdict. They cannot decide whether the entity named by a finding
belongs to the contract promised to consumers. In particular,
`func_removed_elf_only` remains a real binary removal under every compatibility
policy. Changing its policy severity cannot distinguish a public removal from a
proven implementation-only export.

The current L0 reconciliation path also performs an unscoped symbols-only
comparison and injects removals from its breaking bucket after public-header
scoping. That preserves the detector fact needed by case97, but makes every
exported removal block, including the pvxs private-export shape.

This ADR separates the questions in this order:

```text
detector fact
→ contract relevance
→ compatibility decision
→ gate decision
```

It extends, and does not collapse, these existing decisions:

- ADR-010: compatibility policies map kinds to `Verdict`;
- ADR-013: explicit change suppressions are auditable;
- ADR-024: public-surface evidence and traceability;
- ADR-040: execution bundles are run profiles;
- ADR-042: `CompatibilityDecision` and `GateDecision` are independent;
- ADR-048: matching must use canonical, ambiguity-safe entity identity.

The decision is specification-only. The implementation and rollout are tracked
in [the public-contract plan](../plans/public-contract-default.md).

## Decision

### D1. Contract relevance is an independent machine axis

Every normalized finding is classified before compatibility policy is applied:

```text
ContractRelevance := IN_CONTRACT
                   | PROVEN_OUT_OF_CONTRACT
                   | UNKNOWN_UNPROVEN
                   | UNKNOWN_UNRESOLVED
                   | NOT_APPLICABLE
```

| Value | Meaning | Default gate treatment |
|---|---|---|
| `IN_CONTRACT` | Authoritative evidence ties the entity to the declared consumer contract. | Apply compatibility policy, suppressions, and gate severity. |
| `PROVEN_OUT_OF_CONTRACT` | Authoritative evidence proves the entity is outside the declared contract, and no stronger in-contract evidence contradicts it. | Keep in the audit ledger; do not gate. |
| `UNKNOWN_UNPROVEN` | A closed, declared evidence domain was searched completely, but no commitment or authoritative exclusion was found. | Keep in the unresolved audit ledger; contributes exit 0. |
| `UNKNOWN_UNRESOLVED` | Required evidence is missing, failed, stale, partial, contradictory, or cannot be joined reliably. | Keep in the unresolved ledger; `analysis_status=NOT_CHECKABLE`, exit contribution 1 by default. |
| `NOT_APPLICABLE` | The finding is not entity-surface scoped, for example SONAME, loader, architecture, deployment, or security state. | Continue through compatibility and gate policy without contract filtering. |

`PROVEN_OUT_OF_CONTRACT` deliberately replaces the machine value `PRIVATE`.
The tool proves only that an entity is outside the **declared** contract; it
cannot prove that no unknown consumer calls an accidental export through
`dlsym`. UI prose may say “private under the declared contract.”

Contract classification never rewrites `ChangeKind` and never deletes a
detector fact. Compatibility policy computes its decision over applicable
in-contract findings; the later gate independently decides what blocks.
Contract assurance is a separate result:

```text
ContractAssurance := complete | partial | unavailable
AnalysisStatus     := CHECKABLE | NOT_CHECKABLE
CompatibilityEvaluationStatus := EVALUATED | NOT_EVALUATED
```

`compatibility_decision` contains the existing `Verdict` when
`compatibility_evaluation_status=EVALUATED`. It is JSON `null` when the status
is `NOT_EVALUATED`; this is not a new compatibility verdict. `IN_CONTRACT` and
`NOT_APPLICABLE` findings are evaluated. `PROVEN_OUT_OF_CONTRACT`,
`UNKNOWN_UNPROVEN`, and `UNKNOWN_UNRESOLVED` findings are not evaluated by
compatibility policy and have no change-gate contribution. Their canonical
per-finding report shape includes:

```json
{
  "contract_relevance": "UNKNOWN_UNRESOLVED",
  "compatibility_evaluation_status": "NOT_EVALUATED",
  "compatibility_decision": null,
  "gate_contribution": 0
}
```

The unresolved coverage ledger still contributes its independent exit `1`
where required; it does not rewrite `gate_contribution` or the null decision.

Contract relevance and compatibility do not determine the command exit directly.
The configured gate computes its own `0/1/2/4` contribution, while incomplete
required contract coverage contributes an orthogonal `1`; command aggregation
folds those contributions using the existing command-specific rules. Thus a
`COMPATIBLE` addition may block and a `BREAKING` finding may be demoted to exit
`0`. Only legacy mode without a gate block falls back to verdict-to-exit
mapping. Uncertainty itself never becomes an ABI break.

### D2. There are exactly three contract modes

```text
ContractMode := public | exports | all
```

#### `public`

Its evidence domain is the selected declared-public providers: exact manifests,
package symbol metadata, required symbols, real consumer imports, public
declarations, and roots selected by explicit overlays. The evaluator computes
their ABI type closure from the observed raw type graph. Failures are required
only when their capability is needed to close this selected public domain;
those failures yield `UNKNOWN_UNRESOLVED`. Unrelated provider failures remain
advisory.

#### `exports`

Its evidence domain consists only of exported function/variable roots plus the
ABI closure computed from the observed raw type graph. Complete export-root and
type-graph extraction are required. Public-header, manifest, consumer, and
other surface-provider failures are unrelated and advisory. Unreachable
private types remain outside the export domain.

#### `all`

Its domain is the normalized detector-fact set itself. Every detector finding
is gate-eligible and no public-surface/export-root evidence is required for
contract relevance. Surface-provider failures are advisory (while failures
needed to produce detector facts retain their normal detector-coverage
semantics). This is the forensic/debugging mode and the exact semantic
replacement for legacy unscoped behavior.

The mode-to-relevance mapping is normative:

| Mode | Entity finding inside selected roots/closure | Entity finding outside selected roots/closure | Incomplete required domain evidence | Non-entity finding |
|---|---|---|---|---|
| `public` | `IN_CONTRACT` | `PROVEN_OUT_OF_CONTRACT` only with complete authoritative exclusion; otherwise `UNKNOWN_UNPROVEN` after complete search | `UNKNOWN_UNRESOLVED` | `NOT_APPLICABLE` |
| `exports` | `IN_CONTRACT` | `PROVEN_OUT_OF_CONTRACT` only after complete export-root/type-graph traversal proves it unreachable | `UNKNOWN_UNRESOLVED` | `NOT_APPLICABLE` |
| `all` | `IN_CONTRACT`, including an identity-ambiguous normalized entity finding | Not possible: every normalized entity finding is in the selected domain | Contract-surface evidence is not required; detector-production coverage remains independent | `NOT_APPLICABLE` |

In `public` or `exports`, identity ambiguity that prevents root/closure
membership from being decided maps to `UNKNOWN_UNRESOLVED`, not exclusion. In
`all`, membership needs no evidence join: every entity finding that reached
normalization is `IN_CONTRACT`, while ambiguity remains detector-production
coverage. If ambiguity prevents normalization entirely, there is no entity
finding to classify and detector-production coverage reports the failure.

Legacy migration has deliberately asymmetric guarantees:

```text
--no-scope-public-headers  → contract=all     # exact alias
--scope-public-headers     → contract=public  # intentional stricter migration alias
```

The positive legacy flag did not have the new fail-closed provider-completeness
contract, so its `public` mapping is intentionally stricter rather than exact.
`--no-scope-public-headers` must never alias `exports`: the legacy option also
gates non-export, source/debug-only findings such as an unreachable private
type layout change. `contract=exports` is new semantics, not a compatibility
alias.

### D3. No hidden `public_contract` profile or preset

The future effective default is documented as three ordinary values:

```text
contract.mode       = public
policy.base         = strict_abi
contract.unresolved = not_checkable
```

`public_contract` is not a fourth mode, a compatibility policy, a profile, or
a persistent source layer. If a temporary rollout alias is needed before the
default flip, it must expand transparently to those fields, be reported as a
`run_recipe` source with its reference, and be removed after the migration
window. It must not be serialized as a semantic value.

The word **profile** is reserved for execution bundles. The existing
`--profile ci-gate|release-cut|quick` is therefore called a **run profile** in
documentation and configuration. A future CLI may introduce
`--run-profile`; if so, `--profile` remains a deprecated alias for one release
cycle. Run profiles select depth, report format, budget, and workflow defaults;
they do not create a hidden contract or compatibility axis.

Documented user recipes are transparent compositions, not engines or new
semantic enums. A report always expands a recipe field by field. Recommended
recipes include:

| Recipe | Expanded composition |
|---|---|
| `public-library` | `public` + `strict_abi` + `not_checkable` |
| `exported-library` | `exports` + `strict_abi` |
| `source-sdk` | `public` + `strict_abi` + required header/build matrix |
| `stable-plugin` | exact entrypoints/consumers + `strict_abi` + deployment gate pack |
| `co-built-plugin` | current-bundle contract + relaxed co-build policy + deployment gate pack |
| `ffi-boundary` | exact C/FFI roots + `strict_abi` + language/contract pack |
| `forensic` | `all` + `strict_abi` + full report |

### D4. Side authority is temporal

- Removal and modification of an existing obligation use old-side evidence.
- Addition and a new commitment use new-side evidence.
- New headers cannot retroactively hide an old public obligation.
- New public evidence cannot retroactively turn an old out-of-contract
  modification into a break; it may produce a separate new commitment.
- If the authoritative side is unresolved, evidence from the other side cannot
  manufacture confidence.

Explicit required symbols, exact manifests, and concrete consumer imports are
stronger than inferred header provenance. Authoritative in-contract evidence
wins over out-of-contract evidence. Unresolvable contradiction yields
`UNKNOWN_UNRESOLVED` rather than a guess.

### D5. Negative contract conclusions require provider-specific completeness

A successful parser invocation is not sufficient. The evaluator may emit
`UNKNOWN_UNPROVEN` only when all of the following hold for the affected entity
class and authoritative side. `PROVEN_OUT_OF_CONTRACT` has its own equally
strict completeness rule:

```text
closed_world_complete :=
    declared_domain_is_closed_and_enumerable
    AND every provider required for that domain completed
    AND requested_scope == searched_scope
    AND identity_coverage_is_complete
    AND required variant/configuration coverage completed
    AND no unresolved contradiction remains

out_of_contract_proof_complete :=
    identity_coverage_is_complete
    AND no authoritative in-contract evidence exists
    AND no unresolved contradiction remains
    AND (
        a terminal authoritative exclusion directly identifies the entity
        OR (
            positive out-of-contract provenance exists
            AND every selected provider capable of stronger-or-equal
                in-contract evidence completed for that entity/domain
        )
    )
```

A **terminal authoritative exclusion** is an exact declaration whose contract
semantics close membership for that entity. If a configured manifest, consumer,
required-symbol overlay, guarded declaration index, or other stronger/equal
provider can override the exclusion, that provider must complete before the
exclusion is terminal. Private-header provenance alone is never terminal while
such a provider is missing, failed, stale, partial, or identity-ambiguous.

Each provider publishes a completeness contract. The persisted ledger has at
least:

```text
EvidenceSearchRecord :=
  id + provider + side + entity_class + entity_scope
  + domain_kind + domain_identity
  + requested_scope + searched_scope
  + status + completeness + identity_coverage
  + configuration_coverage
  + reason_code + input_identity

status       := available | unavailable | failed | unsupported | stale
completeness := complete | partial | not_started
```

Examples:

- An exact manifest or exact export map has a closed, enumerable name domain;
  complete parsing can prove “searched, no commitment.”
- Public headers with conditional declarations require a guarded/token
  declaration index (or another declared equivalent) for the relevant language
  domain. If conditional declarations are possible and that provider is
  unavailable, active-AST success is only `partial`.
- Generated headers are complete only when generation is known to have run and
  their identities are included in the requested and searched scopes.
- If declarations vary by compile configuration, the project must declare the
  configuration set; all required variants must complete.
- A provider configured as optional may enrich facts, but it cannot be optional
  if its capability is necessary to close the declared domain. Requiredness is
  capability- and domain-specific, not a global provider label.
- Ambiguous symbol/type identity makes `identity_coverage` partial for affected
  entities.

A complete required search with no commitment gives `UNKNOWN_UNPROVEN`. Any
missing condition gives `UNKNOWN_UNRESOLVED`. This preserves case97: an active
AST that omits a macro-conditioned public declaration cannot produce a green
unknown when guarded-declaration coverage was required but missing.

Likewise, `PROVEN_OUT_OF_CONTRACT` is legal only after
`out_of_contract_proof_complete`. Positive private/system provenance plus an
unavailable public manifest or consumer provider yields `UNKNOWN_UNRESOLVED`,
not a non-gating result. A complete search with neither commitment nor complete
exclusion remains `UNKNOWN_UNPROVEN`.

### D6. Snapshots separate observed facts from evaluation context

Snapshots persist two independent, versioned blocks:

```yaml
contract_evidence:
  schema_version: 1
  identity_algorithm_version: 1
  providers:
    - provider: public_header
      observed_status: available
      domain_kind: public_headers
      requested_scope: [include/]
      searched_scope: [include/]
      input_identity: {sha256: "..."}
      declarations: []
      manifests: []
      type_graph:
        nodes: []
        edges: []
      completeness: complete

evaluation_context:
  schema_version: 1
  evaluator_version: 1
  identity_algorithm_version: 1
  resolved_config:
    contract: {mode: public, unresolved: not_checkable, overlays: []}
    evidence:
      providers:
        - capability: active_ast
          required: true
          implementation: {id: clang_ast, version: 1, sha256: "..."}
        - capability: guarded_declaration_index
          required: true
          implementation: {id: guarded_index, version: 1, sha256: "..."}
      variants: {items: [], sha256: "..."}
    surface:
      explicit_scope: {items: [], sha256: "..."}
      hints: {internal_namespaces: []}
    assurance: {require_evidence: true}
    policy:
      base: {id: strict_abi, version: 1, sha256: "..."}
      packs: []
      overrides: {}
    gate:
      exit_code_scheme: severity
      preset: {id: default, version: 1, sha256: "..."}
      packs: []
      severity_overrides: {}
    suppressions: {rules: [], sha256: "..."}
  field_provenance:
    contract.mode:
      layer: run_recipe
      reference: public-library
      selected_by: [{layer: explicit_cli, option: --recipe}]
    policy.base:
      layer: run_recipe
      reference: public-library
      selected_by: [{layer: explicit_cli, option: --recipe}]
    gate.exit_code_scheme:
      layer: project_config
      reference: .abicheck.yml
      selected_by: [{layer: project_config, path: .abicheck.yml}]

decision_receipt:
  evaluated_contract_roots: []
  evaluated_type_closure: []
  relevance_by_finding: {}
```

`contract_evidence` contains policy-independent observations and provider
coverage. Type observations are persisted as raw nodes and edges; a mode- and
root-dependent `type_closure` is an evaluation result and therefore belongs in
the decision receipt, never in observed evidence. Evidence does not encode
whether a provider happened to be required by one past decision.
`evaluation_context` serializes the complete resolved immutable configuration
used for a particular decision: contract/evidence/surface/assurance settings,
policy and gate bases/packs/overrides, the resolved gate/exit scheme,
suppressions, explicit scope, immutable manifest/pack identities and digests,
plus field-level provenance. The YAML
above abbreviates `field_provenance`; a persisted context has one provenance
entry for every resolved leaf, and every selected provider/base/preset/pack or
rule set carries an immutable identity/version/digest. The decision receipt
records evaluated roots, closure, and results.

- **Replay original decision** uses both persisted blocks and their versions.
- **Re-evaluate with a new policy/configuration** reuses observed facts but
  creates a new `evaluation_context`.
- Changing current required/optional rules never changes the stored original
  decision.
- A new evaluator or identity/join algorithm is explicit through version
  fields. It cannot silently reinterpret an old snapshot as though the same
  matching algorithm had been used.
- Unknown future evidence/evaluator/identity versions fail closed.

Per-finding final relevance may be stored as a decision receipt, but never in
place of observed facts.

### D7. One typed effective configuration and field-level provenance

All verdict-emitting comparison paths consume the same immutable object:

```python
@dataclass(frozen=True)
class CompatibilityEvaluationConfig:
    contract: ContractConfig  # mode, unresolved behavior, overlays
    evidence: EvidenceConfig  # providers, requirements, variants
    surface: SurfaceConfig  # explicit scope and surface hints
    assurance: AssuranceConfig  # evidence/coverage requirements
    policy: CompatibilityPolicyConfig  # immutable base/packs/overrides
    gate: GateConfig  # exit scheme, preset/packs/severity overrides
    suppressions: SuppressionConfig  # immutable rules and digest
    provenance: Mapping[str, ValueProvenance]
```

It is resolved once at the Tier-2 service boundary and passed to:

- `compare`;
- the baseline-comparison portion of `scan --against`;
- Python/service API requests;
- release/package fan-out;
- MCP and other adapters.

A front end may expose a smaller family of options, but it cannot construct a
second evaluator configuration implicitly. Equivalent semantic inputs must
resolve to an equivalent object.

Provenance is a structure, not a closed source enum. A manifest is an
input selected by another layer; it is **not** a precedence layer of its own:

```json
{
  "layer": "explicit_cli",
  "source_kind": "policy_manifest",
  "reference": "security",
  "path": "/project/abi-policy.yml",
  "sha256": "...",
  "field_location": "gate.packs[0]",
  "selected_by": [
    {"layer": "explicit_cli", "option": "--policy-file", "argument_index": 4}
  ]
}
```

A manifest selected by `--policy-file` inherits `explicit_cli` precedence; the
same manifest referenced by `.abicheck.yml` inherits `project_config`
precedence. `selected_by` preserves the full recipe/profile/config/CLI chain,
while `path`, digest, manifest identity/version, and field location identify the
actual definition used for exact replay.

Supported selector layers are extensible and include:

```text
explicit_cli
api_request
legacy_alias
run_recipe
project_config
built_in_default
```

Each effective field carries its own provenance. Precedence follows the
selector of the value or manifest:

```text
explicit CLI or explicit API request for the field/manifest
> legacy CLI alias (for the field it aliases)
> selected run recipe
> project config (including manifests referenced there)
> built-in default
```

**Amended 2026-09-07 (ADR-068 D5 / `one-comparison-product.md` Phase 7e):**
the `run_profile` selector layer (originally: "selected run profile,
execution fields only", between `run_recipe` and `project_config`) is
removed. Its only producer was ever `--profile` (ADR-040 Lever 3), and its
one real field-level use (`gate.severity_preset`, via
`RunProfileInputs`/`_severity_active`) was already recorded, in this ADR's
own implementation, as a deliberate deviation from D7's "execution fields
only" scope — a severity/gate field, not an execution field. `--profile`
being removed outright by ADR-068 D5 (a rendering/depth/gate bundle D4/D5
forbid) leaves the tier permanently unpopulated, so the precedence list
above is now five tiers, not six. This is a removal, not a redesign: no
replacement "run profile" concept is introduced, and D7's remaining
precedence order is otherwise unchanged.

Contradictory values at the same selector layer, or a legacy alias that
disagrees with an explicit new option, are usage errors (64), except for the
existing `--policy` plus `--policy-file` compatibility rule. During migration,
`--policy-file` continues to win exactly as it does today; provenance records
the file-selected effective base and the shadowed `--policy` input. A future
major-version deprecation may reject that pair, but this ADR does not change it.
Equivalent duplicate values are accepted and report the winning selected-by
chain. Project `.abicheck.yml` may refer to policy manifests but does not silently gain
an unrelated top-level `policy:` scalar without schema migration.

### D8. Configuration separates bases and composable packs

A compatibility configuration is composite:

```yaml
contract:
  mode: public
  unresolved: not_checkable
  packs: [rust_c_ffi]

policy:
  base: strict_abi
  packs: [qt_kde_cpp, glibc_symbol_versioned]
  overrides:
    soname_bump_recommended: break

gate:
  preset: default
  packs: [security_hardening]

surface_hints:
  internal_namespaces: [detail]

assurance:
  require_evidence: true
```

The conceptual namespaces are:

- **contract mode/providers/packs**: what is promised; language packs such as
  `rust_c_ffi` define an FFI boundary and its closure;
- **compatibility base policy**: what a change to an in-contract entity means;
- **compatibility/rule packs**: optional ecosystem release-governance rules;
- **gate preset/packs**: what blocks CI; security hardening belongs here and is
  `NOT_APPLICABLE` to entity contract membership;
- **surface hints**: evidence used by reachability or out-of-contract proofs;
- **assurance**: evidence requirements and unresolved behavior.

(A `run.profile` namespace bundling depth/format/budget/workflow was
illustrated here originally, mirroring the `--profile` CLI flag. ADR-068 D5
removes `--profile` outright rather than giving it a config-key twin — see
the D7 amendment above — so no `run:` namespace is listed.)

Object-format semantics that are universally true when evidence exists belong
in core detection/classification, not optional packs (for example Mach-O load
compatibility, PE calling convention facts, or ELF version-node removal).
Project/ecosystem governance such as GNOME parallel-install policy and Qt/KDE
additional promises remain optional rule packs.

The existing ecosystem files migrate by responsibility rather than retaining a
single overloaded “policy profile” label:

| Existing file/name | Target responsibility |
|---|---|
| `qt_kde_cpp` | Optional compatibility/rule pack for the documented Qt/KDE promise. |
| `glibc_symbol_versioned` | Core ELF version semantics plus an optional governance pack for project-specific versioning discipline. |
| `gnome_parallel_install` | Optional release-governance rule pack. |
| `mach_o_dylib` | Core Mach-O loader/install-name/compatibility-version semantics; only project-specific release rules remain a pack. |
| `msvc_pe` | Core PE/MSVC format and calling-convention semantics; optional project rules remain a pack. |
| `rust_c_ffi` | Contract/language pack defining the `extern "C"`/`repr(C)` boundary and closure. |
| `security` | Gate pack, composable with any compatibility base and `NOT_APPLICABLE` to entity membership. |

Compatibility bases are deliberately few:

| Canonical base | Meaning | Migration |
|---|---|---|
| `strict_abi` | Strict native ABI/API compatibility. | Existing name retained. |
| `binary_compat` | Binary-consumer compatibility; source-only changes may be compatible. | `sdk_vendor` becomes a compatibility alias. |
| `co_built_plugin_bundle` | Host/plugins are rebuilt and released together; selected toolchain drift may be compatible while load/deployment failures block. | Existing `plugin_abi` becomes a legacy alias. |

`stable-plugin` is a recipe using exact plugin entrypoints/consumers and
`strict_abi`; it is not the relaxed existing plugin policy. The unqualified
`plugin_abi` name must not imply stability for independently distributed
third-party plugins.

Composition order is:

```text
explicit per-ChangeKind override > selected packs > base policy
```

Two selected packs that assign incompatible values to the same field or
`ChangeKind` are a usage error until an explicit final override resolves the
conflict. Pack order never decides semantics. An unknown `ChangeKind` in a
custom policy is a hard load error; warning-and-skip is unsafe because a renamed
kind can silently disable a release rule.

A physical YAML file may remain a single file for migration, but its schema and
report must acknowledge these namespaces. `--policy-file` selects such a
manifest at `explicit_cli` precedence; it is neither an independent precedence
layer nor merely another built-in policy name.

### D9. Normative pipeline includes suppression without suppressing coverage

The required order is:

```text
resolve effective CompatibilityEvaluationConfig
→ resolve/persist observed evidence
→ detect rich + L0 facts
→ normalize and reconcile canonical finding identity
→ apply explicit consumer/manifest scope
→ classify contract relevance
→ apply compatibility policy
→ apply change suppressions
→ compute gate severity
→ aggregate command exit
→ render all ledgers
```

Every detector fact must be conserved in exactly one visible outcome: gated,
proven out of contract, unresolved, suppressed, or reconciled into another
finding with references to all source facts.

Ordinary symbol/type/change suppressions may suppress an `IN_CONTRACT` change
after policy classification and must remain auditable as ADR-013 requires.
They may also hide a row from the primary display while retaining it in the
suppression ledger. They **cannot**:

- change contract relevance;
- turn `UNKNOWN_UNRESOLVED` into `UNKNOWN_UNPROVEN`;
- suppress a provider or domain coverage failure;
- make `analysis_status=NOT_CHECKABLE` green;
- suppress an aggregate required-target failure.

The explicit `unresolved_behavior=warn` control is the only ordinary mechanism
for permissively accepting incomplete contract coverage. It changes only the
orthogonal contract-coverage contribution, not `GateDecision`, observed
evidence, or the relevance label.

### D10. `compare` and `scan --against` have true policy parity

`compare OLD NEW` and the comparison-derived portion of
`scan NEW --against OLD` call the same comparison core with the same
`CompatibilityEvaluationConfig`. For equivalent inputs and effective config,
every shared finding must be field-for-field identical in:

- canonical finding and entity identity;
- `ChangeKind` and detector provenance;
- contract relevance, reason, side, and evidence references;
- compatibility decision;
- suppression decision;
- gate category/contribution.

`scan` may append scan-only source/cross-check findings, but cannot rewrite the
shared decisions. It need not expose every compare flag: a common typed
`compatibility_options` family, project config, or composite manifest is
sufficient, provided all semantic inputs are representable and provenance is
preserved.

L0 reconciliation returns facts, not a breaking bucket. A function such as
`collect_l0_export_delta()` must retain actual removals, deduplicate them with
rich findings by canonical identity, and send them through the same contract,
policy, suppression, and gate pipeline. PR #494's invariant is “a real L0
removal fact must not disappear,” not “every L0 removal blocks.”

### D11. Reporting is explicit and reproducible

Reports expose the effective values and provenance of every semantic field;
they do not rely on a recipe/profile name:

```yaml
recipe: public-library
contract:
  mode: public
  mode_source: {layer: run_recipe, reference: public-library}
  unresolved: not_checkable
  unresolved_source: {layer: run_recipe, reference: public-library}
policy:
  base: strict_abi
  base_source: {layer: run_recipe, reference: public-library}
  packs: []
gate:
  preset: default
run:
  profile: ci-gate
```

The canonical out-of-contract ledger uses
`PROVEN_OUT_OF_CONTRACT`; both unknown classes live in a separate unresolved
ledger. Coverage/provider failures remain visible even when all associated
change rows are suppressed or display-filtered. Render truncation cannot alter
counts, assurance, gate state, or exit code.

### D12. Exit semantics remain orthogonal

This ADR does not redefine ADR-009/042 exit schemes. It adds only an
orthogonal contract-coverage contribution:

- complete selected-domain coverage, including `UNKNOWN_UNPROVEN`: 0;
- incomplete required selected-domain evidence with `UNKNOWN_UNRESOLVED`: 1 by
  default.

The configured `GateDecision` independently contributes `0/1/2/4`. It may
block a compatible addition or demote a breaking finding; compatibility is
reported independently and does not overwrite that gate contribution. Only a
legacy result with no gate block uses verdict-to-exit fallback. Command
aggregation then folds gate and coverage contributions; existing
command-specific 5 (scan budget), 8 (removed release library), and 64 (usage)
retain their documented precedence/short-circuit rules. Reports state whether
exit 1 came from contract coverage, gate severity, or another coverage axis.

## Consequences

### Positive

- pvxs-style proven implementation exports no longer force release failure in
  `public` mode, while their detector facts remain auditable.
- case97 remains blocking when guarded/variant-complete old-side evidence proves
  the declaration public; incomplete macro coverage fails closed instead of
  producing a false green.
- `exports` has precise root-and-closure semantics and `all` preserves the true
  legacy forensic behavior.
- Snapshot replay distinguishes “what was observed” from “how it was judged.”
- All front ends share policy, suppression, provenance, and gate semantics.
- Ecosystem, security, language-boundary, and execution settings stop competing
  for the word “profile.”

### Costs and risks

- The config resolver and report schema are larger than a two-value scope flag.
- Provider completeness is capability- and domain-specific and requires
  explicit generated-header/configuration accounting.
- Existing policy files are composite in practice and need a schema migration.
- `sdk_vendor`/`plugin_abi` and `--profile` need aliases and clear migration
  text before canonical names can change.
- Default `public` mode must not flip until real-world delta review proves zero
  unexplained public-break losses and measures unresolved rates.

## Rejected alternatives

### Change `strict_abi`/`sdk_vendor` severity for private exports

Rejected: severity cannot decide entity membership and would weaken real public
removals of the same `ChangeKind`.

### Treat every export as public

Rejected as the default: it preserves false positives for accidental exports.
It remains available explicitly as `contract=exports`.

### Make `exports` mean “all findings”

Rejected: private unreachable type findings are not exports. The unscoped mode
is named `all`, and only that mode aliases legacy
`--no-scope-public-headers`.

### Treat parser success as complete header evidence

Rejected: active AST parsing can omit macro-conditioned declarations. Closed
world completeness requires every capability needed for the declared domain.

### Store only final relevance in snapshots

Rejected: it prevents reproducible original replay and principled re-evaluation
under a new policy/evaluator.

### Resolve pack conflicts by load order

Rejected: order-dependent compatibility and gate semantics are unsafe and hard
to audit.

## Rollout constraints

1. Land terminology, this ADR, and schema contracts.
2. Implement one field-level resolver and `CompatibilityEvaluationConfig`.
3. Implement canonical finding identity and fact-conserving L0/rich
   reconciliation.
4. Run a shadow evaluator while the existing gate remains authoritative.
5. Persist separate `contract_evidence` and `evaluation_context` blocks with
   evaluator/identity versions.
6. Establish `compare`/`scan --against` field parity.
7. Offer opt-in `contract=public`; validate case97, pvxs, all object formats,
   snapshots, packages, and downstream report consumers.
8. Flip the default only after zero unexplained public-break losses, reviewed
   false-positive deltas, and an acceptable measured unresolved rate.
9. Keep `contract=all` and `--no-scope-public-headers` as the forensic
   rollback.

## Amendment (2026-09, clarification): declared, observed, and consumed
surfaces coexist — no universal priority

A documentation review against `vision.md`'s explicit separation of
*declared contract*, *observed evolution*, and *known-consumer impact*
found that `docs/contribute/plans/public-contract-default.md`'s §4.3
evidence ranking ("Any authoritative in-contract evidence wins") collapses
three genuinely distinct facts into one relevance decision: a project may
explicitly document that a helper is unsupported (a **declared** fact), the
binary may nonetheless export it (an **observed** fact), and a real
`--used-by` consumer may import it anyway (a **consumed** fact). §4.3's
current design lets the third fact override the first — an undocumented
export a known consumer imports resolves straight to `IN_CONTRACT`,
scoring against ordinary compatibility policy exactly as if it had been
declared public all along.

This amendment states, without changing any already-implemented behavior
(nothing here revisits an already-shipped `CompatibilityEvaluationStatus`
computation), the target design this ADR's own future work should converge
on: **the three facts stay three facts.** A finding's contract-relevance
decision should be able to state all three simultaneously (e.g. "declared
not-public" + "binary exports it" + "a known consumer imports it") rather
than the last one winning and erasing the first two. What the *policy layer*
then does with a known-consumer-imports-an-undeclared-export situation —
treat it as a real risk to flag, downgrade the finding's severity, or leave
it out-of-contract but visible — is a policy decision (this ADR's own
"detector fact → contract relevance → compatibility decision → gate
decision" pipeline, unchanged), not a relevance-classification one. Folding
consumer evidence into the relevance verdict itself is what erases the
distinction the vision draws; the fix is to let policy consume all three
facts explicitly instead.

**`--used-by`: enrichment beside the global result, not a gate replacement.**
The corollary this amendment names for `--used-by`/`--required-symbol[s]`
specifically (workstream item "D" of the plan above) is that scoped
evidence should sit *beside* the whole-comparison result as an additional,
labeled fact — "this finding also affects the following named consumers" —
rather than replacing or overriding the global contract/gate decision the
way §4.3's current ranking effectively does when a `--used-by` import is
present. A caller that scopes a run to known consumers should get a richer
report, not a *different* verdict for the same underlying binary fact.
Migrating `--used-by` from its current gate-affecting role to a pure
enrichment role is compatibility-sensitive (a run relying on today's
`--used-by`-driven `IN_CONTRACT` promotion would see its exit code change)
and needs its own migration note and deprecation window when implemented —
not attempted by this amendment, which is a clarification of target design
only. See [ADR-005](005-application-compat-check.md) (application
compatibility, the original consumer-facing check this generalizes),
[ADR-047](047-github-actions-integration-model.md) (the Actions/project
lifecycle surface that would carry a migration note),
[ADR-052](052-unified-impact-assessment-model.md) (report-level impact
attribution, the natural home for a "beside the global result" enrichment
block), and [ADR-057](057-consumer-graph-and-impact-join.md) (the consumer
graph the `--used-by` scoping already reads) for where this change, if
picked up, intersects each of their own status.

**Landed (workstream D-S1, `docs/contribute/plans/vision-api-abi-evolution.md`
"D. Optional prebuilt-consumer lifecycle").** The migration this amendment
named as target design is implemented: `compare --used-by`/
`--required-symbol(s)` no longer overrides `verdict`/`severity`/
`run_outcome`/`summary` or the process exit code — those always describe
the full-library result, exactly as an unscoped run would. A supplied
consumer's own confirmed/potential/unresolved result is reported beside it
(JSON `used_by`/`required_symbol_contract`/`consumer_scope`; SARIF's
`scopedGate` block, JUnit's `abicheck.gate_*` properties, the HTML report's
"Consumer-scoped verdict" box, and the PR comment's own consumer note are
all purely informational now). The compare-report JSON schema bumped to
`3.0` (breaking: `full_verdict`/`full_severity`/`full_run_outcome`/
`full_summary` are gone) with a changelog fragment flagging the exit-code
behavior change. Note this reaches only the ADR-049 `--used-by`/
`--required-symbol` axis this amendment names — the separate `--contract`
explicit-scope *promotion* mechanism (§4.3, `contract_scoped_promotion.py`)
is unaffected: it still ranks a real consumer's imports above a
header/export-derived relevance conclusion when `--contract` is given, and
still operates on `DiffResult.changes` before this ADR's own D9
policy-scoring pipeline runs.

## Amendment (2026-10, decision): every ChangeKind declares its contract subject

**Problem.** D2's `NOT_APPLICABLE` relevance ("not about a contract entity
at all") was implemented as a hand-curated exemption list in
`contract_evaluation.py`, deliberately non-exhaustive, plus later unions
(`analysis`-entity kinds, surface metrics, `imported_symbol_*`). A kind the
list missed fell through to the header domain. Under a *stated* domain
(`--contract public|exports`, or the legacy `scope.public: true` alias) it
read `UNKNOWN_UNRESOLVED`, which the coverage ledger turns into an
unsuppressible `finding_unresolved` failure and exit 1; under the adaptive
default the `all` fallback hid the gap. The list grew one field report at a
time (SONAME, `DT_NEEDED`, version nodes, then the SVS report's imports), and
a whole-catalog probe still found 59 kinds whose subject is not a
declaration reading `UNKNOWN_UNRESOLVED` —
`toolchain_flag_drift`, the `*_mode_changed` build modes, every `bundle_*` and
`sycl_*` kind, `stdlib_implementation_changed`, `dwarf_info_missing`,
`target_dependency_added`, and more.

**Decision.** `ChangeKindMeta` carries a mandatory `contract_subject`,
declared on every catalog entry beside `entity`, one of:

| `contract_subject` | The finding's subject is | Relevance |
|---|---|---|
| `declaration` | a function, variable, type, enum, macro, Python object or source declaration of the library under test, or a roll-up of several (`symbol_renamed_batch`, `inline_namespace_moved`) | decided by the selected domain (unchanged) |
| `dependency_edge` | an edge to another library: a `DT_NEEDED` entry, an imported symbol, a required version node, a resolved provider, a build-target or bundle-internal dependency | `NOT_APPLICABLE` in every mode |
| `binary_wide` | a property of the whole artifact: format, architecture, loader state, hardening, the runtime or platform floor, the C++ runtime implementation | `NOT_APPLICABLE` in every mode |
| `build_fact` | a build, toolchain or package-configuration fact: a compiler flag or mode, a toolchain version, a release's composition | `NOT_APPLICABLE` in every mode |
| `analysis` | the analysis or its evidence (asymmetric layers, a source tree that does not match its binary) | `NOT_APPLICABLE` in every mode |

`ChangeKindRegistry` refuses an entry without the field, and an
`entity=analysis` entry whose subject is not `analysis`, so a new kind cannot
reach a comparison unclassified. Contract evaluation derives its
`NOT_APPLICABLE` set from the field (`REGISTRY.contract_subject_kinds`);
`policy.contract_toolchain_origin.DEPENDENCY_EDGE_KINDS` is the
`dependency_edge` slice of it. The hand list, the analysis-entity union and the
surface-metric list are gone.

**Classified per kind, from the detector's subject.** A kind is
non-declaration only when its detector builds a subject no contract can place
(a `build-option:<key>`, `<toolchain>`, `<dwarf>`, `sycl::pi`, a target label,
a provider binding). Symbol-scoped binary kinds — `symbol_binding_*`,
`symbol_type_changed`, `ifunc_*`, `kabi_symbol_*`, `long_double_abi_changed`,
`pe_forwarder_changed` — name one of the library's own exports and stay
`declaration`: an undeclared export of them keeps reading
`UNKNOWN_UNRESOLVED` under a stated domain, which is D5's intended answer.
`symbol_leaked_from_dependency_changed` also stays `declaration`; the
toolchain-origin rule already proves it out of contract.

**What does not change.** Policy scoring: `NOT_APPLICABLE` is evaluated
exactly like `IN_CONTRACT`, so every newly classified kind is scored as it
was without a contract and still gates under a strict preset. No finding
moved from `PROVEN_OUT_OF_CONTRACT`; the only relevance changes are
`UNKNOWN_UNRESOLVED` → `NOT_APPLICABLE` (a stated domain stops raising the
coverage exit for them) and `IN_CONTRACT` → `NOT_APPLICABLE` (under `all`, or
the adaptive default's `all` fallback; both evaluated). The verdict of an
adaptive-default run is unchanged.

Rule owners: `abicheck/model/change_catalog/dimensions.py`
(`ContractSubject`), `registry.py` (validation), `contract_evaluation.py`
(`_non_declaration_kind_slugs`). Class test:
`tests/test_contract_subject_totality.py` (every kind × {adaptive, public,
exports, all} × subject shape).

## Revision history

- **2026-10-23 — every ChangeKind declares its contract subject.** See the
  amendment above: the hand-curated `NOT_APPLICABLE` list is replaced by a
  mandatory catalog field, closing the 59 non-declaration kinds that read `UNKNOWN_UNRESOLVED`
  under a stated contract.

- **2026-10-07 — the evidence-adaptive default never drops a finding it
  cannot place** (implemented by #1500; recorded here by #1502). A stated
  `--contract public|exports` is unchanged: it is the user's promise and
  keeps its `UNKNOWN_UNRESOLVED` findings and coverage failure. With no
  stated domain:
  1. Under an adaptive `public` default, every header answer that records
     no commitment — `closed_domain_no_commitment`,
     `required_evidence_incomplete`, `identity_ambiguous` — is re-asked of the
     observed export table. An authoritative exclusion is a commitment and
     is not re-asked. Before this, `-H` could turn a lost undeclared
     `_ZTV`/`_ZTI` export from BREAKING into a passing run.
  2. A finding the adaptive domain (and that fallback) still leaves
     `UNKNOWN_UNRESOLVED` is judged as `contract=all` judges it, which is how
     every finding was scored before the default flip. This covers L3
     build-option flips and L4/L5 source findings supplied by
     `--build-info`/`--sources` under an `exports` default, which has no
     universe for them.
  3. ELF version definitions and requirements (whose subject is a version tag
     or `<library>`) are `NOT_APPLICABLE` in every domain, like other linker
     metadata.

  The default is therefore monotone in evidence: supplying optional evidence
  never makes a verdict cleaner. Rule owner:
  `abicheck/policy/contract_default_mode.py`. Class tests:
  `tests/test_contract_adaptive_default_fallback.py` and
  `tests/test_contract_adaptive_default_monotone.py`.

## Amendment (2026-11-14, decision): related kinds share a contract subject

[ADR-093](093-declared-change-kind-relations-and-observability.md) adds
declared relations between `ChangeKind`s. A kind whose `variant_of` or
`same_event_as` names another kind declares the **same** `contract_subject`
as that kind: the relation says both kinds report one fact, so a contract
cannot place one and not the other. The catalog test that checks the
relations enforces this.

## Amendment (2026-12-06, decision): exported instantiations of public templates

A header frontend records concrete declarations. An instantiation that the
library makes in its own `.cpp` from a template its public header declares
(`Registry<Widget>::instance()`, catalog case180) has no concrete declaration,
so its export used to read as undeclared and its findings fell outside the
`public` domain. That conflicts with D2: such an entity has no authoritative
exclusion, so it may not be proven out of the contract.

The `public` domain's roots now include an export that meets all of the
following:

1. It instantiates a template that the public headers declare. The evidence
   is the snapshot's own public-template table (`cxx_template_defaults`)
   or a public declaration's template spelling. The clang backend fills the
   table for every class, function, alias and variable template of the
   public header set. CastXML's own scan does not: its table comes from the
   clang semantics join, and when that join is unavailable
   (`castxml_template_defaults` returns `None`) the template is identified
   only through another public declaration's spelling.
2. Every template argument is a public type of the same surface by its
   qualified name, a builtin, or a `std::` type. Arguments are read from the
   demangled symbol, so an Itanium substitution resolves to the qualified
   type it names and a non-type argument is judged by its type
   (`(api::Hidden)7`); a bare leaf name of another public type is not proof.
3. Neither the template nor an enclosing scope is an internal namespace
   (`detail`, `impl`, `internal`).

A function-local entity of such an instantiation (its static, its guard
variable) is judged by its enclosing function, as before.

An instantiation that fails any test is not excluded. It stays
`UNKNOWN_UNRESOLVED`, so it is reported and, by default, folds into the
coverage axis (exit 0 -> 1) without gating as a break; under
`contract.unresolved=warn` `coverage_exit_for_context` returns 0 for it. This covers instantiations over
private argument types and internal templates that public inline code calls
(the oneDAL `homogen_table::init_impl<default_host_policy>` shape). An
explicit instantiation declaration (`extern template`) that a header
frontend records is a concrete public declaration and was already a root.
Consumer imports and `--required-symbol` remain roots under D2.

The rule reads only stored snapshot facts, so a live and a stored operand
decide the same way. It only adds roots, so it can move a finding into the
contract but never out of it. Owner: `policy/public_template_instantiations.py`.

## Amendment (2026-12-11, decision): the selected internal base of a public class template

Test 3 of the 2026-12-06 amendment keeps an internal-namespace template out
of the roots. One shape overrides it, because consumers reference its exports
directly: a public class template whose inline members call accessible
members of a base template declared in an internal namespace, where the
library exports only the base's explicit instantiation. A consumer that
calls `descriptor<>::set_cluster_count` references
`detail::descriptor_base<clustering>::set_cluster_count_impl`, so that symbol
is ABI (oneDAL 2026.3.0; known gap
[an internal-namespace base of a public class template](../known-gaps/an-internal-namespace-base-of-a-public-class-template-is-out-of-contract.md)).

The `public` domain's roots now also include an export that meets all of
the following:

1. A public, non-internal class template whose template parameters all have
   defaults publicly derives from a specialization of a template in an
   internal namespace. The default probe currently samples only templates
   whose parameters are all non-pack *type* parameters, and only bases whose
   arguments name those parameters: a non-type parameter
   (`template<int N = 3> struct D : detail::B<N> {}`) is not sampled. It
   also samples only a public template that a public header re-exports with
   a namespace using-declaration (as oneDAL's `using v1::descriptor;`); a
   public `Derived<T = int> : detail::Base<T>` with no such re-export is not
   sampled.
2. The compiler, instantiating the public template with its defaults,
   selects that specialization as the base. The base is identified from the
   compiler's own instantiation: through a member alias of the public
   template that names it, or, when none exists, as the only complete
   specialization of the base template in the probe (Clang prints a base
   whose arguments equal the defaults as `family<>`, which names no record).
   Two or more candidate specializations select none.
3. The export is an accessible (public or protected) member of that selected
   specialization, by exact name. Private members and sibling
   specializations stay out. The witness collector currently records
   constructors, destructors and ordinary member functions; an exported
   conversion operator (`CXXConversionDecl`) or public static data member
   (`VarDecl`) of the selected base is not yet witnessed.
4. The binary exports the name.

The witness is a stored snapshot fact (`witnessed_base_members` for Clang,
`cxx_witnessed_base_members` for CastXML), so a live and a stored operand
decide the same way, and a snapshot saved without it keeps the earlier
answer. The rule only adds roots.

Not covered, and left to the known gap: non-default specializations of the
public template, and internal exports reached from inline bodies other than
through a selected base (a member field, a free function). Closing those
needs call evidence from function bodies, which the L2 path does not record.
Owner: `extract/headers/clang/template_base_probe.py`,
`policy/public_template_instantiations.py`.

## Amendment (2026-12-12, decision): exports reached from public inline and template bodies

The 2026-12-11 amendment left out internal exports that public inline bodies
reach other than through a selected base. They break consumers the same way:
a body written in a public header is compiled into every consumer that uses
it, so each export the body calls, takes the address of or reads becomes an
undefined reference in the consumer binary. Verified shapes (consumer built
against v1, run against v2: `undefined symbol`), all of which `compare` read
as exit 2 or 0 before this amendment:

- a public class template's member calls a member of an exported
  `detail::ops<T>` instantiation (`detail::ops<T>::apply(v, 1)`);
- a public class template's member calls an exported instantiation of an
  internal function template (`detail::apply<T>(v, 1)`);
- a public constructor template calls a private member template whose
  exported instantiation takes an internal argument type (oneDAL's
  `homogen_table::init_impl<detail::default_host_policy, float>`).

A *concrete* internal declaration a public header declares (an exported
`detail::impl_foo(int)`, a `detail::helper` member, a `detail::counter`
variable) was already a public root, because the internal-namespace seed veto
applies to types only; this amendment does not change that.

The `public` domain's roots now also include an export that meets all of the
following:

1. The snapshot carries the inline-reach fact (`AbiSnapshot.cxx_inline_reach`,
   extension fact `abicheck.cxx_inline_reach`). The clang backend collects it
   from the AST it already produced, with no further compiler run:
   - *Roots* are the definitions written in a public header for a
     declaration outside every internal namespace (inline functions, in-class
     member definitions, function templates, members of class templates). A
     definition's body includes a constructor's member initializers.
   - A root's references are followed transitively through other definitions
     written in any header, because a consumer compiles those too. A
     definition no root reaches is not followed. Traversal follows
     declaration identity (the first declaration of a redeclaration chain),
     never a bare name, so a public overload does not pull in a same-named
     overload defined in a private header.
   - A reference is the compiler's own resolution where the AST records one
     (declaration IDs of `DeclRefExpr`/`MemberExpr`, the candidate set of an
     `UnresolvedLookupExpr`, a conversion function, the constructor and
     destructor of a constructed class). A reference the language does not
     odr-use (`nonOdrUseReason`, the operand of `sizeof`/`alignof`/
     `noexcept`) creates no linkage dependency and is not recorded.
   - Clang's JSON drops the qualifier of a dependent reference and the name
     of an `UnresolvedMemberExpr`; for those the spelling is read from the
     header at the recorded range and looked up from the enclosing scopes
     outwards against the declarations of the same AST. A member called
     through an explicit object is looked up in the object's record type. A
     dependent operator expression, and a dependent call clang marks
     `usesADL` (whether or not ordinary lookup also found candidates, which
     are kept), adds the functions of the operands' library record
     namespaces (argument-dependent lookup); a dependent operator also adds
     the members of its left operand's record, never the right operand's. A
     spelling that names none of these is recorded as
     unresolved. A member access through an object whose type depends on a
     template parameter (`v.size()`, `T& v`) names no library entity and is
     not recorded.
   - A reached target whose own declarations (its redeclaration chain, never
     a same-named overload's) are all in toolchain or dependency headers is
     dropped; one in the library's own tree (a public header's directory or a
     public directory) is kept even under a system prefix such as
     `/usr/include`. A header installed flat in a bare system directory
     (`/usr/include/api.h`) does not make that directory the library's tree.
   - A reached declaration the compiler gave a linkage name (a concrete
     function, the selected overload, a function or variable template
     specialization) is recorded by that name (`symbols`). One without a
     linkage name (a template, a member of a class template) is recorded by
     its family name (`reached`).
2. The export is a reached declaration: its linkage name is recorded in
   `symbols` (so an uncalled overload of a called function stays out), or
   its family name (qualified, template arguments stripped, a constructor
   read as `Class::Class`, an operator as Clang names it, `operator+`) is
   recorded in `reached`. Every exported instantiation of a reached family
   is admitted: which instantiation a dependent body selects is the
   consumer's choice, and a library's explicit instantiations are the ones
   it offers. Family matching reads Itanium names only; a linkage name
   matches on any platform (on Mach-O, less the platform's extra leading
   underscore).
3. The binary exports the name.

Out of contract, as before: an internal export that is not exported (no
root), one referenced only from internal bodies no public body reaches, from
bodies in non-public headers, or from out-of-line `.cpp` code, which no
consumer compiles.

Evidence. CastXML collects the fact through its Clang AST join, using the
same public header scope as the snapshot. Without that join the fact is
absent. When a side without the fact
has an export the rule could have admitted (an internal-namespace entity or a
template instantiation) outside the public surface, the run adds the scope
note `inline-reach-not-collected`, lowers `surface_scope.confidence` to
`reduced` and states the gap in `coverage_warnings`. A clang collection with
unresolved references adds `inline-reach-partial` under the same condition.
A snapshot saved without the fact keeps the earlier answer; a stored fact
must carry all of its `reached`, `symbols` and `unresolved` fields, so a truncated value
is refused rather than read as a complete, empty collection. An admitted
export is public itself: reachability tagging marks its findings
`direct_public_symbol`, so a broad suppression rule (unreachable-only by
default) does not hide its break without `allow_public_break`. The rule reads
stored facts only, so a live and a stored operand decide the same way, and it
only adds roots. Owner: `extract/headers/clang/inline_reach.py`,
`policy/inline_reach_exports.py`, `policy/public_template_instantiations.py`.

### Amendment (2026-12-30): the persisted type graph writes each name once

`contract_evidence` schema 3. The graph stays whole and policy-independent
(Section 5.1); only its persisted form changes. `edges` held a pair of node
names per edge, so a node id of over a hundred characters was written once per
edge that touches it: 70% of GDAL's 1 GB report. An entry of `edges` is now one
source node's edges as positions, `"<from> <to> <to>"`, in `nodes` followed by
`unlisted_nodes`. A position outside that range is refused, never dropped.
Schemas 1 and 2 are still read. A truncated or sampled graph stays rejected for
the reason Section 5.1 gives: a replay could then prove a reachable type out of
contract. Owner: `policy/contract_graph_encoding.py`.
