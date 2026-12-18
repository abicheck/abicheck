---
doc_type: how-to
audience:
  - library-maintainer
  - ci-owner
level: intermediate
canonical_for:
  - scanner-setup-by-toolchain
summarizes:
  - client-toolchains
depends_on:
  - abicheck/extract/header_ast_backend.py
  - abicheck/model/header_ast_frontends.py
  - abicheck/buildsource/project_targets.py
lifecycle: active
generated: false
---

# Scanner Setup by Toolchain

What abicheck can check depends on what you give it, and on which client
compilers you promise to support. This page answers two questions: which
setup fits what you have, and how to cover more than one client toolchain.

## 1. Start from what you have

| You have | Evidence | What to install | What you get | What stays unchecked |
|---|---|---|---|---|
| The two binaries only | L0/L1 | nothing | exported symbols, versions, SONAME, binary-only removals | types and layout. Without type evidence on either side, an unchanged-looking pair reads `UNCONFIRMED` (exit 1), not a clean pass. |
| + debug info (DWARF/PDB) | types from the binary | nothing | compiled layout, signatures, member offsets | the header contract: macros, inline code, what clients actually see |
| + public headers (`-H`) | L2 | a header backend (below) | public surface and types as a client compiler sees them; layout from the backend where debug info does not already give the producer's layout | build-flag drift, source-only changes |
| + `compile_commands.json` or build data | L3 | the project's compiler | flag and toolchain drift, the header parse under the real flags | source-level behavior |
| + sources | L4/L5 | the project's compiler | inline, template and macro body changes | — |

The levels are explained in [Evidence &
Detectability](../learn/evidence-and-detectability.md). `--depth` is
covered in [Evidence Depth](evidence-depth.md).

**Before a real run**, `abicheck compare --dry-run` shows which header
backend the run will use and whether its tool is installed, and estimates
the cost. It does not parse your headers. During a run:

- **ELF:** a header pass that needs CastXML fails before extraction when
  CastXML is missing.
- **PE and Mach-O:** a missing backend, or headers whose declarations
  cannot be bound to the exports, fall back to the export table. The report
  shows `surface_scope.confidence: reduced` with a reason
  (`header-backend-unavailable`, `export-binding-unresolved`).

## 2. Pick a header backend

The backend is a configuration key, `compile.frontend` in `.abicheck.yml`.
There is no dedicated CLI flag; for one run, pass `--set
compile.frontend=<backend>`. The `ABICHECK_AST_FRONTEND` environment
variable applies only when the configuration sets no `compile.frontend`.

Choose the header reader and the compiler separately. `compile.frontend`
selects the reader. `compile.compiler` selects the compiler executable.
For CastXML, that executable supplies the preprocessing environment and
compiler include paths. CastXML's bundled Clang parses the translation unit
and calculates layout.

| Setup | `compile.frontend` | Example `compile.compiler` | What the check sees | Setup and limits |
|---|---|---|---|---|
| Native Clang | `clang` | `/usr/bin/clang++-18` | The selected Clang parses headers and provides its AST. | Install Clang. Header layout coverage differs from CastXML. |
| AdaptiveCpp generic SYCL | `clang` | `acpp` | The wrapper supplies the SDK and target macros for header parsing and source replay. | With `compile.frontend: clang`, a compile database that names an installed `acpp` and records `--acpp-targets=generic` selects the driver from PATH. For a header-only scan, set `compile.compiler: acpp` and put `--acpp-targets=generic` in `compile.options`. |
| Native GCC | `gcc` | `/usr/bin/g++-14` | The selected GCC parses headers and supplies its own computed layout through the plugin. | Linux ELF or header-only C/C++. Install matching plugin development headers and build the plugins once. Experimental, with partial assurance. |
| CastXML with Clang | `castxml` | `/usr/bin/clang++-18` | Clang's environment with parsing and layout from CastXML's bundled Clang. | Install CastXML and the selected driver. The bundled Clang may differ in version or feature support from the selected Clang. |
| CastXML with GCC | `castxml` | `/usr/bin/g++-14` | GCC's environment with parsing and layout from CastXML's bundled Clang. | Install CastXML and the selected driver. Layout rules, builtins and supported syntax can differ from native GCC. |

`auto` normally resolves to CastXML. Pin the reader and compiler in CI when
the client toolchain is part of the contract. `hybrid` combines CastXML and
direct Clang through two header parses. See [Header-Backend Capabilities](../reference/header-backend-capabilities.md)
and [Native GCC](native-gcc.md) for the detailed limits.

### Select the setup in config, CLI or GitHub Actions

For example, to use CastXML with the GCC environment:

```yaml
compile:
  frontend: castxml
  compiler: /usr/bin/g++-14
  lang: c++
  std: c++20
```

