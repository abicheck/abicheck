<div align="center">

# abicheck

**See how a C/C++ library's API/ABI changed, know whether the change breaks the programs already built against it, and gate it in CI.**

[![CI](https://github.com/abicheck/abicheck/actions/workflows/ci.yml/badge.svg)](https://github.com/abicheck/abicheck/actions/workflows/ci.yml)
[![Python compatibility](https://github.com/abicheck/abicheck/actions/workflows/python-compat.yml/badge.svg)](https://github.com/abicheck/abicheck/actions/workflows/python-compat.yml)
[![codecov](https://codecov.io/gh/abicheck/abicheck/branch/main/graph/badge.svg)](https://codecov.io/gh/abicheck/abicheck)
[![PyPI version](https://img.shields.io/pypi/v/abicheck.svg)](https://pypi.org/project/abicheck/)
[![conda-forge](https://img.shields.io/conda/vn/conda-forge/abicheck.svg)](https://anaconda.org/conda-forge/abicheck)
[![Python versions](https://img.shields.io/pypi/pyversions/abicheck.svg)](https://pypi.org/project/abicheck/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

[Documentation](https://abicheck.github.io/abicheck/) ·
[Getting started](https://abicheck.github.io/abicheck/start/getting-started/) ·
[Vision](vision.md) ·
[Which command do I need?](#which-command-do-i-need) ·
[Benchmarks](https://abicheck.github.io/abicheck/reference/tool-comparison/) ·
[Migrate from libabigail](#migrating-from-another-tool)

</div>

---

![Coverage of 190 developer-authored compatibility scenarios across six workflows](docs/assets/readme/tool-comparison.svg)

Each workflow compared the same 190 Release library pairs at abicheck revision `d9983e4a7cde`.
Green counts correct definitive interface decisions, amber counts advisory or change signals,
and red counts unresolved cases, including wrong classifications, errors and timeouts.
The cohort includes 129 ABI/API breaks, 21 risks and 40 compatible or stable controls.

## The problem

You ship a shared library. Other people's programs were compiled against version 1, and you are about to release version 2. If an exported function vanished, a struct field moved, a vtable slot shifted, or an enum was renumbered, those programs **crash, corrupt data silently, or refuse to load**. No compiler warns you, and a test suite that rebuilds from source never sees it.

abicheck compares the two versions, with whatever headers, debug info, build data, and sources you have, and tells you what changed, what breaks, why, and which version bump you owe. Compatible additions are reported too, because a library's supported surface growing is a change its maintainer should see and confirm, not "nothing happened".

ABI/API compatibility analysis is the foundation. The direction, recorded in [`vision.md`](vision.md), is to make the whole evolution of a library's surface visible, intentional, and traceable: what was added, removed, or modified; which declared contract and which known consumers it affects; what the evidence could and could not establish; and whether the project's versioning policy accepts it.

```bash
abicheck compare libfoo.so.1 libfoo.so.2 --header old=include/v1/ --header new=include/v2/
```

## Why abicheck

- **Five layers of evidence, not one.** Binary, debug info, headers, build flags, sources. Each layer finds breaks the others miss and removes false positives the weaker ones raise.
- **It says what it could not check.** Missing evidence is reported, never silently passed.
- **Additions count.** A compatible release still lists every new function, variable, and enumerator, with a version-bump recommendation, so surface growth is reviewed rather than assumed.
- **512 ABI/API change types**, and it keeps binary breaks (`BREAKING`) apart from source-only breaks (`API_BREAK`). It is the only tool in the [benchmark](#how-it-compares-to-other-tools) that reports `API_BREAK` as its own verdict; ABICC splits binary and source into separate reports without an equivalent verdict.
- **Zero false positives** on the benchmark catalog, at 95.9% accuracy with headers and 99.5% with full evidence, where `abidiff` scores 28.5% and ABICC 44.6%.
- **Made for CI.** Deterministic exit codes, SARIF/JSON/Markdown/HTML/JUnit, baselines, policies, suppressions, a [GitHub Action](#github-action), and a typed [Python API](#python-api). Python-first, with CastXML installed by default, on Linux/Windows/macOS.

## What a report looks like

The run below compares two builds where version 2 only grows the ABI surface: two new functions, a new exported variable, and a new enum member. The HTML report, rendered from real output:

<p align="center"><img src="docs/assets/readme/report-html.png" alt="abicheck HTML report: verdict COMPATIBLE, analysis confidence table, change summary, four added symbols" width="900"></p>

The default scalar comparison is a bounded terminal summary; request the complete Markdown, JSON, SARIF, or JUnit document with repeatable `-o FORMAT=DESTINATION` exports. The summary states material evidence limits without listing irrelevant platform detectors:

```text
$ abicheck compare v1/libfoo.so.1 v2/libfoo.so.2 --header old=v1/foo.h --header new=v2/foo.h

Evidence coverage:
  L0 binary metadata         present, high confidence: elf
  L1 debug info              present, high confidence: DWARF
  L2 public header AST       present, high confidence: header-scoped
  L3 build context           not_collected
  L4 source ABI replay       not_collected
  L5 source graph summary    present, reduced confidence
Checks enabled for this scan (and why others are not):
  [on]  Symbol presence & linkage (added/removed/SONAME) — from the binary's dynamic symbol table
  [on]  Type layout, members, vtables, signatures — from DWARF/PDB debug info
  [on]  API decls absent from the symbol table; public-surface scoping — from the public header AST
  [off] Build-flag & toolchain drift (visibility, std, ABI flags) — no build data
  [off] Macros, default args, inline/template/constexpr bodies — no source replay evidence
  [on]  Impact / call / reachability graph — from the source graph summary
```

<details>
<summary>Markdown output for the same run (abridged)</summary>

```markdown
# ABI Report: libfoo.so.1

| | |
|---|---|
| **Old version** | `old` |
| **New version** | `new` |
| **Verdict** | ✅ `COMPATIBLE` |
| Breaking changes | 0 |
| Source-level breaks | 0 |
| Deployment risk changes | 0 |
| Compatible changes | 4 |

## Analysis Confidence

| Field | Value |
|---|---|
| Confidence | HIGH |
| Evidence tier | `header_aware` |
| Evidence tiers | `elf`, `dwarf`, `dwarf_advanced`, `header` |
| Coverage gap | Detector 'fingerprint_renames' disabled: neither side was dumped in elf_only_mode (both carry headers or debug info); fingerprint rename matching runs only on stripped, symbol-only dumps |
| Coverage gap | Detector 'kabi' disabled: missing Module.symvers (kABI) metadata |
| Coverage gap | Detector 'dwarf_layout_coherence' disabled: neither snapshot has a DWARF-vs-header-AST layout coherence mismatch |
| Coverage gap | Detector 'pe' disabled: missing PE metadata |
| Coverage gap | Detector 'macho' disabled: missing Mach-O metadata |
| Coverage gap | Detector 'python_ext' disabled: missing CPython extension metadata |
| Coverage gap | Detector 'python_api' disabled: missing Python API surface (no .pyi stub recovered) |
| Coverage gap | Detector 'sycl' disabled: missing SYCL metadata |

> **Policy**: `strict_abi`

## Release Recommendation

| Field | Value |
|---|---|
| Version bump | 🟢 **MINOR** |
| SONAME action | `no_bump_needed` |
| Recommendation state | `actionable` |

Backward-compatible additions to the public API — release a new MINOR version.

## ✅ Additions

- **enum_member_added**: Enum member added: color::ALPHA (`3`)
  > New enumerator may shift subsequent values in non-fixed enums; switch defaults may miss the new case.
- **func_added**: New public function: point_translate (`point_translate`) — `v2/foo.h:7`
  > New function available; existing binaries are unaffected.
- **func_added**: New public function: color_name (`color_name`) — `v2/foo.h:8`
  > New function available; existing binaries are unaffected.
- **var_added**: New public variable: point_api_version — `v2/foo.h:9`
  > New variable available; existing binaries are unaffected.
```

</details>

Exit code `0`, with a `MINOR` version-bump recommendation and no SONAME change. Had a struct field moved or a function vanished, the verdict would be `BREAKING`, the recommendation `MAJOR` with an SONAME bump, and the exit code `4`. Every finding names the change kind and the consumer-visible consequence; where the evidence allows, it also carries the header location and the exported symbols it reaches.

## How it works: five layers of evidence

abicheck treats compatibility as a question of **evidence**. The more independent sources you give it, the more it can prove and the fewer false positives it raises. You provide up to five; each adds facts the previous one cannot see.

```mermaid
flowchart LR
    subgraph give["What you give it"]
        direction TB
        L0["L0 · Binary<br/>.so · .dll · .dylib"]
        L1["L1 · Debug info<br/>DWARF · PDB · BTF · CTF"]
        L2["L2 · Public headers<br/>castxml / clang AST"]
        L3["L3 · Build data<br/>compile DB · CMake · Bazel"]
        L4["L4 · Sources<br/>per-TU source replay"]
    end
    L0 & L1 & L2 & L3 & L4 --> X["Overlay all evidence<br/>worst-wins verdict"]
    X --> V["BREAKING · API_BREAK<br/>COMPATIBLE_WITH_RISK · COMPATIBLE"]
    V --> O["Markdown · JSON · SARIF · HTML · JUnit<br/>exit code 0 · 2 · 4"]
    style X fill:#fff3cd,stroke:#d4a017
    style V fill:#f8d7da,stroke:#c0392b
    style O fill:#d4edda,stroke:#2e8b57
```

| Layer | You provide | Read by | What it newly reveals |
|:-----:|-------------|---------|-----------------------|
| **L0** | Just the binary, even stripped | ELF / PE / Mach-O parsers | Exported symbols, SONAME, symbol versions, visibility, dependencies |
| **L1** | + Debug symbols (`-g` build or sidecar) | DWARF, PDB, BTF, CTF | Struct sizes and field offsets, enum values, vtable slots, calling conventions, packing |
| **L2** | + Public headers (`-H include/`) | castxml or clang AST | Signatures, overloads, access levels, `noexcept`/`final`/`explicit`, templates, what is public vs internal |
| **L3** | + Build data (`--build-info build/`) | compile DB, CMake, Ninja, Bazel, Make | The flags the library was actually built with: `-std`, `_GLIBCXX_USE_CXX11_ABI`, `-fvisibility`, export maps |
| **L4** | + Sources | Per-translation-unit source replay | Facts that never reach the binary: macro and `constexpr` values, default-argument values, inline and template bodies |

The layers are **additive, not a fallback chain**. abicheck overlays everything you give it and computes one worst-wins verdict under an *authority rule*: artifact evidence (L0 to L2) decides the shipped-ABI verdict, while build and source evidence (L3, L4) explains, localizes, scopes, or adds findings of its own, but never deletes an artifact-proven break. A derived source-reachability graph, `L5`, is computed from whatever evidence is present (reduced confidence from headers alone, full confidence with build and source data) and feeds the impact and reachability checks; it is never an input.

With less input abicheck degrades gracefully instead of failing. `abicheck dump --dry-run` reports which layers it found. The best input is **old library + new library + matching headers + debug info + build data**. Read more in [Evidence & Detectability](https://abicheck.github.io/abicheck/learn/evidence-and-detectability/) and [Architecture](https://abicheck.github.io/abicheck/learn/architecture/).

### What each layer buys

Measured on the [`examples/`](examples/README.md) catalog, which holds 232 cases today: 216 of them are compare-style cases with a minimum-evidence label, and the table shows the cumulative share of those whose *every* expected change kind is discovered once a layer is present.

| Evidence available | Cases fully covered |
|--------------------|:-------------------:|
| Just the binary (L0) | 64 / 185 (35%) |
| + Debug symbols (L1) | 133 / 185 (72%) |
| + Public headers (L2) | 157 / 185 (85%) |
| + Build data (L3) | 167 / 185 (90%) |
| + Sources (L4) | 172 / 185 (93%) |
| + Derived source graph (L5) | 185 / 185 (100%) |

This is a discoverability floor, not an accuracy score; the [tool comparison page](https://abicheck.github.io/abicheck/reference/tool-comparison/#which-source-discovers-what) explains the methodology and the handful of cases whose *verdict* is reachable earlier than their last correlated kind.

## How it compares to other tools


| Workflow | Inputs and result |
|---|---|
| **libabigail / abidiff** | Builds a typed ABI corpus from ELF and available DWARF, CTF or BTF debug information; explains ABI changes through types reachable from exported interfaces. Header paths can filter that corpus. |
| **ABICC** | Supports headers and libraries via XML descriptors, or ABI dumps from ABI Dumper; reports binary and source compatibility separately, including type, signature and vtable changes. |
| **abicheck** | Combines binaries with available debug info, public headers, build context and sources; distinguishes ABI and source-only breaks, checks dependencies and declared deployment requirements, and reports evidence limitations. |

This is a workflow comparison, not an accuracy ranking. Results depend on the
inputs and backend; compatible interfaces do not establish behavioral equivalence.
Sources: [abidiff manual](https://sourceware.org/libabigail/manual/abidiff.html),
[ABICC documentation](https://lvc.github.io/abi-compliance-checker/), and
[abicheck evidence model](docs/learn/evidence-and-detectability.md).
See the [detailed comparison and benchmark methodology](docs/reference/tool-comparison.md)
for measured results and their scope.

Full-catalog benchmark from 2026-07-18, when the catalog held 193 cases, every tool pointed at the whole catalog blind. A crash, hang, or "no mode for this case" counts as a miss, same as a wrong verdict.

| Tool | Accuracy | False positives | False negatives |
|------|:---:|:---:|:---:|
| **abicheck** (headers, L2) | **95.9%** | **0** | 8 |
| **abicheck** (+ build and sources, L3 to L5) | **99.5%** | **0** | 1 |
| libabigail `abidiff` (with or without headers) | 28.5% | 5 | 133 |
| ABICC (abi-dumper mode) | 44.6% | 8 | 99 |
| ABICC (xml/legacy mode) | 40.4% | 7 | 108 |

Run against abicheck 0.5.0, libabigail 2.4.0, and ABICC 2.3. The table is pinned to commit `ffa860c` and the 193-case catalog of that date; the exact reproduction procedure, ground-truth digest, per-case matrix, and the pinned cross-tool subset used for release-to-release tracking are in [Tool Comparison & Benchmarks](https://abicheck.github.io/abicheck/reference/tool-comparison/#full-catalog-benchmark-2026-07-18-all-193-cases). `python scripts/benchmark_comparison.py --suite all` reruns the *current* catalog against the current checkout rather than reproducing that historical run.

`abidiff` is still the right choice for a sub-second sanity check, especially on a stripped binary where only the symbol table is available. For anything you gate a release on, the numbers above are the argument.

## Installation

**Full installation (recommended)**: conda-forge bundles abicheck with a castxml that passes abicheck's own version gate, so header analysis (L2) works out of the box.

```bash
conda create -n abicheck -c conda-forge python=3.12 abicheck "castxml>=0.6.11,<0.9.0"
conda activate abicheck
```

Pin castxml as shown: the feedstock's own floor is looser than abicheck's gate, which also requires castxml's bundled Clang to be recent. The exact supported bounds live in the [environment reference](https://abicheck.github.io/abicheck/reference/environment/).

**PyPI installation**: the standard package install includes the official
CastXML 0.8.0 wheel, so L2 header analysis has its scanner ready on supported
platforms. A C/C++ compiler is still needed to parse headers.

```bash
pip install abicheck
```

This gives you binary-only (L0), debug-info (L1), and header (L2) analysis, snapshot comparison, and every report format. If you manage CastXML yourself, provide a supported executable on `PATH`; alternatively, use clang plus `ABICHECK_AST_FRONTEND=clang` (or `.abicheck.yml`'s `compile.frontend: clang` on `dump`/`compare`).

Per-platform setup, cross-compilation, and Windows/macOS toolchains: [Install](https://abicheck.github.io/abicheck/start/install/) and [Platform Support](https://abicheck.github.io/abicheck/reference/platforms/).

> **Same name, different tool.** The PyPI/conda-forge `abicheck` is unrelated to the older SourceForge `abicheck` some Linux distributions still package. `abicheck --version` should print `abicheck X.Y.Z (abicheck/abicheck)`; if it does not, run `python -m abicheck`.

## Quick start

Compare two versions of a library:

```bash
abicheck compare libfoo.so.1 libfoo.so.2 \
  --header old=include/v1/foo.h --header new=include/v2/foo.h
```

Save a baseline at release time, then check every build against it:

```bash
abicheck dump libfoo.so -H include/foo.h --label 1.0 -o baseline.json
abicheck compare baseline.json ./build/libfoo.so --header new=include/foo.h
```

Ask for exports with `-o FORMAT=DESTINATION` (`-` is stdout, repeatable):

```bash
abicheck compare old.so new.so -H foo.h -o sarif=report.sarif
```

Inputs can be shared libraries, JSON snapshots, release directories, or packages (`.rpm`, `.deb`, `.tar`, conda, wheel), mixed freely. Full walkthrough: [Getting Started](https://abicheck.github.io/abicheck/start/getting-started/). Decision guide by artifact and CI policy: [Choose Your Workflow](https://abicheck.github.io/abicheck/start/choose-your-workflow/).

## Which command do I need?

The whole CLI is five root commands. Most single-library projects only ever need `compare` and `dump`.

| I want to… | Use |
|------------|-----|
| Check whether a library upgrade breaks existing consumers | [`abicheck compare`](https://abicheck.github.io/abicheck/use/cli-usage/) |
| Audit a single build for ABI hygiene | [`abicheck compare --no-baseline`](docs/use/abi-lints.md) |
| Compare a co-versioned **multi-library release** as one bundle (bundle-level analysis is [ELF/Linux-only](https://abicheck.github.io/abicheck/use/multi-binary/#platform-support)) | [`abicheck compare old-release/ new-release/`](https://abicheck.github.io/abicheck/use/multi-binary/) |
| Check whether **my application** survives a library upgrade | [`abicheck compare --used-by ./myapp`](https://abicheck.github.io/abicheck/use/appcompat/) |
| Check whether a **plugin** still satisfies its host's entrypoints | [`abicheck compare --set consumers.required_symbols=[SYM]`](https://abicheck.github.io/abicheck/use/plugin-systems/) |
| Check a PR with source and build context, against a baseline | [`abicheck compare baseline.json build/libfoo.so --depth source --sources new=.`](https://abicheck.github.io/abicheck/use/evidence-depth/) (the stored baseline must already embed matching L3/L4 evidence from its own `dump --sources`/`--build-info`, or the mismatched extraction profiles between sides can exit `16` `NOT_COMPARABLE`) |
| Validate a binary's whole dependency stack across two sysroots | [`abicheck deps compare`](https://abicheck.github.io/abicheck/use/cli-usage/) |
| Save a reusable ABI snapshot | [`abicheck dump`](https://abicheck.github.io/abicheck/use/create-baseline/) |
| Fold per-target reports from a CI build matrix into one gate | [`abicheck aggregate`](https://abicheck.github.io/abicheck/use/aggregate-reports/) |
| Declare and validate a multi-target, multi-profile **project** (advanced) | [`abicheck project`](https://abicheck.github.io/abicheck/reference/project-targets-schema/) |

`compare --used-by` does more than flag an affected application: with source evidence on the library side it shows the public-to-internal call chain that makes the app depend on the changed declaration. When one target is built under several compilers, `aggregate` tells you whether a break is universal or profile-specific.

## Continuous integration

### GitHub Action

```yaml
- uses: abicheck/abicheck@v0.10.0
  with:
    old-library: abi-baseline.json
    new-library: build/libfoo.so
    new-header: include/foo.h
    format: sarif
    upload-sarif: true
```

The action installs Python, castxml, and abicheck, runs the comparison, sets the exit code, and can post a PR comment or upload SARIF to the Security tab. Outputs: `verdict`, `exit-code`, `report-path`. The default compare path needs only checkout access; grant `pull-requests: write` for PR comments and `security-events: write` for SARIF upload. Matrix builds, cross-compilation, and gating flags: [GitHub Action](https://abicheck.github.io/abicheck/use/github-action/).

See the [Integration Lab](https://github.com/abicheck/integration-lab) for a working GitHub Actions integration. Its C++ library demonstrates Bazel, CMake, and Make setups, reusable workflows, and pull requests with real abicheck reports.

### Exit codes

| Exit | Verdict | Meaning |
|:----:|---------|---------|
| `0` | `NO_CHANGE` / `COMPATIBLE` / `COMPATIBLE_WITH_RISK` | No binary ABI break. `COMPATIBLE_WITH_RISK` still wants a deployment review (a new dependency, a raised runtime floor) |
| `2` | `API_BREAK` | Source-level break. Consumers must recompile; existing binaries still run |
| `4` | `BREAKING` | Binary ABI break. Existing binaries will crash or misbehave. A multi-library release also exits `4` when one library fails to dump or compare |
| `8` | any | A library was **proven** removed from a multi-library release (NEW's inventory proven complete) and `.abicheck.yml`'s `gate.fail_on_removed_library` is set; under the default scheme, only when no `2`/`4` already applies. An unmatched library under an unproven inventory is an incomplete scope instead (exit `0`, or `1` with `scope.on_incomplete: block`; a run that completed no comparison exits `1`) |
| `64` | usage error | Bad flags or inputs |

`severity.preset` (or a `severity:` block) in `.abicheck.yml` switches `compare` to a severity-based scheme where `1` means an error-level finding in the addition/quality categories. Opt-in `--contract` adds an orthogonal axis that raises a clean `0` to `1` when the declared contract's evidence is incomplete. `deps compare` adds per-command codes. Full matrix: [Exit Codes](https://abicheck.github.io/abicheck/reference/exit-codes/); how snapshots, policies, suppressions, and severity combine: [CI Gating](https://abicheck.github.io/abicheck/use/ci-gating/).

### Policies and suppressions

Policies decide how a change kind is classified; suppressions silence known or intentional changes, with justification and expiry.

```bash
abicheck compare old.so new.so -H foo.h --policy sdk_vendor --suppress suppressions.yaml
```

Built-in profiles: `strict_abi` (default), `sdk_vendor`, `plugin_abi`; custom YAML policies are supported. See [Policy Profiles](https://abicheck.github.io/abicheck/use/policies/) and [Suppressions](https://abicheck.github.io/abicheck/use/suppressions/).

## Python API

```python
from pathlib import Path
from abicheck.service import run_compare

result = run_compare(
    old_input=Path("libfoo.so.1"),
    new_input=Path("libfoo.so.2"),
    old_headers=[Path("include/v1/foo.h")],
    new_headers=[Path("include/v2/foo.h")],
)

print(result.diff.verdict)  # e.g. Verdict.BREAKING
print(len(result.diff.changes))  # number of detected changes
```

`run_compare` returns a `CompareResult` with `diff`, `old_snapshot`, `new_snapshot`, and the resolved suppressions. The CLI and the API resolve through the same typed request objects and compatibility semantics, so equivalent resolved inputs give a script or an AI agent the same answer a human gets at the terminal; note that the CLI additionally folds in a discovered `.abicheck.yml` and `--pack` before running, which a bare `run_compare` call does not. There is no separate protocol server; agents use the CLI's JSON/SARIF output or this API directly. Two portable [Agent Skills](https://abicheck.github.io/abicheck/use/agent-skills/) (preview) are generated from [`skills-src/`](skills-src/): one reviews a change for compatibility, one explains an ABI change a developer ran into. They install with `npx skills add abicheck/abicheck` (or `python scripts/install_dev_skill.py` from a checkout), so a coding agent can answer "will this break existing consumers?" or "what changed in this library, and why does my program fail (or not) after the update?" on its own. A third skill, `set-up-abi-compatibility-ci`, wires a compatibility gate into GitHub Actions. To make them available to every contributor's agent in your own library's repository, see [Enabling abicheck skills in your repository](https://abicheck.github.io/abicheck/use/agent-skills-in-your-repo/).

Snapshots, custom policies, rendering, and the CLI/API parity table: [Python API guide](https://abicheck.github.io/abicheck/use/python-api/).

## Migrating from another tool

- **From libabigail:** `abidiff old.so new.so` becomes `abicheck compare old.so new.so`; the guide maps every header, suppression, and debug-info flag and translates `abidiff`'s exit bitmask to abicheck's scalar codes. [Migrating from libabigail](https://abicheck.github.io/abicheck/use/from-libabigail/).

## Platform support

| Platform | Binary + header AST | Debug-info cross-check | CI status |
|----------|:---:|:---:|-----------|
| Linux (ELF) | ✅ | ✅ DWARF, BTF, CTF | Fully validated; canonical lane |
| Windows (PE/COFF) | ✅ | ✅ PDB (layout depth best-effort) | MinGW DLLs validated end-to-end; native MSVC+PDB verdicts experimental (non-blocking lane) |
| macOS (Mach-O) | ✅ | — | Apple-clang dylibs validated end-to-end; no debug-info cross-check yet |

Use `abicheck compare old/m.mod new/m.mod` to check named imports in Intel
Fortran version 13 and GNU Fortran versions 14–16 module files. GNU module
comparisons also check public scalar integer parameters, procedure argument
names, types, ranks and selected calling attributes, callback interfaces,
intrinsic numeric and logical function result types, membership in named
generic interfaces, and components of named derived types. Set
`ABICHECK_GFORTRAN` to a GNU Fortran compiler that can import the modules to
also compare record sizes and field offsets in its ELF target. Use `-I` for
imported module directories.
For Intel modules, set `ABICHECK_IFX` to select the verification compiler and
pass dependency directories with `-I`.

Details, including which toolchains each lane exercises: [Platform Support](https://abicheck.github.io/abicheck/reference/platforms/). What abicheck does *not* catch: [Limitations](https://abicheck.github.io/abicheck/learn/limitations/).

## Examples and validation

The [compatibility catalog](catalog/README.md) contains **232 real-world ABI/API scenarios and evidence-model fixtures** with ground-truth verdicts: 227 single-library cases (most are compiled `v1`/`v2` pairs with a consumer app modelled on real breaks; the rest are single-snapshot audits and hand-built L3 to L5 evidence-model fixtures for breaks no artifact layer can see) plus 5 multi-library bundle releases. They double as the regression corpus and as a case encyclopedia of how real breaks look ([browse it](https://abicheck.github.io/abicheck/reference/examples/)).

**232 fixtures is not 232 independent concepts, and the catalog no longer reports it as if it were.** Those cases resolve to **194 demonstrated compatibility rules** (each with a definition in `catalog/catalog_rules.yaml`), of which **5 rules with a variant** carry a genuine robustness demonstration and **2 rules with a duplicate** merely restate one, plus **31 composed scenarios** and **17 referenced-only rules** the catalog names but does not yet isolate in a case of its own. The full 232-case accounting stays as the regression-completeness measure it is; the per-dimension breakdown lives in [catalog coverage](docs/contribute/catalog-coverage.md).

Separately from the calibration catalog, [`examples/workflows/`](examples/README.md) holds curated, task-oriented walkthroughs — start there to *use* abicheck. Each one's documented commands are executed in CI, so a walkthrough cannot rot into something that no longer works.

CI validates the full **232-case catalog** on every pull request that touches the engine, the tests, or the examples, split between GCC and Clang. The weekly run repeats it on each compiler and combines both with runtime smoke, artifact variants, and bundle checks into one proof matrix (the [validation runbook](docs/contribute/examples-validation-runbook.md) describes how to reproduce it). `python scripts/benchmark_comparison.py --suite all` scores the catalog's verdict accuracy locally, which is a narrower check than that matrix. Each GitHub Release additionally runs and attaches the pinned 74-case cross-tool subset (`case01` to `case73` plus `case26b`; `python scripts/benchmark_comparison.py --suite pinned74`) for apples-to-apples comparison with libabigail and ABICC.

[ABIForge](docs/contribute/abiforge.md) generates controlled old/new C and C++ library pairs from seeds and edit operators. It builds both sides, checks the observed findings against declared expectations, and can compile or run consumers to measure the effect. The full regression catalog and ABIForge’s generated matrix measure different coverage. ABIForge tracks its bounded edit space and enforces verified per-tier finding floors. See the [coverage guide](docs/contribute/abiforge.md#what-coverage-means) for prerequisites and gaps.

When adding a compatibility case or workflow scenario, record it in the [appropriate validation suite](docs/contribute/abiforge.md#add-a-case-or-scenario) with its expected result and required evidence.

### What the Lean proofs cover

For a [frozen Linux x86-64 client](formal/RELAY_GRAPH.md), Lean checks
the ELF bytes, follows versioned imports across shared libraries and
relates GOT and PLT binding to the values returned at two call sites.
It also covers a loader refusal and a tail-call cycle.

A [second profile](formal/DATA_RELOCATION.md) keeps both function
providers fixed and replaces only the library that owns a pointer.
Lean follows the relocated pointer to the four bytes the client reads.
Changing one byte can change a return from 7 to 263 while the process
still exits with 123. A binding check, a return-value guarantee and a
successful rebuild of C or C++ source answer different questions.

[Page-boundary reads](formal/PAGE_ACCESS.md) extend that proof to
zero-filled data and changes in page access after binding. Lean identifies
the first failing instruction and byte. On Linux, moving a read by one
byte can change the fault address while preserving both successful
returns. The coverage needed depends on what the client can observe.

[Two calls into shared data](formal/SHARED_READS.md) show why the two
returns must be considered together. One changed byte can affect both
calls. With the same address the two words must agree. Moving one read
by a byte permits 256 times as many result pairs. For this fixed client,
Lean also proves which two page settings suffice to compare all possible
outcomes, including a fault after the first return.

[Choosing a data provider](formal/OWNER_SELECTION.md) adds directory
search and a competing versioned definition. Two readers can use the
same offset and return 7 and 13 if they bind to different libraries.
Conversely, Lean exhibits two deployments with identical returns and
faults under all nine page settings. Only one reads the same address
twice. Recording the provider and offset of each read resolves this
ambiguity for the supported files.

[Reading loader tables during relocation](formal/LIVE_RELOCATION.md)
checks what happens after each write. A file can supply a symbol before
the loader relocates that file's own pointers. Lean proves when the
loader can safely reuse its earlier answers and how many writes precede
a failed lookup. A Linux check follows a table ending exactly where the
first write begins.

[Checking a loaded process](formal/LOADER_PHASES.md) takes this a step
further. On glibc 2.41 the loader changes pointers inside each library's
dynamic table. A Lean checker accounts for these changes and compares
every captured file-backed byte with the model at the observed addresses.
The same final bytes can result from different relocation orders. Lean
proves exactly which orders the snapshot leaves possible in this profile.

[Ordered startup events](formal/STARTUP_EVENTS.md) also cover failures
before the client runs. Lean checks which pages have already become
read-only when a symbol is missing. The two-reader profile has exactly
ten sequences of version checks, binding results and protection events
when addresses are omitted. The same sequence can precede every pair
of 32-bit results. A client that depends on those values needs a
separate check.

[Finding and mapping the replacement](formal/DISCOVERY.md) connects
the first file opened to the ELF program headers, both mappings of
each shared object and the later bindings. Keeping the winning
directory and preload presence gives exactly 26 views in the
two-directory profile. Even a trace ending in `exit(123)` can be
consistent with 2³² different pairs of returned words on one fixed
client. For the supported two-word edits, four bytes measured from
the mapped file suffice to recover the pair. Lean proves that fewer
bits cannot always do so.

[Retaining the opened library](formal/ORIGIN.md) connects each successful
open and both mappings to independently measured bytes. With a fixed
host and preload, the annotated trace and the selected provider's
trusted bytes determine the report. If the claimed bytes can be changed
alongside the input, all 2³² pairs remain possible in the example.
Each of four Linux builds exercised all 24 modeled views with a provider.
In each build 40 of 44 cases violated the two-word contract. Checking
only for successful return with the old status detected 30 of them.

[Ordinary files and private pages](formal/LIFETIME.md) add a time
dimension. A relocation can detach an entire page from later file
changes. Lean computes which file offsets still matter for each selected
DSO. On four Linux builds the replay and an independent scan agreed on
all 1,472 pairs of probes at a common address. In 272 pairs a value
changed and came back. Even two identical snapshots allow every 32-bit
intermediate word when the intervening write values are hidden.

[Two readers and one replaceable provider](formal/TIMED.md) give a case
where short tests cover **every successful finite command sequence**
in the model. Eleven probes suffice across admitted families. Seven
apply to the archived baseline. Lean checks that the Linux transcripts
contain those seven prefixes. In a separate counterexample the ten
cold checks pass, yet the same write before opening makes B return 6
with one provider and 27 with the other.

[From record declarations to a frozen call](formal/RECORD_REPLACEMENT.md)
connects both headers to the initialized executable bytes and the field
offset decoded from each shared library. On a two-int example, a reorder
changes the frozen return from 7 to 11 while rebuilding preserves 7.
An initializer-only edit produces the opposite result.

When the [library owns the record](formal/EXPORTED_OBJECT.md), the
old client reads the new bytes at its original offset. Lean proves when
that read stays inside a versioned ELF object. On Linux a reader still
returned 0 after the object shrank past its offset. The old value was
also 0. A second example proves why the old executable and both libraries
alone cannot always predict the result of rebuilding.

For [direct reads from C and C++ headers](formal/HEADER_SOURCE.md),
Lean starts with the client and both header files as bytes. For each
old header it generates a finite set of clients that decides whether
all supported reads still compile or preserve their integer results.
No fixed finite set works across every header in this grammar.

The [general coverage theorem](formal/COVERAGE_BOUNDARY.md) gives the
largest domain where a fixed translation preserves observations and
each lost behavior has a finite distinguishing prefix. It also shows
why a nondeterministic replacement can match every finite prefix and
still lose an infinite behavior. The theorem applies to the declared
semantics. Proving that the Linux implementation realizes those rules
is a separate obligation.

The [proof coverage map](formal/VERIFICATION_COVERAGE.md) distinguishes
theorems from compiler replays and counts the scheduled C and C++ edits
with model outcomes. It also reports how many classes passed every
scheduled variant and [what a proof for all inputs requires](formal/VERIFICATION_COVERAGE.md#what-would-establish-full-coverage).
The [expansion plan](docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
lists what is needed to cover wider loader, data and language semantics.
These research results give no global correctness guarantee for abicheck.

## Documentation

- **Start:** [Getting Started](https://abicheck.github.io/abicheck/start/getting-started/) · [Install](https://abicheck.github.io/abicheck/start/install/) · [Choose Your Workflow](https://abicheck.github.io/abicheck/start/choose-your-workflow/)
- **Use:** [CLI Usage](https://abicheck.github.io/abicheck/use/cli-usage/) · [Output Formats](https://abicheck.github.io/abicheck/use/output-formats/) · [Baselines](https://abicheck.github.io/abicheck/use/baseline-management/) · [Application Compatibility](https://abicheck.github.io/abicheck/use/appcompat/) · [GitHub Action](https://abicheck.github.io/abicheck/use/github-action/) · [Troubleshooting](https://abicheck.github.io/abicheck/use/troubleshooting/)
- **Learn:** [ABI in Five Minutes](https://abicheck.github.io/abicheck/learn/abi-series/abi-in-5-minutes/) · [ABI/API Compatibility](https://abicheck.github.io/abicheck/learn/abi-api-handling/) · [Verdicts](https://abicheck.github.io/abicheck/learn/verdicts/) · [Architecture](https://abicheck.github.io/abicheck/learn/architecture/) · [Limitations](https://abicheck.github.io/abicheck/learn/limitations/)
- **Reference:** [Change Kinds](https://abicheck.github.io/abicheck/reference/change-kinds/) · [Exit Codes](https://abicheck.github.io/abicheck/reference/exit-codes/) · [CLI Reference](https://abicheck.github.io/abicheck/reference/cli-reference/) · [Platforms](https://abicheck.github.io/abicheck/reference/platforms/) · [Tool Comparison](https://abicheck.github.io/abicheck/reference/tool-comparison/)

Machine-readable metadata: [CITATION.cff](CITATION.cff) (GitHub's **Cite this repository**), [CodeMeta](codemeta.json), [Zenodo](.zenodo.json), and the published [JSON Schemas](https://abicheck.github.io/abicheck/reference/machine-readable-metadata/) for every output contract.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, testing, code style, and the PR workflow; [vision.md](vision.md) for the product direction; and [goals.md](docs/contribute/goals.md) for enduring goals, history, and where the concrete plans live. Coding agents (Claude Code, Copilot, Cursor, or otherwise): the canonical repository contract is [AGENTS.md](AGENTS.md).

## License

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

Copyright 2026 Nikolay Petrov
