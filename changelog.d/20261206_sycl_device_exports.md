### Added

- SYCL: a `SYCL_EXTERNAL` function no longer listed in a DPC++ device image's
  `SYCL/exported symbols` property set is reported as
  `sycl_device_export_removed` (breaking: device code in another image that
  calls it fails to link when the runtime builds the program). abiforge
  generates the edit on `c_elf` without a SYCL toolchain. Images are
  compared one to one when both sides have the same number; when the target
  set changed, only a function no image exports any more is reported.
  An image that exports nothing records an empty list,
  so losing every export (or building without
  `-fsycl-allow-device-image-dependencies`, which fails the importing
  image's link the same way) is reported; nothing is decided against a
  snapshot from an older reader, which records no list. Snapshots record the export list under its own optional
  extension fact `abicheck.elf_sycl_device_exports`; the extractor
  generation is now 133.

### Fixed

- A library built with `icpx -fsycl` no longer reports
  `exported_object_alignment_reduced` for the `sycl::_V1::detail` objects the
  SYCL runtime headers instantiate per kernel (`CompileTimeKernelInfo`,
  `getDeviceKernelInfo`'s local `Info` and its guard). Their address-derived
  alignment moved with every kernel edit; no consumer binds to them. The
  SYCL runtime library itself keeps them as its own surface.
- `sycl_runtime_version_changed` and `sycl_backend_driver_req_changed` now
  come from a live dump, not only from stored snapshots: the runtime version
  is read from its versioned file (`libsycl.so.9.0.0`, `libacpp-rt.so.<…>`)
  and each plugin's driver requirement from the driver SONAME it loads
  (`libze_loader.so.1`, `libOpenCL.so.1`, `libcuda.so.1`, `libamdhip64.so.N`).
  abiforge generates both edits on `c_sycl_rt`.
- `sycl_kernel_removed` is no longer reported for a kernel no consumer can
  name: an unnamed-lambda kernel (named after its enclosing function, so it
  is renamed whenever that function's signature changes), a named kernel
  declared inside a function body (a local type), or the SYCL runtime's own
  `sycl::_V1::detail` wrapper kernels. A kernel named by a namespace-scope
  type is reported as before.
- abiforge generates `sycl_overload_set_removed` on a new gated `cxx_sycl`
  seed (host and `sycl::queue&` overloads of each entry point), so every
  SYCL `ChangeKind` is now generated. A CI job (`sycl-dpcpp` in
  `integration.yml`) installs the pinned DPC++ compiler with
  `scripts/install_dpcpp.sh` and runs the real-icpx SYCL tests, now also
  covering a `device_global` resize and a withdrawn queue-overload family.
- abiforge's `run/sycl_dpcpp.py` builds the SYCL edits with the real DPC++
  compiler, judges them against declared ground truth, and runs a consumer
  built against the old library with the new one on the OpenCL CPU device
  (execution oracle). `tests/test_sycl_icpx.py` drives it.
- SYCL device images in a relocatable object built by the new offload driver
  (`.llvm.offloading`, LLVM `OffloadBinary` v1/v2) now name their targets
  from each entry's triple instead of reporting coverage unknown.
- AdaptiveCpp: a library built by its single-pass compiler
  (`--acpp-targets=generic`) has its embedded HCF container read
  (`extract/sycl_hcf.py`): each device image (target `acpp-<variant>`) and the
  `SYCL_EXTERNAL` functions it exports, so a removed export is
  `sycl_device_export_removed` as for DPC++. Its kernels, named after their
  lambdas, are never reported as removed. CI installs AdaptiveCpp
  (`scripts/install_adaptivecpp.sh`) and runs `tests/test_sycl_acpp.py`.
- OffloadBinary entries written by another offload producer (OpenMP, CUDA,
  HIP) are no longer read as SYCL images, and a section whose parse stops
  part-way keeps one coverage-unknown image beside what was read.
- A device-export list the reader could not read completely, or a malformed
  AdaptiveCpp container, is left undecided instead of "exports nothing";
  images are paired by their kernels, so a reordered link reports no export
  removal.
- abiforge: the real-compiler SYCL runners have a toolchain axis
  (`abiforge/run/sycl_toolchains.py`: icpx for DPC++, acpp for AdaptiveCpp,
  selected by `ABICHECK_SYCL_TOOLCHAIN`), their tests a registered `sycl`
  pytest marker, and each judged edit is recorded as a `sycl`-tier coverage
  cell: `verified_floor["sycl"]` in `abiforge/coverage_ledger.json` now lists
  the ten kinds real builds verify, and CI's sycl job
  (`scripts/run_sycl_lane.py`) fails when one of them is no longer verified.
- An AdaptiveCpp container whose nodes close out of order, that is cut short
  with no terminating NUL, or that holds a malformed image node now leaves its
  exports undecided instead of reporting the exports it lost sight of as
  removed.