Pass an explicit trusted `--config` when the file selects a compiler
executable. For a one-off CLI override, use `--set compile.frontend=clang`
or `--set compile.frontend=gcc`. With CastXML, change the compiler to
select the other compiler environment. Run `abicheck compare --dry-run`
to see the frontend selection. Native GCC validates the selected driver
and matching plugin at extraction.

For the root GitHub Action, pass the config as `build-config` or use its
`set` input. This example selects native Clang and pins its driver:

```yaml
with:
  set: |
    compile.frontend=clang
    compile.compiler=/usr/bin/clang++-18
```

The reusable workflows `check-single.yml` and `check-project.yml` instead
expose the `frontend` and `compiler` inputs. This example selects CastXML
with a GCC environment:

```yaml
with:
  frontend: castxml
  compiler: /usr/bin/g++-14
```

For native GCC, install a matching driver and build its plugins before
running the Action. The backend selector alone does not provision them.
See [GitHub Action Inputs](../reference/github-action-inputs.md) for the
root Action and reusable workflow input names.

## 3. One library, several client toolchains

If your public headers depend on the compiler, the standard or the standard
library, each client toolchain sees its own ABI. [Client
Toolchains](../learn/client-toolchains.md) explains why. Check each
supported client separately, then read the strictest result.

### A single local check per client

Dump and compare once per client, each with its own backend and flags.
Keep both sides of a comparison under the same client context:

```bash
abicheck compare old/libfoo.so new/libfoo.so --header old=old/include --header new=new/include --set compile.frontend=gcc -o json=gcc-clients.json
```

```bash
abicheck compare old/libfoo.so new/libfoo.so --header old=old/include --header new=new/include --set compile.frontend=clang -o json=clang-clients.json
```

Do not compare a snapshot taken for GCC clients with one taken for Clang
clients: they describe different contracts. abicheck refuses such a pair
with exit `16` (`not_comparable`) when both snapshots record their compile
context; an older snapshot without one cannot be checked this way.

### Declaring client toolchains for CI

In a project configuration, each profile can carry a `consumer_compile:`
overlay: the compiler, standard, standard library and backend your clients
use, separate from the `compile:` block that describes how the library was
built.

```yaml
profiles:
  linux-gcc14-clients:
    contract: true
    compile:
      compiler_family: gcc
      binding: gcc14
    consumer_compile:
      compiler_family: gcc
      binding: gcc14
      standard: gnu++17
      frontend: gcc
  linux-clang20-clients:
    contract: true
    compile:
      compiler_family: gcc
      binding: gcc14
    consumer_compile:
      compiler_family: clang
      binding: clang20
      standard: c++20
      stdlib: libc++
      frontend: clang
```

Each profile becomes its own cell in the check matrix. The candidate
binary's headers are parsed under that profile's client context, and the
aggregate reconciles findings across profiles. Field reference:
[Project Targets Schema](../reference/project-targets-schema.md). End to
end: [Multi-Platform scenario](../integration/scenarios/multi-platform.md).

!!! warning "Current limits"
    A compiler-version mismatch in a binding is caught by `project
    validate --toolchain-bindings`, not yet before extraction on
    `dump`/`compare`. This is tracked in the
    [parity plan](../contribute/plans/header-backend-parity-and-client-matrix.md).

## Checklist

- [ ] Give the richest evidence you have: headers at least, debug info if
      you ship it.
- [ ] Install the header backend that matches your client compiler, and
      confirm with `--dry-run`.
- [ ] List the client toolchains you support (compiler family, standard,
      standard library, target).
- [ ] More than one, or headers with compiler branches? Run one check per
      client.
- [ ] Treat `confidence: reduced` and `UNCONFIRMED` as "not checked", not
      as "compatible".

### Comparing an installed SDK across release clients

Put the per-client snapshots in one ZIP release asset. Verify the asset against
your release checksum before calling the Action. In `release-clients.yml`,
select an exact ZIP member for each client.

```yaml
config: sdk.yml
clients:
  gcc:
    baseline: release-baseline.zip
    baseline-member: gcc.bundlefacts.zip
    profile-map: {native-clang: castxml-gcc}
  clang:
    baseline: release-baseline.zip
    baseline-member: clang.bundlefacts.zip
```

Create the release baseline from the same matrix. One command captures every
client with its own `profile-map`, checks that each client has every library in
`release.libraries` at header depth, with its required headers parsed by the
frontend its profile selects, and only then writes the archive:

```sh
abicheck project capture-baselines release-sdk release-clients.yml \
  -o release-baseline.zip --label "$TAG" --receipt capture.json
```

