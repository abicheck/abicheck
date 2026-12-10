### Added

- **Witnessed compatibility knowledge pack, first slice (ADR-098)**: a new
  `abicheck.model.knowledge` package with the rule shape, a strict loader,
  validation against the `ChangeKind` catalog and ADR-093 `observable_at`
  (a rule may narrow, never widen), and per-toolchain scope (witnessed,
  extrapolated, out of scope). `python -m abiforge.run.knowledge_export`
  generates the committed `pack.json` from abiforge receipts. The pack ships
  empty. Nothing reads it in `compare` yet, so verdicts, exit codes and
  reports are unchanged.
