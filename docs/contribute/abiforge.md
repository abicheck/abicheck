---
doc_type: contributor
audience:
  - contributor
level: intermediate
lifecycle: active
generated: false
depends_on:
  - abiforge/coverage.py
  - abiforge/coverage_scope.py
  - abiforge/coverage_ledger.json
  - abiforge/model
  - abiforge/operators
  - .github/workflows/integration.yml
  - .github/workflows/edit-corpus-tiers.yml
  - .github/workflows/abiforge-matrices.yml
  - tests/test_abi_edit_corpus.py
---

# ABIForge

ABIForge tests ABI checkers against controlled changes to C and C++ libraries.
A seed supplies a small library. An edit operator changes one aspect of its
interface and declares the expected findings and verdict range. The harness
builds both versions and compares the checker's answer with that expectation.
Where a case provides a consumer, compiling or running it supplies an
independent observation of the effect on callers.

See the [compatibility basis and work queue](plans/abiforge-compatibility-basis.md)
for the Lean-selected C and C++ witnesses, evidence boundaries and
assignments for native and foreign consumers.

## How generation works

1. The model defines the supported space: language and dialect, construct
   and edit class, build and consumer toolchains, build options, and available
   evidence. It records why a combination is infeasible, such as concepts
   before C++20.
2. A seed provides a small compilable library. An operator changes a
   declaration, definition, or build input in the candidate and declares the
   expected outcome. Exact assertions can pin the entity, member, old and new
   values, and finding count within a stated scope.
3. The runner builds and extracts both versions using the cell's
   configuration, then compares the findings and verdict through a checker
   adapter. A client probe, where provided, can exercise a rebuilt caller or
   run an unchanged caller against the candidate. No-op and compatible
   controls check for spurious findings.
4. Receipts record the configuration, expectations and observations.
   Missing prerequisites can leave a cell `unavailable`. Insufficient
   evidence for an exact claim is `evidence-limited`. Known mismatches are
   tracked as strict expected failures with reasons.

## What coverage means

| Coverage measure | What it establishes | Where to look for gaps |
| --- | --- | --- |
| Edit-model coverage | Every edit class currently in the bounded model has a generator. Lean supplies exhaustive enumeration for the modeled record-layout fragment. | The ledger's `edit_classes_without_operator` and the [formal boundaries](https://github.com/abicheck/abicheck/blob/main/formal/README.md#boundaries). |
| Declared finding coverage | Operators declare which `ChangeKind` values they intend to exercise. | The ledger lists `declared_uncovered` (currently `FOREIGN_INCLUDE_REMOVED`), policy-derived kinds, and out-of-scope buckets. |
| Verified finding coverage | Successful observations uphold a per-tier floor. A declared expectation or an unavailable run supplies no verified coverage. | Compare a run's report to `verified_floor` in the ledger and check the [known mismatches](https://github.com/abicheck/abicheck/blob/main/abiforge/known.py). |
| Configuration coverage | Fixed PR configurations exercise the core corpus. Scheduled tiers use covering arrays across feasible configurations. | Inspect per-axis coverage and uncovered feasible points in the report. Full compiler-option campaigns have their own explicitly bounded domains. |