Each client is stored under its `baseline-member` (or, without one, its
name), so the matrix reads the result directly. A matrix with a single client
and no `baseline-member` produces a plain BundleFacts archive, which is the
main-branch case. Clients whose config and resolved per-library profiles are
identical share one capture; anything weaker, such as a matching `.so` name, is
not treated as equivalent. An unknown profile, a missing library or header, an
unavailable compiler (for example no `icpx` for the SYCL profile) or a frontend
that recorded a different producer fails the command, naming the client,
library and missing item, and leaves no archive at the output path.

The lower-level `pack-baselines` command still packs BundleFacts archives you
captured yourself:

```sh
abicheck project pack-baselines release-baseline.zip \
  gcc.bundlefacts.zip clang.bundlefacts.zip
```

The command stores identical sections once. During comparison, each client
reads its profile directly from the shared archive. Newly packed archives
store surface graphs separately and read them on first access. Pack the
baseline with the same abicheck version used by the comparison. The same
matrix also accepts a ZIP containing individual BundleFacts archives.
Publish and verify the SHA-256 of the outer archive as part of your release
process.

The shared `sdk.yml` assigns a header profile to each library. This example
uses oneDAL's four CPU libraries and two SYCL libraries.

```yaml
profiles:
  castxml-gcc:
    compile: {frontend: castxml, binding: gcc, standard: c++17}
  native-clang:
    compile: {frontend: clang, binding: clang, standard: c++17}
  sycl:
    compile:
      frontend: clang
      binding: dpcpp
      standard: c++17
      args: [-fsycl]
      abi_macros: {ONEDAL_DATA_PARALLEL: "1"}
release:
  bindings: {gcc: g++-13, clang: clang++-18, dpcpp: icpx}
  libraries:
    libonedal.so:
      profiles: [native-clang]
      headers: [include/oneapi/dal.hpp]
      includes: [include]
    libonedal_core.so:
      profiles: [native-clang]
      headers: [include/daal.h]
      includes: [include]
    libonedal_parameters.so:
      profiles: [native-clang]
      headers: [include/oneapi/dal/detail/parameters/system_parameters.hpp]
      includes: [include]
    libonedal_thread.so:
      profiles: [native-clang]
      headers: [include/daal.h]
      includes: [include]
    libonedal_dpc.so:
      profiles: [sycl]
      headers: [include/daal.h, include/oneapi/dal.hpp]
      includes: [include]
    libonedal_parameters_dpc.so:
      profiles: [sycl]
      headers: [include/oneapi/dal/detail/parameters/system_parameters.hpp]
      includes: [include]
scope:
  on_incomplete: block
resource_limits:
  max_bundle_facts_decode_nodes: 25000000
```

`profile-map` replaces the named profile on the candidate side for every
library assigned to it. The GCC client selects CastXML with GCC for the four
CPU libraries. The Clang client uses native Clang for those four. Both clients
use the two `icpx -fsycl` captures, which the cache shares when the extraction
inputs match. Each comparison checks its stored baseline's extraction provenance
against the candidate's. Match the compiler versions, options, and header roots
used to publish each snapshot. The matrix also accepts the flat form with
`baseline` and `config` on each client entry.

The example raises the stored snapshot decode limit for the large oneDAL SYCL
umbrella header. For smaller SDKs, omit `resource_limits` to use the default.

```yaml
- uses: abicheck/abicheck/actions/capture-baselines@main
  id: baseline
  with:
    sdk: release-sdk
    matrix: release-clients.yml
    output: release-baseline.zip
    label: ${{ github.ref_name }}
# Upload ${{ steps.baseline.outputs.baseline }} and its SHA-256 as the release asset.
```

The pull-request check needs one step:

```yaml
- uses: abicheck/abicheck/actions/compare-clients@main
  with:
    sdk: candidate-sdk
    matrix: release-clients.yml
    policy: .github/abi-policy.yml
    new-label: ${{ github.sha }}
    reports: abi-reports/release
    allow-breaking: ${{ contains(github.event.pull_request.labels.*.name, 'API/ABI breaking change') }}
    jobs: 2
    job-memory-gib: 6
- uses: actions/upload-artifact@v4
  if: always()
  with: {name: abi-reports, path: abi-reports}
```

### Baseline from a GitHub Release checksum manifest

Publish the archive from `capture-baselines` as a release asset and commit a
`sha256sum -c` compatible manifest naming it, with one tag line:

```text
# release_tag=2026.0.0
bd53c5d98f7cd43d039352c24499eb8a3369e27dae2976225a41f8fdcc72a3a2  abicheck-baseline-linux-x86_64-icx-avx2-gen7.zip
```

