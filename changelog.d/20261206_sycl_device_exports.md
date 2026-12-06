### Added

- SYCL: a `SYCL_EXTERNAL` function no longer listed in a DPC++ device image's
  `SYCL/exported symbols` property set is reported as
  `sycl_device_export_removed` (breaking: device code in another image that
  calls it fails to link when the runtime builds the program). abiforge
  generates the edit on `c_elf` without a SYCL toolchain. Snapshots record
  the export list; the extractor generation is now 133.

### Fixed

- A library built with `icpx -fsycl` no longer reports
  `exported_object_alignment_reduced` for the `sycl::_V1::detail` objects the
  SYCL runtime headers instantiate per kernel (`CompileTimeKernelInfo`,
  `getDeviceKernelInfo`'s local `Info` and its guard). Their address-derived
  alignment moved with every kernel edit; no consumer binds to them. The
  SYCL runtime library itself keeps them as its own surface.
