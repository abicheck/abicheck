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
- **Knowledge pack: five more witnessed rules (ADR-098).** gcc 13 and clang 18
  probes now witness `-fshort-wchar`, `-mlong-double-64`, `-D_GLIBCXX_DEBUG`,
  `-fvisibility=hidden` (exports vanish) and, on gcc, `-fabi-version`
  (vector mangling). Their predictions, blind spots and remedies appear in the
  compare report, and a header parse given one of the three layout switches is
  no longer reported as `layout_build_config_unverified`.
- **Build-option hazard lint for single-build audits (ADR-098 slice 5).**
  `compare --no-baseline` now reports a `build_config_layout_hazard` finding
  for each public record holding a `wchar_t`, `long double` or libstdc++
  container member, whose size gcc and clang were witnessed changing under
  `-fshort-wchar`, `-mlong-double-64` or `-D_GLIBCXX_DEBUG`. `std::string`
  and `std::array` are not reported: debug mode leaves them alone. The
  finding is advisory (`COMPATIBLE_WITH_RISK`) and names the knowledge-pack
  rule and a remedy. Only records the public headers reach are linted, a
  `const` or array-wrapped container member counts, and a library whose
  binary records a compiler the rule does not cover (MSVC) gets no finding;
  an unrecorded or unwitnessed compiler version is said in the finding.
  Prediction entries carry `toolchain_scope` (`witnessed`, `extrapolated` or
  `unknown`).
