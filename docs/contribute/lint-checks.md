---
doc_type: contributor
audience:
  - contributor
level: intermediate
lifecycle: active
generated: false
depends_on:
  - scripts/verify.py
  - ruff.toml
  - pyproject.toml
  - .github/workflows/ci.yml
  - .pre-commit-config.yaml
---

# Lint and static checks

Use the same verification steps as GitHub Actions from an abicheck checkout.
Install the development and documentation extras and run a focused subset.

```bash
python -m pip install -e ".[dev,docs]"
python scripts/verify.py --profile pr --only lint,fmt-check,typecheck
python scripts/verify.py --profile pr --list
```

| Step | Scope | What it checks |
| --- | --- | --- |
| `lint` | `abicheck/`, `tests/`, `abiforge/` | Ruff checks syntax and common mistakes, whitespace rules, import order, and selected Python upgrade rules. `ruff.toml` owns the exact rule selection and exceptions. |
| `fmt-check` | Same trees, with formatter exclusions from `ruff.toml` | Checks Ruff formatting without rewriting files. The generated `kinds.pyi` follows its generator's format and still receives lint checks. |
| `typecheck` | `abicheck/` | Runs mypy with the repository settings in `pyproject.toml`. The command targets the product package. |
| `workflow-audit` | Workflows and composite Actions in this checkout | Runs Zizmor offline at medium severity and above. It needs the installed `zizmor` executable. Downstream workflow behavior is exercised by the [Integration Lab](../integration/index.md). |
| `docs-build`, `examples-docs`, `docs-contract` | MkDocs site, generated case pages, documentation ownership | Build with strict link validation, check generated files for drift, and check the documentation contract. |
| `architecture`, `ai-readiness` | Repository structure | Check import direction and architectural debt growth, plus repository invariants. See the [quality gates inventory](agent-guide/quality-gates.md). |

The `lint-and-types` job runs the first four steps plus `docs-build` and
`examples-docs`. Other PR jobs run the remaining checks. Use the
[workflow](https://github.com/abicheck/abicheck/blob/main/.github/workflows/ci.yml)
and `--list` to see the current job and step selection. A local report with
skipped steps represents only the checks that ran.

Static checks cover source and configuration rules. [Testing](testing.md)
describes the runtime suites, and [ABIForge](abiforge.md) explains how compiled
cases verify detector behavior. For checks on a built library, see
[Single-build ABI lints](../use/abi-lints.md).
