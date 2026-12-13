### Changed

- **Knowledge causes apply to Intel icx builds** — the dual-ABI,
  hidden-visibility and lost-RTTI cause rules now declare the `icx` compiler
  family, so an icpx-built library (e.g. oneDAL) gets its probable causes
  named, marked `extrapolated` because no icx witness exists (ADR-098).
