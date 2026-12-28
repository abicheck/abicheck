# CI cost and assurance — closing the audit's remaining items

**Status:** Proposed. Phases 0 and 6 landed in PR #1240; Phase 2's platform-safe half landed as a follow-up; Phase 1 and Phase 7 landed 2026-09-30; Phase 8 landed 2026-12-23; Phase 9 landed 2026-12-24; Phases 3, 4 and 5 not started.

Origin: a CI audit that profiled this repository's workflows and found one
real product performance bug plus a family of *inert configuration* — settings
that read as careful and have no effect on the platform or path where nothing
fails to reveal them. Phase 0 closed the bug and four of those; this document
records what the audit found and left, each grounded in a measurement taken
against this repository rather than in the audit's own summary.

Two framings from the audit are load-bearing and carried forward here:

- **This is a public repository on standard GitHub-hosted runners.** The win is
  runner occupancy, queue congestion and developer waiting time — not a dollar
  figure. Applying private-repo minute rates here would produce a misleading
  number, and no phase below is justified on cost savings.
- **Reducing assurance is not an optimization.** Every phase must keep the
  same tests running, or say explicitly which capability moved to a scheduled
  owner and what detection delay that accepts.

## Phase 0 — landed (PR #1240)

| Finding | Fix |
|---|---|
| `read_snapshot_bytes` passed the gigabyte-scale safety *ceiling* to the allocator as a read *size* — reading an 8 KiB snapshot requested ~1 GiB. Invisible on Linux's overcommitting allocator; on Windows it is committed and zeroed, which is where the Windows CI wall clock was going (one stored-package parity test: 118.03s → 1.80s, assertions unchanged). | Chunked read preserving the single descriptor, the byte bound, and the one-byte overshoot |
| Six workflows grouped concurrency by `pull_request.number \|\| run_id`, so every `push` landed in its own group and `cancel-in-progress` could never cancel a superseded `main` run | Group by ref on `push`, `run_id` isolation kept for `schedule`/`workflow_dispatch` |
| Three path-filtered workflows omitted the infrastructure that decides *how* they run (`pyproject.toml`, composite actions, the scripts those actions execute) | Filters closed; dependency set derived from what each workflow executes |
| The macOS unit lane and the `slow` lane collected coverage no consumer ever read | Collection dropped, every test kept |
| `COVERAGE_CORE=sysmon` claimed "the same line+branch data" while silently falling back to CTracer | Claim corrected, disagreement asserted by a test |
| Attacker-controlled free text reaching a `run:` body was unguarded (both real sites already safe, nothing enforced it) | Repo-wide guard plus an executing attack and a control |

Each is registered as a bug class in `tests/regressions/manifest_tool_surface.py`.

## Phase 1 — replace the polling required-check bridges

**Measured.** `docs-pr (required)` polls up to **25 minutes** inside a 30-minute
job; `test-action (required)` polls up to **35 minutes** inside a 40-minute job.
Both occupy a runner doing nothing but waiting for another workflow. That is a
configured upper bound (60 runner-minutes), not a measured typical cost.

**Target.** Reusable workflows called at job level with ordinary `needs`
dependencies, plus one stable aggregate required check. The aggregate must
distinguish *intentionally unselected* from *unexpectedly missing*: a selected
job that is missing, skipped, cancelled or failed must not produce a green
aggregate. `test-action summary` implemented exactly that predicate and is the
model to follow; it was removed with nothing left to gate (see
`tests/test_required_checks_governance.py::TestTestActionHasNoRollUpJob`), so
recover it from git history if merge-blocking returns.

