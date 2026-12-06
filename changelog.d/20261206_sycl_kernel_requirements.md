### Added

- Seven SYCL findings, read from the DPC++ device-image property sets in the host binary. Each was checked with icpx 2026.2.0, and each of these edits used to compare clean or show up only as generic symbol noise.
  - `sycl_kernel_aspect_required` (BREAKING): a kernel now requires a device aspect, such as `fp64`, so devices without it refuse the kernel.
  - `sycl_kernel_launch_size_required` (BREAKING): a kernel now requires a fixed work-group or sub-group size, so launches with any other size fail.
  - `sycl_device_global_size_changed` (BREAKING): a `device_global` changed size.
  - `sycl_spec_constant_size_changed` (BREAKING): a `specialization_id` changed size.
  - `sycl_kernel_removed` (RISK): a kernel is no longer in any device image.
  - `sycl_spec_constant_removed` (RISK): a specialization constant was removed.
  - `sycl_spec_constant_default_changed` (RISK): a specialization constant's default value changed, so every consumer that never sets it computes differently.
- Only x86-64 ELF64 libraries are read.
