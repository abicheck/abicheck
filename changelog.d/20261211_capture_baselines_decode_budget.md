### Fixed

- `project capture-baselines` now validates each capture with the
  `resource_limits.max_bundle_facts_decode_nodes` budget from that client's
  config (and packs with at least that budget) instead of the 1M-node default,
  so a large SDK that `dump` and `compare-clients` already accept no longer
  fails with "unreadable capture".
