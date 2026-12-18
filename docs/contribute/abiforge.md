---
doc_type: contributor
audience:
  - contributor
level: intermediate
lifecycle: active
generated: false
depends_on:
  - abiforge/coverage.py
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

SYCL kinds are in the corpus scope, and ten of the thirteen are generated without a SYCL toolchain. The [SYCL coverage plan](plans/abiforge-sycl-coverage.md) lists the constructs and the remaining steps.
