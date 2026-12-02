### Added

- Compare release baselines for several clients against one installed SDK with
  `compare-clients` and the `actions/compare-clients` action. The clients share
  a temporary zstd-3 snapshot cache and each gets Markdown and JSON reports.
- Define a mixed-toolchain client matrix with one SDK configuration and
  per-client `profile-map` overrides. Libraries with identical extraction
  inputs share a capture across clients, including common SYCL libraries.
- Count recursive header-graph and closure-identity visits and record peak
  Python RSS with `scripts/profile_capture_walks.py` on Linux.

### Fixed

- Private, nonvirtual methods with no ELF export can be deleted or removed
  without blocking a client comparison. The surface disposition remains visible.