**Landed (2026-09-30) — by deletion.** The blocker recorded here ("changes
required-check names, needs a branch-protection update") dissolved when the
maintainer removed the `required_status_checks` rule altogether
(`.github/AGENTS.md`, "Required-status-check configuration"): with nothing
required, the two bridges gated nothing and only held a runner. Measured on
run 36642140703 (2026-09-29): `test-action (required)` queued 52.6 minutes
and then polled for 35.2. Both jobs are gone;
`tests/test_required_checks_governance.py` rejects any job that polls another
check in a sleep loop, and states the reusable-workflow design above as the
route if merge-blocking is ever re-enabled.

## Phase 2 — one owner for `test_cross_platform_integration.py`

**Measured, and this corrects the audit.** The generic selector
`pytest tests/ -m integration` collects **654** tests, of which **20** come from
`test_cross_platform_integration.py`; the dedicated native job collects exactly
those same 20. So the overlap is real and fully contained.

But the two jobs do **not** run on the same platforms:

| Job | Matrix |
|---|---|
| `integration-tests` (generic selector) | `ubuntu-24.04`, `macos-latest`, `windows-latest` |
| Native PE/Mach-O compare workflows (dedicated) | `macos-latest`, `windows-latest` |

> **Correction (2026-10-03, PR #1460):** every test in that file skips on
> Linux (each needs Apple clang or MinGW gcc), so the Linux leg never executed
> them — 20 skipped, 0 run. The file is now `verify.py`'s `native-compare`
> step on macOS/Windows only, and the integration step excludes it everywhere.

The audit recommended giving the file to the dedicated native jobs. Doing that
as stated would **silently drop Linux execution of those 20 tests**, because the
dedicated job has no Linux lane. The genuine duplication is macOS and Windows
only.

**Landed** (the first of the two options). The generic integration step was
split per OS: Linux keeps the file, macOS and Windows exclude it and leave it
to the dedicated job. Platform coverage is unchanged — the file still runs
everywhere it ran before, once.

This phase originally said to measure executed IDs per platform first, because
`ABICHECK_MIN_EXECUTED` gates the executed count and *collected* is not
*executed*. Reading the floors settled it without that measurement: the two
lanes that now exclude the file sit at a `'1'` floor (macOS and Windows, both
"> 0" guards against a missing toolchain), so dropping 20 tests from a
selection that still collects hundreds cannot trip them, and Linux — the only
lane with a real floor, `'20'` against a known ~195 — is untouched. The
caution was warranted in general and did not apply here.

The same split fixed a second defect in the same step, found by the guard
written for Phase 0's own known gap: the step collected
`coverage-integration.xml` on Linux *and* macOS while the Codecov upload is
gated to `ubuntu-24.04`, so macOS paid ~60% instrumentation overhead for a
report nobody read. Same class as the two sites Phase 0 fixed by inspection,
and the one it missed.

## Phase 3 — make the coverage-core request live, or retire it

**Measured.** `COVERAGE_CORE=sysmon` cannot take effect while
`[tool.coverage.run] branch = true` applies and the interpreter is below 3.14:
coverage.py warns and falls back to CTracer. Verified on this repository's own
interpreter. Phase 0 documented the disagreement rather than resolving it.

**Target.** Move the canonical coverage lane to Python 3.14, where
sys.monitoring measures branches, then verify the engine actually selected and
compare the produced reports. The 80% branch-coverage floor stays unchanged.

**Blocked on a project decision.** The canonical Python is a repository
contract: `repo_facts.json`'s `canonical_python`, the `ai-readiness` job's pin,
and `AGENTS.md`'s own statement of which interpreter to develop against all
move together. `tests/test_coverage_core_effectiveness.py` will report the
change automatically once the lane moves.

## Phase 4 — consolidate the Action's semantic scenarios

**Measured.** `test-action.yml` defines ~20 jobs, **19** of which invoke
`uses: ./` — each allocating a runner and installing the Action to exercise one
semantic scenario (compatible/breaking, additions, severity, report formats,
exit codes).

**Target.** Separate *installation coverage* (clean environments, dependency
sources, toolchains, native platforms — genuinely needs separate jobs) from
*semantic coverage* (the cross-product of verdicts and outputs — can run in
fewer prepared environments).

**Caveat the audit itself flags, and it is decisive:** the Action installs
unconditionally, so merging repeated `uses: ./` invocations into one job does
**not** by itself remove the install work. Any consolidation has to address
that explicitly or it will move jobs around for no gain.

## Phase 5 — bound the mutation schedule

**Measured.** The scheduled mutation job carries `timeout-minutes: 355`, after a
recorded 240-minute overrun. The PR lane is already diff-scoped
(`--scope-run-to-diff`); its cost was mutmut's stats pass over the whole test
selection (~50 minutes, even for a diff with no mutant), so it now tries the
test files that import the changed module first
(`scripts/mutation_quick_pass.py`, measured 54 min -> 1.4 min on one PR).

**Target.** Bounded, disjoint mutant shards with complete receipts before any
baseline is accepted or published. `--require-baseline` already refuses to let a
run that gated nothing exit 0, and an unresolved run is a *failed measurement*
rather than zero survivors; sharding must preserve both.

**Not benchmarked** — by the audit or here. Needs measurement before design.

## Phase 6 — restore a vision-aligned performance guard

**Measured.** `tests/test_performance.py` benchmarks `compare()` over in-memory
snapshot pairs. The deleted `tests/test_perf_binary_scan.py` guarded something
different: the **CLI end-to-end** path at `--depth binary` / `--depth headers`
against a real artifact. It went away with the `scan` command, and `ci.yml`'s
own comment already records the absence of a `compare`-side equivalent as a
tracked capability gap.

**Landed** (`tests/test_perf_compare_depth_scaling.py`). Both depths are
exercised through the real CLI against compiled ELF fixtures, guarding the
pipeline rather than reviving tests for a retired command.

It asserts a *scaling exponent* rather than a wall-clock ceiling, following
`_perf_scaling.py`, which exists because fixed per-run time bounds on a shared
runner flaked an unregressed `main`. Measured when written: `--depth binary`
costs 0.36s at n=500 and 1.50s at n=2000 — 4.15x for 4x the input. A
non-vacuity precondition fails the test if fixed overhead ever starts
dominating, since the exponent would then tend to zero and pass while
measuring nothing; that predicate cannot fire under today's in-process
harness (~27ms of overhead), so it is exercised directly rather than left as
an assertion nobody has seen hold.

## Phase 7 — queueing, the critical path, and work done once per OS

**Measured** (run 36642140703, 2026-09-29, a PR push while four other PRs
were also running CI). The run took 101 minutes. Every one of its 21 CI jobs
waited **24–54 minutes in the queue** before starting — including jobs that
then ran for 12 seconds — and trivial workflows (changelog fragment check,
dependency review) took ~30 minutes of wall clock for seconds of work. A
single PR push starts roughly 60 jobs across 14 workflows, so a handful of
concurrent PRs saturate the account's concurrent-runner limit, and macOS's
much smaller pool worst of all. Of the running time, the canonical
coverage-collecting unit lane was the critical path: **33m29s** for 58,803
tests on a 4-core runner (it measured 13m23s on 2026-08-29).

That lane's slowest-25 list was dominated not by behaviour tests but by
whole-tree structural scans (`fact_field_readers` 129s, `fact_detector_misuse`
124s, `subprocess_bash_is_resolved` 81s + 46s + 28s, the encoding scan 73s,
...). Each ran three times per push — Linux under coverage tracing, macOS,
Windows — although its result depends only on the committed tree.

**Landed:**

| Change | Effect |
|---|---|
| `repo_scan` marker on 31 whole-tree scan test functions (selected from measured durations, each confirmed to walk the committed tree); excluded from every unit leg; run once, uninstrumented, by the new `repo-scan-tests` job (`verify.py --only repo-scan-tests`) | ~2 minutes once instead of ~15 CPU-minutes per leg ×3; same tests, same PR |
| Canonical lane split into three `pytest --shard=K/3` jobs (`tests/pytest_shards.py`: whole files, LPT by test count, order-independent — property-tested) plus a `unit-tests-coverage` fan-in that combines the data and enforces the 80% floor once | Same selection, same floor, critical path divided; a missing shard fails the fan-in's explicit count check |
| Four scale tests (≥35s each on CI) moved to the `slow` lane, which runs on every PR | Off the critical path; still run per PR |
| `packaging (ubuntu-latest)` removed | It ran `build` + `twine check`, which `fair-metadata`'s `distribution-build` step already runs on Linux in the same workflow; the Windows leg stays |
| The two polling bridges deleted (Phase 1) | Two fewer runners held per PR, up to 60 runner-minutes |
| macOS/Windows full unit legs run on `main` pushes, schedule/dispatch, and PRs labelled `ci:full` — not every PR push (maintainer decision, 2026-09-30). The 3.15 and 3.15t lanes were in this row too; from 2026-10-11 they ran the full fast suite on every PR, alongside 3.11 (maintainer decision, after a 3.15-only serialization break went unnoticed on the `ci:full`-only smoke leg); Phase 8 narrows that to one 3.15t job | The ~27-minute legs on the scarcest runner pools stop competing on every push. **Moved detection point, stated:** a macOS/Windows-only unit regression now surfaces on the first `main` run after merge unless the PR carries `ci:full`. The native PE/Mach-O compare jobs and the macOS/Windows integration legs still run on every PR |

**Considered and not landed here**, each for a stated reason:

- *examples-validation's clang half on PRs.* Its merge and
  `full-example-matrix` collectors require both toolchains' artifacts, so
  gating one half cascades through three downstream jobs; needs its own
  change to the collectors. The `agentready` PR diff also stays: it exists
  only to comment on PRs.
- *`needs: lint-and-types` in front of the heavy matrices.* It saves runners
  only on pushes that fail lint, and on a saturated pool it adds a second
  queue wait to every push that passes — the common case. Not landed.
- *Letting a non-`performance` label skip `performance.yml`.* Adding any label
  re-runs that lane; the fix needs `github.event.label`, which
  `tests/test_classify_perf_paths.py` deliberately bans from the workflow for
  a separate, real bug. Needs its own design, not a local exception.
- *Larger or self-hosted runners.* An account-level decision.

## Phase 8 — a sparse matrix on pull requests

**Goal.** One third of the CI load, by removing repeated and combinatorial
work rather than scenarios.

**Measured** (runner-minutes from the Actions API, 2026-12): a pull request
push cost about 756, a push to `main` about 800, and the scheduled runs about
320 a day. With ~14.5 full PR runs and ~5.5 pushes a day that is ~15,000 a
day. Two causes explain most of it:

- **Products of axes.** Every compiler × standard × header frontend × scenario
  cell ran on every PR, on every operating system. Removing cells that repeat
  every axis value already seen took the Linux integration tests from 632 to
  266 CPU-minutes, with every parameter value still used.
- **The same commit twice.** A push to `main` repeated the lanes the PR had
  just run on the same merge commit.

| Workflow | PR before (average) | PR #2406's last push (measured) | What changed |
|---|---|---|---|
| Integration | 269 | 95, plus ~4 for macOS | Covering subset of each matrix; 6 → 3 Linux shards; macOS/Windows run the platform-dependent files; the DPC++ job moved to `sycl.yml` with its own path filter; no per-subprocess coverage tracing |
| Formal | 108 | 46 | Each standard on one compiler, each header backend in one job; single-threaded witnesses run one per CPU; the Lean build is reused when no Lean source changed |
| Python compatibility | 76 | 17 | Half the suite's files on 3.15t, chosen by PR number, instead of the full suite on both 3.15 builds; wheel smoke on 3.11 and 3.15 |
| CI | 66 | 67 | `slow` tests use the sparse matrix and no longer repeat `integration` ones |
| Examples | 40 | 9 | gcc and clang split the catalog; reduced-debug variants and the full collector run weekly |
| AbiForge matrices | 23 | 1 | A campaign runs on a PR that changes its test |
| Performance | 23 | 30 | The scaling sweep is weekly; the PR-against-base gates stay |
| Push to `main` | 800 | 76 | Only the canonical CI jobs |

That push touched nearly every path filter and measured 306 minutes, 16 of them
for the DPC++ lane that ordinary pull requests no longer start, with the macOS
jobs still queued. The table does not include the cuts described below, which
came later. Weighted by how often each path filter fires, a pull request was
expected to average about 265 and a day about 4,700, against ~15,000 before;
that average is an estimate, not a measurement.

The header-graph gate spent 13 of the Performance workflow's 28 minutes, nearly
all of it probing memory at three sizes on both sides. A pull request now probes
one size (`--memory-sizes 100`) and the weekly trend all three. The replay of
historical mutants, which checks the test harnesses rather than the product, and
the partition check over the whole fast suite moved to the nightly run. The slow
job skips the Action wrapper tests on the same condition as the unit job.

The 3.15t job then went from half the suite's files to a quarter. Integration
tests that repeated something else moved to the full run: the full-space formal
batches whose reduced set covers every class, the example smoke that
`examples-validation.yml` also runs, and two runs of the performance suites.

The TLA+ jobs moved from `formal-lean.yml` to `formal-tla.yml`, which has paths
of its own: 20 of 21 recent pull requests started them and none changed a model
or the policy code it describes.

Each `abicheck` command a test runs used to import the CLI again, most of a
small command's time. The sparse Linux run now forks each command from one
process that has imported it (`abiforge/checkers/warm_cli.py`): 217 C ABI witnesses
took 7m47s instead of 15m17s on the same 4-worker machine, with the same
results. The weekly full run still starts plain interpreters.

Lanes that repeated another lane went as well: the nightly Linux integration
run (each pull request already runs it on top of `main`), the per-PR GCC 13
and Clang 18 legs (`integration.yml` uses both), and the nightly rerun of the
canonical unit jobs.

The last push of #2414, with those cuts, measured 278 minutes without the macOS
integration job, 19 of them for the DPC++ lane.

What followed it:

- The macOS jobs moved to `macos.yml`, which 9 of the last 40 merged changes
  would have started instead of all 40. Each ran for one or two minutes after
  waiting up to two hours for a runner.
- `formal-lean.yml` stopped replaying its language witnesses with Clang on pull
  requests, for C++20 and for C++26 with CastXML. `integration.yml` has a test
  that calls the same replay with the same compiler for most of them.
  `integration.yml` now also starts for a change to `formal/**/*.py`, so that
  the replay runs whenever the witness changes.
- `clang-latest.yml` and `sycl.yml` never set `ABICHECK_TEST_MATRIX`, so they ran
  the full matrix on every pull request. `tests/test_sparse_ci_lanes.py` now
  requires it of every pull request lane whose tests the matrix thins.
- The full replay that checks the preselected L2 layouts is weekly, and the two
  L2 calibration jobs share a runner.

Two more cuts were examined and rejected. Selecting integration tests by the
import graph saves nothing: 57 of the last 60 merged changes reach every test,
through the product or the shared harness. The edit corpus is already at one
cell per operator and outcome.

**The mechanism.** `ABICHECK_TEST_MATRIX=sparse`
(`tests/pytest_sparse_matrix.py`) keeps a covering subset of each
`integration`/`slow` test's parameters: every value of every axis appears in
at least one kept cell. The unit lane is never thinned. The edit corpus uses
the same rule and still has to meet the ledger's `pr` verified-kind floor, so
a change kind cannot drop out unnoticed.

**Time spent without checking anything** went next:

- A command a test starts spent most of its time importing the CLI. The unit
  lane of a pull request now uses the warm server that the sparse integration
  run had, `abiforge`'s own checkers go through it, and an environment that
  keeps coming back but differs at interpreter start-up (`LC_ALL=C` in most
  witnesses) gets a server of its own instead of a cold start. `main` and
  `ci:full` still start every command cold.
- The structural gates run four at a time (`verify.py --jobs`), except the ones
  that measure time or already use every core.
- A whole-tree scan reads a file's text for the word its finding must contain
  before it parses the file.

**Moved detection points, stated:**

- A failure that needs one particular *pair* of values (this compiler with
  that standard) surfaces in the weekly run, or on the PR with `ci:full`.
- A Windows-only regression outside the platform-dependent files surfaces
  nightly. It used to surface on the next `main` push.
- A macOS-only regression from a change outside the paths in `macos.yml`
  surfaces nightly, and one in the Action's macOS install weekly.
- A language witness that no integration test replays, and that breaks with Clang
  before C++26 only, surfaces weekly.
- Two PRs that pass alone and break integration together surface on the next
  PR, which runs on top of both.
- An Action wrapper test that breaks through a change outside the paths in
  `tests/pr_unit_selection.py` surfaces on the push to `main`. Those tests are
  over a third of the unit suite and about a quarter of pull requests touch
  what they check.
- A 3.15 regression that touches only the files this PR's quarter leaves out, or
  that 3.15t does not share, surfaces on a later PR or weekly. This narrows
  the 2026-10-11 decision to run both builds in full on every PR.
- A finding that only reduced debug information shows surfaces in the nightly
  catalog run.

## Explicitly not pursued

**Adding Python 3.10 to the unit matrix.** *Superseded (2026-09-25): the floor
was raised to 3.11 and `python-compat.yml` now smoke-tests every non-canonical
supported interpreter; the full suite runs on 3.13 only.* Original note: `pyproject.toml` advertises
`requires-python = ">=3.10"` while the matrix starts at 3.12, so the advertised
floor is tested by nothing. The audit recommended adding the oldest supported
interpreter. Reviewed and declined (2026-09-12): `AGENTS.md` documents the
3.12/3.13/3.14 set as a deliberate choice, and adding a lane runs against this
document's own purpose. The gap is therefore **accepted, not closed** — recorded
here so it is not rediscovered as an oversight. Reversing it means either
testing the floor or raising `requires-python`; both are packaging decisions.

## Phase 9 — each pull request takes a third of the long lists

**Goal.** About 130 runner-minutes for a pull request that starts every lane;
the last one before this phase measured 228.

The sparse matrix keeps every value of every axis, so the edit corpus and the
catalog sweeps still ran hundreds of cells per push. Now
`ABICHECK_TEST_SLICE=<PR number>/3` (`tests/pytest_pr_slice.py`) leaves a pull
request one third of each list longer than three cells, and one third of the
133 single tests that take 15 s or more. Short lists, unit tests (until Phase 10), the parity
tests and every test file the pull request changes run whole.

| Lane | On a pull request | All of it |
|---|---|---|
| Integration (Linux), slow | a third of the long lists; the C ABI witnesses in one PR of three | nightly |
| SYCL, newest clang | a third of the long lists | weekly |
| Language and C++26 witnesses | one command in three, all when an experiment changes | weekly |
| Examples | a quarter (an eighth since Phase 10) with gcc and another with clang, all when an example changes | weekly |
| 3.15t | an eighth of the files | weekly |
| Action shell tests, when only what they read through the CLI changed | a third | push to `main` |

The newest-clang lane also moved from Python 3.13 to 3.14, whose coverage adds
about a tenth to a dump's CPU time where 3.13's multiplies it by 2.6.

**What this gives up.** A regression that only a cell outside the pull
request's third shows is found by one of the next two pull requests or by the
scheduled run, after the merge. The nightly Linux integration run, dropped in Phase 8 as a
repeat, is back for that reason. The `pr` and `sycl` floors of the edit corpus
need the whole corpus, so they now hold on the scheduled runs, and a pull
request only reports its coverage. The `ci:full` label still runs everything.

## Phase 10 — the slow tests of every lane take turns

**Goal.** The same 130 minutes, which Phase 9 missed: the first ordinary product
pull request after it had used 146 with four jobs still running.

Its recorded durations put the time in few tests. In the unit shards 502 of
41365 test functions took 4372 of 5849 worker-seconds, and in two of the three
integration shards three edit-corpus tests took 2566 of 6397. So:

- `tests/rotating_tests.json` lists every test that takes 2 s or more over all
  its cells (it was 15 s, integration only), and unit tests are in it. A listed
  test with more than three cells is cut into thirds, a shorter one runs whole
  in one pull request of three.
- The edit corpora are cut into sixths. A cell is two full dumps and a compare.
- The call-count budgets always run: a change that moves one must record it.

A local run of the unit suite without the Action tests keeps 1960-2068 of its
3596 worker-seconds and 96-97% of its tests in each part.

- The examples run in eighths per compiler instead of quarters.
- The PR-vs-base performance gate measures sizes 1000 and 2000 for time and 2000
  for memory. The full-CLI lane no longer sweeps head once before base: the gate
  never read that sweep.
- `tests/test_cold_import.py` imports each module in a fork of a process that
  holds only third-party and standard modules, in place of a new interpreter
  per module: 135 s to 55 s.

**What this gives up.** The same as Phase 9, now for unit tests over 2 s too:
the push to `main` runs all of them, and the slow ones run nightly. A slowdown
that shows only at size 500 is no longer gated.

## Phase 11 — the campaign jobs take turns

**Goal.** Less load from all pull requests together, not only from one run. The
last thousand runs before this phase used 4501 runner-minutes on pull requests.
Of these, `Compatibility assurance` took 478 and `formal (Lean / TLA+)` 466, and
three integration shards that hung until their limit 377.

- A pull request runs the jobs of `formal-lean.yml` and
  `compatibility-assurance.yml` whose own files it changes, and one more in turn
  by its number (`tests/pr_job_turns.py`). A change under `formal/` or
  `research/standard-space/`, or to the workflow itself, runs them all.
- `compatibility-assurance.yml` cancels the run of a superseded push, as every
  other pull-request workflow does.
- Its test files run in the unit and integration jobs of the same pull request,
  so there it no longer repeats them. Its certificates job did nothing else.
- The integration tests of a pull request stop after 45 minutes instead of 120.

**What this gives up.** A campaign failure can surface in a later pull request,
in the daily run of `Compatibility assurance` or in the weekly formal run.

## Phase 12 — one parse per source, one measurement per pull request

**Goal.** An ordinary pull request in 130 runner-minutes. The last run before
this phase used 190, of which 48 were the campaign jobs that it ran because it
changed their workflows.

- The `repo_scan` tests parsed some 5,000 sources 113,000 times. They and the
  usage, test-quality and architecture gates now share one tree per source
  (`scripts/shared_ast.py`). On four cores the tests take 138 s, not 217.
- `tests/test_cold_import.py` forks after the packages around a module are
  imported, which Python does first in any case: 20 s, not 56.
- The three PR-vs-base measurements of `performance.yml` take turns, and a daily
  run compares `main` with the commit of the previous daily run
  (`scripts/classify_perf_paths.py`, `MEASUREMENTS`).

**What this gives up.** A slowdown that the turn of its pull request did not
measure is found by the next daily run, among the commits since the one before.
Scheduled runs here start up to 20 hours late, so that can take two days. The
call-count and complexity gates still run on every pull request.

## Phase 13 — no expensive standard header in a broad test library

**Goal.** Less time per cell. Integration was still the largest part of a pull
request: about 100 minutes of test time over its three Linux shards.

- One `#include <functional>`, added for one operator, made every edit-corpus cell
  on `cxx_more`, the most used C++ library, read the standard library: 14 s to
  build and dump one side, not 1.2 s. The two `std::function` operators now have
  their own library, `cxx_callback`. The same slice of the corpora takes 61 s on
  four cores, not 314.
  `test_only_dedicated_seeds_include_an_expensive_standard_header` keeps it so.
- The stored-checkout test uses `<utility>` in place of `<memory>`: 12 s, not 45.
  Both versions fail in the same way on the commit before the fix they guard.
- The `reference` cells of the callable-alias tests replay every row to certify the
  `lean` selection. Pull requests and the nightly run keep `lean`, on both header
  backends.

The recorded test seconds of one pull request go from 5970 to about 4280.

**What this gives up.** A `lean` selection that stops standing for the full one is
found by the weekly run.

## Phase 11 — run the Action's shell tests for changes they can see

**Goal.** The same 130 minutes: pull request #2440, a product fix, used 142.

In its unit shards the shell tests of the Action took 2507 of 5728
worker-seconds, although it changed nothing they read. It had edited
`mutation.yml`, which was missing from a hand-written list of this repository's
own workflows. Of the last 60 merged pull requests 22 ran all of these tests,
most for a change to the Action and the rest for reasons of this kind.

- `tests/pr_unit_selection.py` keeps no such list. A workflow, a script or a
  test helper triggers those tests when one of them, or the Action, names or
  imports it. The one test that scans every workflow runs when any changes. Over
  the same 60 pull requests, 16 run all of the shell tests, 8 a third and 36
  none (before: 22, 14 and 24).
- A change to the pull request comment (`abicheck/pr_comment*.py`) runs a third
  of them, like any other report they read through the CLI.
- `tests/rotating_tests.json` is refreshed from a push to `main` and a nightly
  integration run. On `main`'s recorded durations, a pull request that the shell
  tests cannot see keeps 2220-2356 worker-seconds of the unit suite, against
  4220-4320 when they all ran.
- `repo_facts.json` no longer counts the unit tests. Nothing read the number, a
  difference was only a warning, and collecting the suite for it held the
  `ai-readiness` job for 75 s with every core.

**What this gives up.** An Action test that depends on a workflow or a script
without naming it is left to the push on `main`. A test added to the rotating
list runs in one pull request of three and on every push.

## Phase 12 — a closed pull request stops using runners

**Measured.** Over the last 40 merged pull requests, their own runs used 6422
runner-minutes after the merge, 160 for each: about one more full run. Eight of
the last 15 used none, because they were merged when their run was over; the
waste is largest when many are merged while the queue is long.

Every workflow that costs more than a minute or two now also starts on the
`closed` event. Its concurrency group cancels the unfinished run, and each job
has the condition `github.event.action != 'closed'`, so the new run starts none.
A separate job that calls the cancel API would need a runner itself, and would
wait for it in the queue that it is meant to shorten.

**What this gives up.** The results that arrived after a merge. The push to
`main` runs the unit tests again; an integration failure on a pull request that
was merged early surfaces in the nightly run.

## Phase 14 — a test takes its turn by what it costs

**Measured.** Integration took 52 to 57 of a pull request's 159 to 199
runner-minutes, 134 to 155 minutes of test time on four cores. Of the 524 minutes
that a nightly run now holds, 310 are in tests of more than two minutes each,
which a pull request ran a third of like any other.

- `tests/rotating_tests.json` records the seconds of each test. A test over 30 s
  is cut into as many parts as leave 10 s for one pull request, at most 24. This
  replaces the fixed sixth of the edit corpora. Cheaper tests keep their third.
- `tests/test_sycl_evolution.py` built the same three namespace pairs again for
  each of eight shapes, and gave abicheck two headers where one includes the
  other, so that it parsed each side in both orders. The 22 pairs that remain take
  about 20 s each; one shape took 180 to 299 s.
- A pull request's part now fits in two Linux shards, which saves the setup of a
  third. The nightly and full runs keep three.
- The shard weights count each test at the part that one pull request runs.

By the recorded times a pull request runs about 72 minutes of integration test
time.

**What this gives up.** A cell of the most expensive lists runs in one pull request
of 24, and every night on `main`. A failure there can come from any pull request of
that day.

## Phase 15 — SYCL, Lean and the repository scans

**Measured.** On one pull request the `sycl` job took 12 minutes, the Lean job 10
and `ai-readiness` 10, of 127.

- The Lean job compiles and evaluates the models under `formal/`, and nothing of
  abicheck. It runs when its inputs change; its turn on any other pull request
  repeated the result of `main`. A change to a `formal/**/*.md` file starts no job.
- `api_pairs.csv` took 109 of the 118 s that the exports need on four cores. It is
  printed by a compiled program now, in 16 s with the build.
- In the SYCL lane the single tests take turns of three as the long lists do.
  The lane records its durations, and the long lists are cut by them: the SDK
  declarations and the declared edits were 20 of its 34 minutes of test time.
- `test-quality`, `test-assertion-density` and `test-change-symbol-typed` judge
  each test file by itself, so a pull request asks them about the files it changes.
- The scans for readers of fact fields and for compared facts ran twice in the same
  job, as a gate and as a test. The gate stays, and reports a stale exemption.
- Whether every module names the markers of its tests took a collection of the whole
  suite, 69 s. Each collection checks it for the tests that it collects anyway.
- The repository scans run in two processes. Each keeps the parsed tree, and four do
  not have the memory for it: 97 s on two against 162 s on four, for 221 and 599
  seconds of processor time.

The weekly SYCL run failed: its floor held `TEMPLATE_PARAM_TYPE_CHANGED`, which no
SYCL edit expects since one edit gives one finding (#2435).

**What this gives up.** A single SYCL test runs in one of three pull requests that
touch SYCL and a cell of the longest lists in one of 24; every one runs each week.

## Phase 16 — the scheduled runs take turns

**Measured.** On Sunday 27 December the schedules held runners for 1560 minutes,
as much as ten pull requests. The edit corpus ran its nightly tier and its weekly
one, and none of the weekly shards was half done when its runner was lost: the
whole tier takes about 15 hours. A night of integration tests was 479 minutes of
test time on Linux and 354 on Windows, most of it the same lists every night.

| Schedule | Before | After |
|---|---|---|
| Edit corpus, nightly tier | whole, seven nights | half on five nights, whole on Saturday, none on Sunday |
| Edit corpus, weekly tier | whole | a quarter |
| Integration, Linux, Windows and macOS | the whole sparse matrix | the long and slow lists over six nights |
| Integration, full matrix | whole | a quarter of each long list |
| Unit tests on Windows and macOS | both every night | one system a night |
| Catalog in every artifact variant | every night | three nights a week |
| Toolchain canaries | the full matrix, in twelve jobs | the sparse one with a quarter of the long lists, in six |

By the recorded times a night runs about 118 minutes of Linux integration test time
and 125 of Windows.

- The slices of `tests/pytest_pr_slice.py` count days (`day/2`) or weeks (`week/4`)
  there, so no list depends on which run numbers a schedule happens to get. The
  count leaves out the Sundays, so a part comes back after exactly a week.
- The nightly edit corpus draws a new covering array every night, so half of it is
  still new cells. The stripped cells, the same every night, complete in two.
- The coverage floors need a whole tier. Saturday holds the `nightly` one, Sunday
  the `pr` one: the weekly part keeps that tier's three test files whole. A part of
  a tier is still checked against the space model (`--check-space`).
- A dispatch runs what no schedule does at once: every shard of a tier, the canary's
  full matrix (`matrix: full`), and the sparse integration lists whole
  (`matrix: sparse`), from which the recorded times are refreshed. The tracking
  issues ask for the failed test or cell itself to pass, not for any green run.

**What this gives up.** Time to notice. A cell of an expensive list can fail up to a
week after the merge that broke it, a platform-only unit failure up to three nights
after, and a combination that only the full matrix holds up to four weeks after. A
rerun on a later day takes that day's part, so it can be green without having run
the test that failed.
