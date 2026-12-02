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

| `compile.frontend` | Install | Choose it when | Known gaps today |
|---|---|---|---|
| `castxml` (default) | CastXML | the default; most complete fact coverage | emulates the system `cc`/`c++`, so it sees *that* compiler's header branches only; drops `= delete`d members, elides defaulted template arguments and inline namespaces from names, records no data size |
| `clang` | clang | Clang is your client compiler, or CastXML cannot parse the headers | sees only explicitly instantiated template specializations (see the parity plan) |
| `gcc` | GCC + matching `gcc-N-plugin-dev`, plugins built once | GCC is your client compiler and you want GCC itself to read the headers (Linux ELF only, experimental) | experimental: partial assurance, no template overload constraints or macro comparison; see [Native GCC](native-gcc.md) |
| `hybrid` | both CastXML and clang | recovering facts each backend gets wrong alone | the cost of two parses |

The per-fact contract is in [Header-Backend
Capabilities](../reference/header-backend-capabilities.md). The measured
comparison of the three backends, and the criteria for changing the
default, are in the [header-backend parity
plan](../contribute/plans/header-backend-parity-and-client-matrix.md).

**Rule:** parse the headers with a backend of the same family as the
clients you care about. CastXML emulates whatever the system `cc`/`c++`
is, which may be GCC or Clang; check which before letting it stand in for
GCC clients. Native GCC *is* GCC. Clang is Clang.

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
- uses: abicheck/abicheck/actions/compare-clients@main
  with:
    sdk: candidate-sdk
    matrix: release-clients.yml
    policy: .github/abi-policy.yml
    new-label: ${{ github.sha }}
    reports: abi-reports/release
    jobs: 2
    job-memory-gib: 6
```

The runner must have the compilers named in the configs. The job summary
lists the library coverage, verdict, exit reason and report paths for each
client. Both JSON and Markdown reports retain the bundle findings. The memory
estimate applies to each concurrent client comparison. abicheck lowers the
worker count when the machine or container has less available memory.

For a separate check against main, build or restore the SDK for the exact
base revision, then capture it with the shared configuration's default profiles.

```bash
abicheck dump main-sdk --config sdk.yml --depth headers \
  --label "$MAIN_SHA" --bundle-facts-out main.bundlefacts.zip
```

Use a second Action invocation with `reports: abi-reports/main` and a
`main-clients.yml` containing `config: sdk.yml` and
`clients: {clang: {baseline: main.bundlefacts.zip}}`. The report records the caller's revision label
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
