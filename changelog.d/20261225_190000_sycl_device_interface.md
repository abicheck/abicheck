### Fixed

- **A SYCL kernel argument that the kernel never reads no longer makes a
  launch-compatible change a finding.** DPC++ removes such an argument from the
  device code and records its position, and the runtime skips the value that a
  client gives for it. abicheck compared the arguments that were left, so a kernel
  that stopped reading an argument, or added one it does not read, reported
  `sycl_kernel_argument_abi_changed`. It now gives each argument the position a
  client uses. A snapshot written by an earlier version has no positions and is
  compared as before.
- **A SYCL specialization constant that keeps its size and moves or resizes a
  member is reported** as `sycl_spec_constant_size_changed`, with the member sizes
  and offsets on each side. When the defaults were equal, such as
  `{int a; long c;}` changed to `{long c; int a;}`, the change was silent and a
  client's values reached the wrong members.
