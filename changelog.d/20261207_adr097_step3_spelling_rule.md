### Changed

- **The extern-"C" spelling decision is one binding rule (ADR-097 step 3).** CastXML's override that spells a C++-guessed function or variable by its bare name, when only the bare name is exported, is now `bind_spelling` over a recorded lookup. The C++-file evidence is split into an export-free header part and an export-dependent part. The parsers record both spelling outcomes, with the mangled name, linkage, noexcept/ref-qualifier/pack facts and entity identity each implies. The equivalence harness re-decides both rules from the neutral surface and matches the export-bound parse field by field. Output is unchanged.

### Fixed

- **clang snapshots stored the wrong inline fact for redeclared functions.** When a function was declared once and later defined `inline`, the fold marked every redeclaration inline but left `is_inline_fact` at `False`. A stored snapshot (which keeps the fact) then disagreed with the live result, and `dataclasses.replace` reverted the flag. The fold now sets both. The extractor generation is 137; re-dump clang baselines to pick up the fix.
