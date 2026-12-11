### Added

- **Knowledge pack, fourth slice (ADR-098): predictions vs observations.** When
  both sides carry build data and the comparison records a change to a flag the
  witnessed pack knows (`-fpack-struct`, `-fshort-enums`, `-mms-bitfields`),
  the compare report now says which findings that change should cause and
  whether this comparison shows them: `knowledge.predictions` in JSON (report
  schema 7.14) and a **Predictions vs observations** table in Markdown. Each
  predicted kind is `confirmed`, `not_observed` (observable, but no affected
  type surfaced) or `unobservable_here` (with the evidence to add). A
  suppressed flag change still triggers its prediction. Report-only: findings,
  verdict and exit code are unchanged.
