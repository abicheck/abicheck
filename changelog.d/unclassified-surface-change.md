### Added

- **Opt-in report of unexplained surface changes** — with
  `.abicheck.yml`'s `assurance.unclassified_surface: true` (or
  `--set assurance.unclassified_surface=true`, or the typed
  `CompareRequest.unclassified_surface`), `compare` reports every recorded
  surface difference that no other finding explains as the new
  `unclassified_surface_change` kind (`COMPATIBLE_WITH_RISK`), with its
  before/after values. Off by default: existing runs are unchanged
  (ADR-096, accepted).
