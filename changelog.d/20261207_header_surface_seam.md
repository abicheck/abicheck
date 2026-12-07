### Changed

- **Header parsing gains an observe/bind seam (ADR-097 step 1).** The castxml and clang backends now expose how to re-read one parsed header AST under another binary's export table. `observe()` records the export-independent header surface and `bind()` applies one binary's exports. Binding still re-runs today's parser, so output is unchanged. A new equivalence test checks `bind(observe(X), E)` against the export-bound parse, field by field (normalized `SemanticIR` included), over the example catalog's headers on both backends. ADR-097 is now Accepted.
