### Added

- **Witnessed compatibility knowledge pack, first slice (ADR-098)**: a new
  `abicheck.model.knowledge` package with the rule shape, a strict loader,
  validation against the `ChangeKind` catalog and ADR-093 `observable_at`
  (a rule may narrow, never widen, on every platform and architecture it
  names), and per-toolchain scope (witnessed,
  extrapolated, out of scope). `python -m abiforge.run.knowledge_export`
  generates the committed `pack.json` from abiforge receipts. The pack ships
  empty. Nothing reads it in `compare` yet, so verdicts, exit codes and
  reports are unchanged.
- **Knowledge pack, second slice (ADR-098)**: `python -m
  abiforge.run.knowledge_witness` builds probes with real compilers and
  records which options change layout or mangling. The committed pack now
  carries four rules witnessed on gcc 13 and clang 18: `-fpack-struct`,
  `-fshort-enums`, `-mms-bitfields` and `_GLIBCXX_USE_CXX11_ABI`.
  ADR-095's list of layout-affecting compile switches is now read from the
  pack, plus an explicit unwitnessed residue (`-malign-double`). The set is
  unchanged, so findings are identical.
- **Knowledge pack, third slice (ADR-098): blind spots.** The compare report
  gains an optional `knowledge` object (report schema 7.13), and the Markdown
  report a **Blind spots** table. It lists witnessed causes, such as
  `-fshort-enums` or `-fpack-struct`, that the run's evidence cannot observe,
  and the evidence that would observe each one (for example debug info or
  build data). Report-only: findings, verdicts and exit codes are unchanged.