The [coverage ledger](https://github.com/abicheck/abicheck/blob/main/abiforge/coverage_ledger.json)
and [scope definitions](https://github.com/abicheck/abicheck/blob/main/abiforge/coverage_scope.py)
describe the core Linux ELF edit corpus. For example, stripped binaries
expose fewer facts than builds with matching debug information and headers.
PE/COFF, Mach-O, wheels, multi-library releases, and kernel module ABI are
outside this core ledger. Separate campaigns and catalog fixtures cover
parts of that space, including the wheel example below. Device execution
requires its own SYCL evidence.

The [integration workflow](https://github.com/abicheck/abicheck/blob/main/.github/workflows/integration.yml)
merges PR-tier Linux receipts before checking the floor. The
[scheduled tiers](https://github.com/abicheck/abicheck/blob/main/.github/workflows/edit-corpus-tiers.yml)
publish merged summaries. The
[compiler-option matrices](https://github.com/abicheck/abicheck/blob/main/.github/workflows/abiforge-matrices.yml)
run weekly, on dispatch, and selectively on PRs.

SYCL kinds are in the corpus scope, and ten of the thirteen are generated without a SYCL toolchain. The [SYCL coverage plan](plans/abiforge-sycl-coverage.md) lists the constructs and the remaining steps.

## Add a case or scenario

- For a concrete ABI/API regression, add a fixture under `catalog/cases/`
  and record its expected verdict and applicable findings in
  `catalog/ground_truth.json`. Add its taxonomy entry and regenerate the
  example pages with `python scripts/gen_examples_docs.py`. See the
  [validation runbook](examples-validation-runbook.md).
- For a repeatable edit family or configuration interaction, add or extend
  an ABIForge operator. Map it to the edit class, state the expected
  findings and required evidence, and include a client or compatible control
  when it can distinguish the expected behavior. Reproduce the cell and
  regenerate the declared ledger when this coverage changes using the
  [corpus maintenance commands](https://github.com/abicheck/abicheck/blob/main/abiforge/CLAUDE.md). Use measured receipts to raise a
  verified floor. See [Testing](testing.md#generated-abi-edit-corpus-coverage).
- For a user workflow regression, add the scenario and its end-to-end check
  to the [scenario suite](https://github.com/abicheck/abicheck/tree/main/tests/scenarios).
  For changes specific to downstream GitHub Actions wiring, use the
  [Integration Lab acceptance suite](https://github.com/abicheck/integration-lab#try-it-locally)
  to exercise the affected workflow and its expected outcome.

## Reproduce one edit

From an abicheck checkout with the test dependencies, GCC, G++ and CastXML
available on Linux, run this single case. Use a fresh output directory so
the report covers just this run.

```bash
results=$(mktemp -d)
ABICHECK_EDIT_CORPUS_COVERAGE_DIR="$results" python -m pytest -q \
  'tests/test_abi_edit_corpus.py::test_edit_produces_declared_ground_truth[enum_append_member-c_core-gcc]'
python -m abiforge.coverage report "$results"
```

The edit appends an enumerator and preserves the existing values. In the
per-case JSON, compare `expected` and `produced`: both should contain
`ENUM_MEMBER_ADDED`. Check `status` before interpreting the verdict.
A record marked `unavailable` identifies a missing prerequisite. A run
marked `ran` records the observed verdict and the compiler configuration.

Linux coverage receipts also include a `surface_residual` diagnostic for
each compared edit. It counts total, explained, out-of-scope, and unexplained
surface differences. The receipt includes scope reasons and the entity and
field of each unexplained difference. These counts do not affect the
checker verdict or the coverage floor.

Run the Linux no-op control with the same output directory:

```bash
ABICHECK_EDIT_CORPUS_COVERAGE_DIR="$results" python -m pytest -q \
  tests/test_abi_edit_corpus.py::test_surface_residual_noop_control
python -m abiforge.coverage report "$results"
```

The control rebuilds and snapshots the unchanged seed independently. The
report prints the observed count (expected zero), and the control receipt
retains the entity and field of every difference if the count is nonzero.

## Interpret a campaign

Each result applies to a seed, edit, toolchain and evidence configuration.
An operator can also specify the affected member, values and number of
findings. This catches a checker that reports a break but attributes it to
the wrong field. When the supplied evidence cannot establish a detail,
the result remains evidence-limited.

Use the [corpus README](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md)
for the PR and nightly matrices and the [comparison receipts](https://github.com/abicheck/abicheck/tree/main/abiforge/receipts/competitors)
for recorded cross-tool runs. For observations on installed SDKs and
unchanged clients, see [Measurements beyond the example catalog](../reference/tool-comparison.md#measurements-beyond-the-example-catalog).

## Generate and audit Python wheels

On Linux, the `abi3_wheels` campaign builds three wheels with two C
extensions each. Use regular CPython 3.12 with development headers and
`build`, `setuptools>=70`, and `wheel` for the build. Use CPython 3.9
to load the two wheels tagged `cp39-abi3`.

```bash
build_python=/path/to/python3.12
floor_python=/path/to/python3.9
"$build_python" -m pip install build 'setuptools>=70' wheel
CC=gcc python -m abiforge.run.abi3_wheels ./abi3-wheel-results \
  --build-python "$build_python" --floor-python "$floor_python"
```

| Wheel | Audit expectation | Runtime observation |
| --- | --- | --- |
| Clean `cp39-abi3` | Both extensions satisfy the 3.9 floor | Both import on 3.9 |
| `cp39-abi3` with a newer import | Only the second extension needs `PyType_GetName` from Stable ABI 3.11 | On 3.9 the first imports and the second fails on that symbol |
| Ordinary `cp312-cp312` | Both extension tags pin CPython 3.12. The second also imports `PyUnicode_AsUTF8` outside Stable ABI | Both import on 3.12 |

Each case keeps the built wheel, `audit.json`, and `import.json` under its
own directory. The import probe loads the extension from the unpacked wheel
in a separate interpreter. Read `summary.json` for the expected and observed
findings. The command exits nonzero if the audit or import probe differs from
the expected result. The wheel campaign runs separately from the native
edit-pair coverage floor.

In GitHub Actions, download the `abi3-wheel-results-<attempt>` artifact for
the reports and logs written before the campaign finished or failed.
