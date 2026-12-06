# abiforge: SYCL coverage

Status (2026-12-06): **step 1 done** — the `sycl` scope bucket
(`abiforge/coverage_scope.py`) is in scope, so the 13 SYCL `ChangeKind`s are
counted in `abiforge/coverage_ledger.json` as `declared_uncovered` instead of
`out_of_scope`. No operator generates them yet; the ledger now reports that
gap instead of hiding it. Steps 2–5 are open.

## Where coverage stands

| Kind | Witness today | Ledger |
|---|---|---|
| `SYCL_PLUGIN_ADDED` / `SYCL_PLUGIN_REMOVED` | `abiforge/run/sycl_plugins.py` (ELF stubs built with `cc`, export lookup only) | uncovered |
| `SYCL_PI_ENTRYPOINT_ADDED` / `_REMOVED` | `sycl_plugins.py` (same stubs) | uncovered |
| `SYCL_OVERLOAD_SET_REMOVED` | `abiforge/run/onedal_sycl.py` (needs icpx, oneDAL, a USM device) | uncovered |
| `SYCL_PI_VERSION_CHANGED`, `SYCL_IMPLEMENTATION_CHANGED`, `SYCL_RUNTIME_VERSION_CHANGED`, `SYCL_PLUGIN_SEARCH_PATH_CHANGED`, `SYCL_BACKEND_DRIVER_REQ_CHANGED` | none | uncovered |
| `SYCL_IMAGE_TARGET_REMOVED`, `SYCL_IMAGE_PACKAGING_CHANGED`, `SYCL_IMAGE_COVERAGE_UNKNOWN` | none | uncovered |

The campaign witnesses are manual: they are not operators, not part of a tier,
and do not raise a `verified_floor`. `abiforge/fixtures/sycl_cpu/run.sh` is the
only execution oracle (OpenCL CPU device).

## The space: standards and constructs

Reference documents: Khronos SYCL 2020 (current revision), the Itanium C++
ABI (the host side is ordinary C++), SPIR-V, the DPC++ offload-bundle /
device-image packaging, the Unified Runtime (formerly PI) adapter ABI, the
`sycl_ext_oneapi_*` extensions, and AdaptiveCpp as a second implementation.

Each row is an ABI boundary. "Kind" names the `ChangeKind` that reports an
edit there; **none** marks a catalog gap (no kind exists).

| Surface | Constructs | Edit that breaks a consumer | Kind |
|---|---|---|---|
| Host library interface | `sycl::queue&`, `device`, `context`, `event`, `buffer`/`accessor`, USM pointers, `property_list` in public signatures; overloads under `#ifdef SYCL_LANGUAGE_VERSION` | overload removed or changed | `SYCL_OVERLOAD_SET_REMOVED`, generic function kinds |
| Runtime library | `libsycl.so.N` SONAME, runtime version | SONAME bump, version change | `SYCL_RUNTIME_VERSION_CHANGED`, `SYCL_IMPLEMENTATION_CHANGED` |
| Cross-module device code | `SYCL_EXTERNAL` functions | device signature change | **none** |
| Device globals | `device_global<T>` | type or property change | **none** |
| Specialization constants | `specialization_id<T>` | type or default change | **none** |
| Kernel arguments | lambda captures, device-copyable structs | layout change of a captured type | generic layout kinds (host side only) |
| Device images | `-fsycl-targets` (spir64, spir64_gen AOT, nvptx64, amdgcn) | target removed, packaging changed | `SYCL_IMAGE_TARGET_REMOVED`, `SYCL_IMAGE_PACKAGING_CHANGED`, `SYCL_IMAGE_COVERAGE_UNKNOWN` |
| Kernel identity | kernel names (`-fsycl-unnamed-lambda`), `kernel_id`, `kernel_bundle` | kernel renamed | **none** |
| Kernel requirements | `[[sycl::device_has]]`/aspects, `reqd_work_group_size`, `reqd_sub_group_size`, kernel properties | requirement added | **none** |
| Adapters | PI/UR entry points, interface version, search paths, driver requirement | entry point removed, version bump | `SYCL_PI_*`, `SYCL_PLUGIN_*`, `SYCL_BACKEND_DRIVER_REQ_CHANGED` |
| Interop | `get_native<backend>`, `backend` enum | native type change | **none** |

Header-only templates (reductions, group algorithms) are API, not ABI; the
consumer-compiles-new-header oracle covers them.

## Steps

1. **Scope and ledger** — done (this change).
2. **Toolchain axis.** A `sycl` config in `abiforge/model/` (intel/llvm
   `clang++ -fsycl` or icpx; AdaptiveCpp later), a `sycl` pytest marker, and a
   CI image with DPC++ and an OpenCL CPU runtime (a new environment
   dependency; justify it in the PR).
3. **`abiforge/operators/sycl.py`.** Operators with declared ground truth for
   each row above; seeds condensed from `fixtures/sycl_cpu`. Fold
   `sycl_plugins.py` stubs in as operators so they run in a tier.
4. **Execution oracle.** Generalize `fixtures/sycl_cpu/run.sh` into a
   `run/` runner: a consumer built against old runs against new on
   `ONEAPI_DEVICE_SELECTOR=opencl:cpu`.
5. **Catalog gaps.** Add `ChangeKind`s for the **none** rows per `AGENTS.md`
   § Adding a new ChangeKind. Several need host+device dual-context L4
   replay ([known gap](../known-gaps.md)); close that with them.

## Measuring progress

`python -m abiforge.coverage ledger --write` regenerates the declared side;
a SYCL kind moves from `declared_uncovered` to `declared_covered` only when an
operator declares it, and into a `verified_floor` only from a tier run.
