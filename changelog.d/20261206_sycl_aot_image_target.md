### Fixed

- A removed AOT CPU device image (`-fsycl-targets=spir64_x86_64`) is now reported as `sycl_image_target_removed`. The image is a native ELF object, not SPIR-V. The reader now takes its target from the image's `e_machine` instead of reporting `sycl_image_coverage_unknown`. Intel GPU AOT images still report coverage unknown, because images for different devices share one machine value.
