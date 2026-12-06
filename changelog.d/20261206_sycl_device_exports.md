### Added

- SYCL: a `SYCL_EXTERNAL` function no longer listed in a DPC++ device image's
  `SYCL/exported symbols` property set is reported as
  `sycl_device_export_removed` (breaking: device code in another image that
  calls it fails to link when the runtime builds the program). abiforge
  generates the edit on `c_elf` without a SYCL toolchain. Snapshots record
  the export list; the extractor generation is now 133.
