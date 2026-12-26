### Fixed

- `deps tree` and `deps compare` on a Windows host look for `--search-path` inside `--root`. The directory was searched for on the host's own drive and refused as missing.
- Header and build files that abicheck reads and writes for its probes are UTF-8 on every host. On Windows they used the system code page.
