### Fixed

- `--sysroot /` (or `compile.sysroot: /`, `-I /`, `CPATH=/`) no longer makes
  abicheck hash the whole filesystem and hang in `/proc`. A running system's root,
  a kernel virtual filesystem, or a tree of more than 250,000 files is not
  digested for the snapshot cache; the dump runs uncached instead.
