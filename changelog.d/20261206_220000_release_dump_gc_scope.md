### Performance

- A release `dump --bundle-facts-out` now applies the performance
  profile's relaxed garbage-collector thresholds to its release-level work:
  public-surface reconciliation, finishing and writing. Before, only each
  member's own extraction ran relaxed. On a cold oneDAL dump, cyclic
  collection time drops from ~40 s to ~17 s and the run from ~264 s to
  ~237 s, with identical bundle facts. The `low-memory` profile keeps the
  default thresholds, as before.
