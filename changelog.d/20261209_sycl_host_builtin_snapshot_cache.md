### Fixed

- Reuse DPC++ host snapshots across compatible SDK comparison profiles when the driver explicitly rejects the C builtin ABI probe in SYCL mode. Preserve the same ABI evidence and retry transient probe failures.
