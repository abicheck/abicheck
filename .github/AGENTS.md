# AGENTS.md — `.github/`

CI/CD workflows, the composite Action's manifest, issue/PR templates, and
review ownership. See the repository root `/AGENTS.md` for the canonical
project-wide contract — this file only covers what's specific to this tree.

## Required vs. informational workflows

Not every workflow here blocks a merge. Since 2026-10-15 (PR #1612), exactly
one check is the required merge gate on `main`: `lint-and-types` (see the
"Required-status-check configuration" section below). That is the decision.
The Ruleset that enforces it is applied by a repository admin; until that is
done, GitHub's merge button is not gated by CI state. The table's "Required?"
column is retained as *guidance* — which checks a human (or reviewing agent)
should treat as "fix this before merging" — and apart from `lint-and-types`
it is not a description of an enforced gate. Before assuming a red check
means "fix this before merging," check which bucket it's in:

| Workflow | Required on every PR? | Notes |
|----------|------------------------|-------|
| `ci.yml` | **Yes** — `ai-readiness`, `fair-metadata`, `lint-and-types`, `unit-tests` (canonical Linux/3.14 lane, three `--collect-partition=K/3` jobs balanced by recorded durations) + `unit-tests-coverage` (combines their coverage data and enforces the 80% floor once; a PR that cannot affect the Action wrappers leaves their tests to the push on `main`, `tests/pr_unit_selection.py`), `unit-tests-other-os` (macOS on Monday, Wednesday and Friday night, Windows on the others, no coverage; both on dispatch, and on PRs labelled `ci:full` — add the label to a platform-sensitive PR), `slow-tests`, `packaging` (Windows; the Linux build is `fair-metadata`'s `distribution-build`) jobs | The core gate. Tests marked `repo_scan` (whole-tree structural scans, OS- and coverage-independent) are excluded from every unit leg and run once, as a step of `ai-readiness` (`python scripts/verify.py --profile pr --only repo-scan-tests`) — it was its own `repo-scan-tests` job until 2026-10, folded in because both jobs had the identical Python 3.13 + `[dev]` setup and neither is on the critical path. `lint-and-types` is the one PR-time docs build owner (`docs-build` + `examples-docs`, installing the `[docs]` extra). The real-toolchain lanes (integration, native PE/Mach-O compare, MSVC+PDB, libabigail/ABICC parity) live in `integration.yml`, below. `ai-readiness` also runs the ADR-061 bounded-module architecture gate as its own step (`scripts/verify.py --profile pr --only architecture`, i.e. `scripts/check_architecture.py`) — there is no separate `module-architecture.yml` workflow or check. `slow-tests` is the `slow` marker lane, split out of `unit-tests`' canonical leg (where it ran as a step behind the ~23-minute main suite) so it runs concurrently instead — still required on every PR, still every `slow`-marked test. The job itself runs `python scripts/verify.py --profile full --only slow,slow-perf --junit-dir .` (no inline pytest copy; `tests/test_verify_profiles.py` enforces it), so the local command is the CI command. |
| `changelog-check.yml` | Yes, only when the diff touches `abicheck/**/*.py` | Bypass with the `skip-changelog` label |
| `cli-interface-check.yml` | Yes, when the CLI surface changes | Diffs `dump_cli_surface.py` output old vs. new |
| `dependency-review.yml` | Yes | GitHub's built-in dependency-review action. PR-only, path-filtered to dependency manifests (`pyproject.toml`, `requirements*.txt`, `pixi.lock`, `action.yml`, workflows) — it diffs those only. Complements, does not duplicate, `security.yml`'s pip-audit (whole resolved tree, every advisory). |
| `docs-review-triggers.yml` | No (informational) | Diffs the PR's changed files against every docs page's front-matter `depends_on` list (`scripts/check_docs_review_triggers.py`) and posts an `::notice::`/step-summary when they overlap — a nudge to re-check that page, never a merge blocker. |
| `security.yml` | Yes | One job (`Security Scan & CodeQL`): CodeQL (python, `build-mode: none`, `.github/codeql/codeql-config.yml` ignores `tests/`/`examples/`/`docs/`/`catalog/`), then pip-audit + bandit. PRs path-filtered to non-test `*.py`, `pyproject.toml`, this file and the CodeQL config; push to main and a Sunday 03:37 UTC cron run unfiltered. |
| `python-compat.yml` | **Yes**, on every PR (no `continue-on-error`) | A PR runs a quarter of the fast suite's files on free-threaded 3.15t, chosen by PR number (the tests of the bash Action wrappers are left to `ci.yml`), plus the wheel `smoke` on the oldest and newest supported Python. Weekly, on dispatch and with `ci:full`: the whole fast suite on 3.15 and on 3.15t, and `smoke` on all four versions. 3.15t shares 3.15's standard library, so a 3.15-only break (the 2026-10 `json`/str-Enum one) still fails on the PR when it is that widespread. `tests/test_python_compat_workflow.py` pins this contract. |
| `integration.yml` — `integration (ubuntu-24.04, K)` in two shards on pull requests and nights and four elsewhere, `integration (windows-latest, K)` in one shard on pull requests and two elsewhere, `edit-corpus-coverage`, `bazel (9.x)` | Conditional on PRs; nightly, weekly, dispatch; not on `main` pushes | `ABICHECK_TEST_MATRIX` decides how many cells run (`tests/pytest_sparse_matrix.py`): `sparse` on PRs and nightly, `full` weekly (Sunday), on dispatch and with `ci:full`. `ABICHECK_TEST_SLICE` gives the long and slow lists turns: by number on PRs, over six nights and over four Sundays (`tests/pytest_pr_slice.py`). On PRs Windows runs `integration-platform` (the files whose result depends on the platform) instead of `integration`. Every lane is a `scripts/verify.py --profile full` step: `integration`, `native-compare` (Windows MinGW, floor 5), `msvc` (Windows, informational), and on the last Linux shard `standalone-module-coverage`, `c-abi-linux`, `libabigail-parity`, `abicc-parity`, `demo-libz`. `bazel (9.x)` runs the `bazel` step on the newest Bazel 9, everywhere but nightly. Later test steps run whatever an earlier one concluded. PRs trigger it only when one of `abicheck/**`, `tests/**`, `abiforge/**`, `formal/**/*.py`, `examples/**`, `catalog/**`, `.github/workflows/**`, `pyproject.toml`, `action/**`, `.github/actions/**`, `scripts/verify.py`, or `scripts/demo_libz.py` changed — a trigger-level `paths:` filter, not a gate job. The last four paths are the lanes' own *infrastructure* (they pip-install the package, set CastXML up via the composite action, and run `verify.py` steps), so omitting them let a re-pin of CastXML merge without a single CastXML-using job running. Every step passes `--require-complete`, so a step whose precondition fails (a tool the leg installs went missing) fails instead of exiting 0 as a skip. Each Linux shard reports its edit-corpus cells in its step summary and uploads their coverage records, and the separate `edit-corpus-coverage` job merges the shards, writes the PR tier's JSON coverage report (artifact `edit-corpus-coverage-report`) and holds it to the ledger's `pr` verified floor (`abiforge/coverage_ledger.json`) — only the merged run can be judged, since one shard's cells may expect a kind the other shard verifies, and only the Sunday, dispatched or `ci:full` run holds the whole tier. |
| `macos.yml` — `integration (macos-latest, K)` in one shard, or three for the full matrix, `dependency-source: … on macos-latest` | Conditional on PRs; nightly (integration), weekly, dispatch | The two macOS jobs moved out of `integration.yml` and `test-action.yml`, because a job of two minutes waited up to two hours for its runner. A PR starts them only when it changes the Mach-O code, one of the tests `integration-platform` or `native-compare` runs, the Action, or the jobs' own setup (`tests/test_macos_workflow.py` holds the filter to that). `ci:full` does not start the workflow for another change: dispatch it on the branch. |
| `clang-latest.yml` | No (path-filtered) | Runs `verify.py`'s `clang-sensitive` + `clang-catalog` steps (`scripts/verify_clang_lane.py`) on `ubuntu-24.04` against the newest released LLVM and, weekly and with `ci:full`, against the distro clang 18 (official release tarball, version + sha256 pinned in the matrix, clang-only extract cached). A PR runs the sparse matrix. Selects the clang by `PATH` and fails if `compiler_driver.resolve_clang_bin` does not land on the pinned one; records the driver/version/target in the job summary. PR filter: `abicheck/extract/**`, `abicheck/dumper*.py`, the clang tests, `catalog/**` and its own infrastructure; weekly schedule for runner-image drift. Exists because #1918's clang-18-only testing missed newer clang's as-written template arguments. |
| `sycl.yml` | No (path-filtered) | SYCL findings on libraries built by the pinned DPC++ and AdaptiveCpp compilers, and the Intel Fortran module replay. Sparse matrix on PRs. PRs touching the SYCL readers, tests or installers; weekly; dispatch. |
| `formal-lean.yml` | No (path-filtered) | Lean proofs and the language witnesses that replay them on real compilers. A PR replays the reduced witness sets with GCC and CastXML, plus C++26 with GCC and Clang; the Clang replays of the other standards are `integration.yml`'s tests; weekly, dispatch and `ci:full` run every pair. A step that starts witnesses in parallel (`formal/experiments/parallel_witnesses.sh`) ends with `finish_witnesses`, which is what makes a failed one fail the step. |
| `formal-tla.yml` | No (path-filtered) | TLC on the TLA+ models and the trace validation of the real disposition pipeline. A PR that changes a model, `abicheck/policy/**` or the comparison scripts runs both; weekly and dispatch trace every corpus cell. |
| `abiforge-matrices.yml` | No | The AbiForge campaigns. A PR runs a campaign only when its own test changed; weekly and `ci:full` run them all. |
| `clang-plugin.yml` | **No** | Standalone, path-filtered to `contrib/abicheck-clang-plugin/**`; never a required abicheck-CI gate (see `contrib/abicheck-clang-plugin/AGENTS.md`) |
| `mutation.yml` | No | **Auto-runs on any PR touching a mutated module** (path-filtered to `[tool.mutmut].only_mutate` **and each module's own `tests/test_<stem>*.py`** — a naming-convention match, not a complete one: 257 of ~450 test files import a mutated module directly, so a complete trigger is effectively `tests/**`, i.e. a two-hour job on most PRs; the weekly run and the `mutation` label stay the complete checks — a PR that only weakens a detector test changes no production file, so the source-path entries alone never started the lane; both halves kept in sync by `tests/test_mutation_workflow_contract.py`), gating `--diff-scoped`: a surviving mutant in a function the branch changed fails, with no baseline needed. A test-only diff has no changed function to scope to, so such a run says it gated nothing rather than printing OK — that case is only checkable as drift, and when the trigger was a *detector test* — or the `mutation` label, which is documented as the complete check — the PR lane passes `--require-baseline` so it fails closed instead of going green on a run that checked nothing — **once `mutation-baseline.json` is committed**. Before that no run can answer drift, so the PR step gates the changed functions and emits a `Mutation drift not checked` warning instead of failing every such PR in two minutes. Also weekly (per-module baseline drift, `--require-baseline`; with no committed baseline the weekly run *records* one instead and uploads it as the `mutation-baseline` artifact for a human to commit) and on dispatch (record the baseline). The `mutation` label still forces a run on a PR the path filter misses. **Run cost:** with no baseline recorded, the PR run executes only the mutants of the `only_mutate` functions the branch changed (`--scope-run-to-functions`; without a baseline the diff-scoped gate is the only reader of any mutant's outcome, so nothing it reads is dropped — and touching a changelog fragment or test no longer forces a full run). A `--require-baseline` run fails before invoking mutmut when no baseline exists, instead of after the full run. Any run that must measure the whole population is split across 12 matrix shards (`--shard K/12`, a size-balanced partition of `only_mutate`'s *functions*, each shard gating its functions against the baseline's per-function counts and failing if any mutant mutmut produced belongs to no shard), rolled up under the single `mutmut (detector core)` check. The matrix is planned by the `resolve` job (`check_mutation_score.py --plan-shards 12`, the same scoping decision each shard takes, stopped before mutmut), so a run that is not split — a diff-scoped PR run, or a `--require-baseline` run that will fail fast — starts **one** shard runner, not twelve of which eleven only skipped. `[tool.mutmut]` excludes the `repo_scan` marker: those tests read the tree as text, which mutmut 3's runtime trampoline leaves identical for every mutant, so they cannot kill one (they run once in `ci.yml`'s `repo-scan-tests`); its stats pass runs only `tests/mutation_test_selection.txt` (the test files that can reach `only_mutate` code in-process, generated by `scripts/gen_mutation_test_selection.py`; a PR's own changed test files are appended for its run, and a changed `tests/` helper appends the test files importing it (`mutation_scope.helper_importers`) — it used to widen the stats pass to the whole ~50k-test suite, which made most PR runs hit mutmut's 5h45m timeout; a `conftest.py` change appends nothing, and the `selection-check` job verifies completeness on every full run and on PRs touching that machinery, in parallel with the shards); and it loads `scripts/mutmut_stable_param_ids.py`, without which pytest re-escapes explicit parametrize ids in mutmut's later in-process sessions and the clean run aborts on an id the stats pass recorded; a dispatch baseline recording merges the per-shard parts (`scripts/mutation_scope.py merge-baselines`, which refuses parts that do not partition the function units). `pyproject.toml` starts the lane only when `[tool.mutmut]`/`[tool.pytest]` changed (`mutation_scope.py pyproject-changed`), not on a dependency pin. |
| `reference-mode.yml` | No | **H5 under the production `ABICHECK_REFERENCE_MODE=1` switch** (design-hardening plan Phase 4): weekly, on dispatch, and on a PR labelled `reference-mode`. Runs the whole H5 harness (`tests/test_family_f5_optimization_reference.py`, every marker -- the binary, CastXML-header and environment-level cells included, so it installs CastXML) plus the H7 replay of the F5 mutants, three of which disable the switch in the cache wrapper, the thread budget and the disk-cache policy. `ABICHECK_MIN_EXECUTED` keeps a lane whose compiler or CastXML failed to install from passing on skips. Add the label to a PR that adds or changes a cache or pool. |
| `performance.yml` | Partially | Runs on PRs touching detector-core files; the `scaling` sweep is weekly/dispatch only. See `docs/contribute/performance.md` |
| `usecase-paths.yml` | No (informational) | Records which `abicheck` functions each automated scenario runs, on the PR base and head (`scripts/usecase_paths.py`), and writes the difference to the step summary: runs whose path changed, and functions no use case reaches any more. Weekly/dispatch adds the real-binary flows (`scripts/usecase_flows.yaml`) and publishes the importance ranking and the dead-code candidate list (`usecase_paths.py dead`). |
| `test-unique-coverage.yml` | No (informational) | Weekly and on dispatch. Three unit shards collect line coverage with per-test contexts. The merged data powers the unique-coverage ranking and, on dispatch, the detailed redundancy report (optional file glob). |
| `examples-validation.yml` | No | A PR runs one job (path-filtered): gcc and clang split the catalog between them (`validate_examples.py --slice`), then runtime smoke, build-source proof, owner/bundle/special-CLI lanes and the workflow walkthroughs. Weekly, on dispatch and with `ci:full`: the whole catalog on each compiler (`examples-clang` adds the clang Python API and header fallback), the release/stripped FP guard (`examples-reduced-evidence`) and the `full-example-matrix` collector. `integration.yml` runs every case through the gcc Python API; `catalog-nightly.yml` runs every artifact variant on three nights a week |
| `examples-validation-nightly.yml` | No | **Weekly** (Wednesday) + dispatch, despite the filename: the example catalog on the two architecture axes no PR lane covers — Linux AArch64 (gcc, clang; debug-headers gate + stripped-headers FP guard, each with `validate_examples.py --jobs 0`) and macOS arm64 (the only place the catalog runs on macOS — `macos.yml` runs `verify.py --only integration`, which `--ignore`s `tests/test_abi_examples.py`). Weekly because its findings are architecture/toolchain facts that persisted for weeks unacted-on at a daily cadence; dispatch it to re-check a fix |
| `eval-suite.yml` | No | **Claim: abicheck's own verdict on ~22 real conda-forge release pairs has not drifted** (`skills-src/evaluation/field/runner.py`, `manifest.yaml`'s `expect` is the last accepted verdict, not ground truth — contrast `real-library-corpus.yml`). Binary tier = one `.so` per package, `--fail-on-drift`, which prints each drifting row's finding kinds. Source tier = clone, configure and build the manifest's library `target` for the few entries with a `source:` block, then dump the built `.so` with its `public_headers` and the target's own compile DB at `--depth source`; `--fail-on-empty-source` fails only when no row captured complete L3/L4/L5 evidence on both sides. Weekly, dispatch (`tier`/`only` inputs), and PRs labelled `eval`. |
| `real-library-corpus.yml` | No | **Claim: abicheck's verdict agrees with *cited* ground truth on real conda-forge release pairs** (H6/F6, `skills-src/evaluation/validation/scripts/run_compat_corpus.py` over `data/compat_corpus.json`): every shared object both builds ship, compatible ⇒ no BREAKING/API_BREAK, incompatible ⇒ a BREAKING finding plus every documented kind, and per-kind non-breaking count drift against `data/compat_corpus_baseline.json` (report-only until recorded). **One job per corpus `library`** (`--library`, matrix pinned to the corpus file by `tests/test_real_library_corpus_matrix.py`), each `abicheck compare` bounded by `--compare-timeout` (45 min) so one slow library is recorded as "not evaluated" instead of starving the rest: the first header-aware serial run spent 93 min on one protobuf pair and was cancelled with six pairs never started. Weekly, dispatch, and PRs labelled `real-corpus`. |
| `realworld-validation.yml` | No (`continue-on-error`) | **Claim: the package/bundle path works on a real distro package.** Downloads Ubuntu's `zlib1g`/`zlib1g-dev` `.deb`s and self-compares them as packages (with and without `--contract public`, asserting a clean verdict, empty `bundle_findings` and a zero coverage exit contribution), plus an `abidiff` cross-check. Path-filtered to the package/bundle/contract owners it exercises, weekly, dispatch. |
| `integration.yml`'s `End-to-end demo (libz)` step (Linux leg) | Conditional (that workflow's `paths:`, which includes `scripts/demo_libz.py`) | **Claim: one real system library dumps with its real headers and its synthetic mutations classify correctly** (`python scripts/verify.py --profile full --only demo-libz --require-complete`, i.e. `scripts/demo_libz.py`). Formerly `ci.yml`'s always-on `e2e` job: the demo takes ~3 s, and as its own job it paid a full runner's apt/CastXML/pip setup on every PR. |
| `agentready.yml` | No (informational) | Runs the external AgentReady structural scanner: PR diff (PR comment + SARIF) and a `scan` on push to main; no cron (pinned tool, push already scans every main commit). Distinct from — and does not replace — `scripts/check_ai_readiness.py`, which enforces abicheck-specific invariants (ChangeKind partition, doc-count sync, import cycles, ...). See root `AGENTS.md`'s "AI-readiness gate" section. |
| `test-action.yml` | Yes, when `action/**`/`action.yml` or `abicheck/**` changes | PRs, weekly and dispatch. End-to-end composite-Action scenarios on **4 runners**: `test-action-scenarios` runs every `dependency-source: none` scenario (snapshot compares, SARIF/JSON, fail-on-breaking, severity, audit-only, extra-args, `--used-by`, `check-target`) as consecutive `uses: ./` steps on one ubuntu runner, each with its own assertion step and `if: !cancelled()` so one failure does not hide the rest; `test-dependency-source-conda-forge` keeps one runner per pixi toolchain (3 Linux cells, the macOS ones are in `macos.yml`; each installs a different toolchain onto `GITHUB_PATH`), with the versioning-policy/consumer-impact report scenarios riding the conda-forge cell. No roll-up summary job (nothing is merge-blocking; see the workflow's header comment). Separate runners only where isolation is the point — see the workflow's header comment and `action/AGENTS.md` |
| `bugfix-test-contract.yml` | Yes, on `fix:`/`perf:`/`security:` PRs | Structural half: a fix changing shipped code must change a test. Declared half: the PR body must answer the bug-fix test contract, plus any conditional the diff triggers. Bypass with the `skip-test-contract` label. See `scripts/check_bugfix_test_contract.py` for what each answer is for. |
| `gitleaks.yml` | Yes (guidance) | Secret scan of git history (gitleaks CLI, checksum-pinned): on a PR the commits it adds over `main`, on a push to `main` the whole history. False-positive classes live in `.gitleaks.toml` (mangled `_Z` symbols, Bazel action digests, recorded commit SHAs, the public LLVM key fingerprint); see the workflow's header for how to add one. |
| `publish.yml` / `pages.yml` | N/A (release/deploy only) | Not PR gates |

## Which event runs what

A runner-minute is spent where it can first find something (measurements:
`docs/contribute/plans/ci-cost-and-assurance.md`, Phase 8):

- **Pull request:** a sparse matrix. Every value of every axis (compiler,
  standard, header frontend, scenario) runs at least once; the products of
  axes do not. Label the PR `ci:full` to run them all.
- **Push to `main`:** only `ci.yml`'s canonical jobs, security, secret scan
  and pages. The PR tested the merge commit already.
- **Nightly:** the other operating systems, still sparse.
- **Weekly and dispatch:** the full products.

When you add a matrix, give a pull request a covering subset of it and put the
product in the weekly run. Tests marked `integration` or `slow` get that from
their `parametrize` axes (`tests/CLAUDE.md`, "Sparse matrix").

## Required-status-check configuration — `lint-and-types` required (2026-10-15)

**Decision (2026-10-15, merged as PR #1612): exactly one check gates merges into `main`: the
`lint-and-types` job in `.github/workflows/ci.yml`. No other check is
required.** This reverses the 2026-09 decision that `main` requires no status
checks. The maintainer decided that a lint, format, type or strict-docs
failure should block a merge, and accepts the cost of waiting for that one
job. It has no path filter, runs on every pull request to `main`, and has a
10-minute timeout.

What is enforced and how:

- `.github/branch-protection-ruleset.json` carries a `non_fast_forward` rule
  and a `required_status_checks` rule whose only context is
  `lint-and-types`. The check-run name equals the job id, because the job
  sets no `name:`.
- The Ruleset has a repository-admin bypass (`RepositoryRole`, admin) so an
  urgent merge is possible. This is a maintainer choice and can be removed.
- **Applying the JSON is an admin step.** No repository workflow applies it.
  Until a repository admin applies it, `main` does not enforce the check. The
  runbook is `.github/branch-protection-ruleset.md`.
- `tests/test_required_checks_governance.py` pins the required set to exactly
  `lint-and-types`, and asserts that the job still runs on every pull request.
  Changing the required set means changing the JSON, that test and this
  section together.
- The "Required vs. informational workflows" table below keeps its meaning as
  review guidance. Only `lint-and-types` is merge-blocking.
- The `docs-pr (required)` / `test-action (required)` bridge jobs and the
  `test-action summary` roll-up job stay removed. If another check is ever
  required, bridge a path-filtered workflow with a reusable-workflow call and
  ordinary `needs:`, never a sleep loop (plan
  `docs/contribute/plans/ci-cost-and-assurance.md`, Phase 1).
- `.github/workflows/verify-merge-checks.yml` stays removed. It is not needed
  to enforce the required check.

## Local equivalence (CLAUDE.md "M0-3")

`ci.yml`'s always-required jobs (`ai-readiness` — which includes the
ADR-061 architecture step — `fair-metadata`, `lint-and-types`, the
canonical `unit-tests` Linux/3.14 lane, and `packaging`, reproduced by the
`pr` profile's own `distribution-build` step) are reproducible through
`python scripts/verify.py --profile pr` — `tests/test_verify_profiles.py`
asserts the core `ci.yml` catalog stays in sync. **Don't add a new required
check without adding the matching `Step` to `scripts/verify.py`'s catalog** —
an agent that only runs the local `pr` profile and gets a clean result should
never be surprised by a required CI job it had no way to reproduce.

## Editing a workflow

- Prefer routing a new pass/fail gate through `scripts/verify.py` (add a
  `Step`, then call `python scripts/verify.py --profile <profile> --only
  <name>` from the job) over inlining a fresh raw command — see
  `scripts/CLAUDE.md`'s "Adding a new script" section.
- **Installing apt packages goes through
  `./.github/actions/install-system-deps`**, never a hand-written
  `sudo apt-get update && sudo apt-get install`. `apt-get update` fails as a
  *whole* when any configured source fails, and GitHub's runner images ship
  third-party vendor repositories (dl.google.com/linux/chrome-stable,
  packages.microsoft.com) that nothing in this repo installs from -- so an
  `update && install` chain aborts before `install` runs, and a Chrome index
  serving a stale `Packages.gz` takes out lanes that only wanted gcc. The
  shared action makes `update` advisory and `install` the gate, bounds and
  retries each attempt, and verifies afterwards that the packages really are
  installed. `tests/test_apt_install_hardening.py` executes that behaviour
  against a simulated apt and asserts the invariant over every workflow, so
  a re-hand-rolled `update && install` fails CI. A job that must add its own
  repository first (`clang-plugin.yml`) keeps its inline `apt-get`, but
  still absorbs `update`'s exit status with `||`.
- A job that checks the repo out into a subdirectory (`base/`, `head/`) has
  no repo at the workspace root for a `uses: ./...` path to resolve against;
  run the shared script directly instead (`bash
  head/.github/actions/install-system-deps/install.sh` with
  `INPUT_PACKAGES`), the same way those jobs already run
  `head/action/install-castxml.sh`.
- Every `uses:` of a third-party action is pinned to a commit SHA with the
  exact tag in a trailing comment (`actions/checkout@<sha>  # v6`), and every
  `actions/checkout` sets `persist-credentials: false` unless a later step in
  that job pushes with the checkout's token. `zizmor` enforces both, plus
  template injection, over-broad `permissions:` and cache poisoning in
  release jobs, through `verify.py`'s `workflow-audit` step in the required
  `lint-and-types` job (`python scripts/verify.py --profile pr --only
  workflow-audit` locally). A finding that is a deliberate exception gets an
  inline `# zizmor: ignore[<audit>]` on a line inside the finding's span,
  with the reason in a comment above it, not a weakened severity threshold.
- `CODEOWNERS` currently routes every path to one owner — it exists for
  auto-assignment, not differentiated review policy. Don't assume a
  `.github/`, release, or security-relevant change gets extra scrutiny by
  default; call it out explicitly in the PR description if it needs it.

## Issue/PR templates

`PULL_REQUEST_TEMPLATE.md` and `ISSUE_TEMPLATE/` are for humans and agents
opening PRs/issues against this repo — keep them free of anything that reads
as an instruction to an AI reviewer (this repo receives real automated
review traffic).

## Product invariants for CI integration

Local consequences of root `AGENTS.md`'s "Product decisions and change
routing" section for anything that runs abicheck from a workflow:

- **Shared semantics.** Equivalent *resolved* requests produce the same
  decision whether they came from the Action, a reusable workflow, the
  CLI, or the Python API; a workflow may add convenience (baseline
  resolution, PR comments, SARIF upload), never a second gate algorithm.
  Raw-input resolution still differs by front end today — the CLI and
  Action discover `.abicheck.yml` and apply `--profile`/`--pack`, a bare
  typed-API call does not — and full configuration-resolution parity is
  direction, not a shipped guarantee.
- **Partial scope is normal.** A matrix cell or a local run checks its own
  selected target/profile against the matching baseline member; other
  variants are out of scope, and an expected-but-missing artifact is an
  incompleteness signal (warn by default, block by configuration), never a
  fabricated removal.
- **Trusted baseline selection.** A baseline is chosen by identity and
  coordinates (`channel × target × profile`, digests), never by a moving
  "latest" without recording the exact resolved artifact.
- **Prebuilt consumers are inputs, not builds.** A consumer artifact
  supplied to a check is used as-is for static inspection; rebuilding or
  executing it is a separately designed, explicitly opted-in validation
  mode (ADR-060 remains deferred).
- **Structured outcomes only.** New decision semantics travel through the
  typed report/`ExitDecision` fields and Action outputs; never scrape log
  text to derive a verdict or a gate.

This section does not change the repository's own merge policy above,
which stays as recorded.