Every client in the matrix points at the same `baseline` path and selects its
profile with `baseline-member`. `release-manifest` downloads the asset with
that exact name from the tagged release of the current repository once,
checks its SHA-256 before anything opens it and writes it to that path. A
missing release or asset, a digest mismatch, a second tag or checksum entry,
a malformed digest or a file name with path components fails the step. The
job needs `permissions: contents: read`. `actions/release-manifest` reads the
tag with the same parser, for steps that run before the comparison.

Before, each consumer parsed the manifest itself:

```yaml
- name: Download release baseline
  env: {GH_TOKEN: "${{ github.token }}"}
  run: |
    tag=$(sed -n 's/^# release_tag=//p' .ci/abi/release-baseline.sha256)
    asset=$(awk '!/^#/ && NF {print $2}' .ci/abi/release-baseline.sha256)
    gh release download "$tag" --pattern "$asset" --dir .ci/abi
    (cd .ci/abi && sha256sum -c release-baseline.sha256)
    mv ".ci/abi/$asset" .ci/abi/release-baseline.zip
    echo "tag=$tag" >> "$GITHUB_OUTPUT"
  id: release
- uses: actions/checkout@v4
  with: {repository: your-org/compiler, ref: "${{ steps.release.outputs.tag }}", path: compiler}
- uses: abicheck/abicheck/actions/compare-clients@main
  with: {sdk: candidate-sdk, matrix: .ci/abi/release-clients.yml}
```

After:

```yaml
- uses: abicheck/abicheck/actions/release-manifest@main
  id: release
  with: {manifest: .ci/abi/release-baseline.sha256}
- uses: actions/checkout@v4
  with: {repository: your-org/compiler, ref: "${{ steps.release.outputs.tag }}", path: compiler}
- uses: abicheck/abicheck/actions/compare-clients@main
  with:
    sdk: candidate-sdk
    matrix: .ci/abi/release-clients.yml   # gcc and clang: baseline: release-baseline.zip + baseline-member
    release-manifest: .ci/abi/release-baseline.sha256
```

The check against `main` keeps using `capture-baselines` into the matrix's
baseline path and `compare-clients` without `release-manifest`.

Both Actions prepare the native GCC plugin when a selected profile uses native
GCC (`prepare-gcc-plugin`, default `true`): on Ubuntu they install the
`gcc-N-plugin-dev` package for the configured compiler, build or reuse the
plugin, and check that it loads in that GCC before the analysis starts. A
CastXML/Clang/SYCL-only matrix skips this. Locally, or on a prepared runner:

```sh
abicheck project prepare-frontends release-clients.yml --build-gcc-plugin
# or point ABICHECK_GCC_PLUGIN at an installed plugin file or directory
```

`allow-breaking` (`compare-clients --allow-breaking`) changes only the gate.
The matrix passes when every declared client either has no blocking findings or
is blocked only by an ABI/API break. A missing report, a library from
`release.libraries` that was not compared, incomplete scope, non-comparable
inputs, an analysis error or a crashed worker fail the run in both modes, even
when another client's break was approved. Each report keeps its verdict,
findings and reasons. The decision is written to `abi-reports/release/gate.json`
(`pass`, `pass_with_approved_break`, `fail_break` or `fail`), to the job summary
and to the Action's `gate` output; reports exist for upload on failure too.

The runner must have the compilers named in the configs. The job summary
lists the library coverage, verdict, exit reason and report paths for each
client. Both JSON and Markdown reports retain the bundle findings. The memory
estimate applies to each concurrent client comparison. abicheck lowers the
worker count when the machine or container has less available memory.

For a separate check against main, build or restore the SDK for the exact
base revision, then capture it with the shared configuration's default profiles.

```bash
abicheck project capture-baselines main-sdk main-clients.yml \
  -o main.bundlefacts.zip --label "$MAIN_SHA"
```

Use the same `main-clients.yml` in a second Action invocation with
`reports: abi-reports/main`, for example `config: sdk.yml` and
`clients: {castxml-gcc: {baseline: main.bundlefacts.zip, profile-map: {native-clang: castxml-gcc}}}`, using the `castxml-gcc` profile defined in `sdk.yml` above. The report records the caller's revision label
and the binary's SHA-256 separately. The label follows the workflow's choice
of input. The hash identifies its contents.

If the SYCL runtime is staged outside the SDK, see [external ELF provider
configuration](multi-binary.md#external-elf-providers) for verifying its
versioned exports.

The matrix uses a temporary snapshot cache by default. For repeated runs in
the same job, set `ABICHECK_TEMPORARY_SNAPSHOT_DIR` to the same private
runner directory. A worker whose process stops releases its lock. Each retry
validates the input key and the recorded header dependencies before using
a cached snapshot. Debug-level comparison logs include the input key and
the reason an existing entry could not be used.
