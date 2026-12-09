### Fixed

- Reuse DPC++ host snapshots across compatible SDK comparison profiles when the driver explicitly rejects the C builtin ABI probe in SYCL mode. Track system headers through the host compiler's dependency file before reusing a snapshot. Preserve the same ABI evidence and retry transient probe failures.
