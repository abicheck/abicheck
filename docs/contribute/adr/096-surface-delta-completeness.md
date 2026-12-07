# ADR-096: Every Observed Surface Difference Is Explained or Reported — the Unexplained Surface Delta

**Date:** 2026-12-06
**Status:** Proposed — design only; no behaviour change until accepted.
Extends ADR-067 ("record before disposing") from policy back to detection,
and ADR-093 (declared observability) from kinds to the snapshot diff.

## Context

abicheck is positioned not only as a gate for breaks but as the tool that
tells a maintainer *what changed* in their API/ABI surface (`vision.md`,
"Change governance and evolution"). Today the guarantee runs one way: a
detector that fires produces a finding, and ADR-067 keeps that finding
visible through every policy disposition. A difference between two
snapshots that **no detector models** produces nothing at all. The report
then reads "no changes" or "compatible" for a pair that did change.

The catalog shows where detectors were written. Of ~445 `ChangeKind`s,
~350 are `BREAKING`, `API_BREAK` or `COMPATIBLE_WITH_RISK`; only 25 are
compatible additions and 59 compatible modifications. Compatible
modifications (a new default argument, `noexcept` or `[[nodiscard]]`
added, a parameter renamed, a deprecation attribute added or removed) are
the changes a "show me the surface delta" user most wants listed, and the
ones most likely to fall through silently.

There is no oracle that says "these two snapshots differ in N places, and
the findings account for M of them".

**Measured example (2026-12-06).** `abicheck dump` of oneDAL 2026.3.0
(`libonedal.so.4` with `oneapi/dal.hpp`) records 2,410 functions and 360
types, but no uninstantiated class template: `kmeans::descriptor<Float,
Method, Task>`, `descriptor_base<Task>` and their accessors (about 167 class
templates and ~1,500 `get_`/`set_` members in the public headers) are not in
the snapshot at all. A change there is invisible to the structural diff as
well as to the detectors, so D1 alone cannot catch it. D6 below addresses
this: the residual is only as complete as the snapshot. A related gap, an
exported instantiation of a public class template missing from the public
contract, was closed by [ADR-049's 2026-12-06
amendment](049-contract-relevance-and-compatibility-configuration.md)
([archive](../archive/known-gaps-closed.md)).

## Decision

### D1 — A structural surface diff is computed beside the detectors

`compare/` gains one checker-independent structural diff over the two
`AbiSnapshot`s: entity identity → field-wise comparison of the serialized
public-surface projection (the same projection storage digests), producing
a set of *surface differences* `(entity_id, field_path, old, new)`. It does
not classify, judge or gate; it only records that something differs.

### D2 — Each finding declares the surface differences it explains

A finding carries (or its kind's metadata derives) the
`(entity_id, field_path)` coverage it accounts for. ADR-093's declared
relations are reused so a subsumed finding's coverage still counts.

### D3 — The residual is reported, never dropped

`residual = differences − ⋃ explained`. Each residual entry becomes one
finding of a new kind `UNCLASSIFIED_SURFACE_CHANGE` (`COMPATIBLE_WITH_RISK`,
entity from the difference, before/after values verbatim). Its default
verdict means an unexplained change can never read as a clean `COMPATIBLE`
or "no changes", and never manufactures a break (ADR-090's rule: weaker
understanding narrows the conclusion). It goes through the normal
disposition ledger, so it can be suppressed or acknowledged by rule, and
the suppression stays visible.

### D4 — Noise is excluded by declaration, not by omission

Fields that carry no contract meaning (source line numbers, extraction
provenance, ordering of unordered sets) are excluded by an explicit,
reviewed list in `compare/`, each with a reason. A field is never excluded
just because no detector reads it.

### D5 — The residual is a coverage metric

The report's `analysis_caveats` and the JSON report gain
`surface_delta: {differences, explained, unexplained}`. abiforge records
the residual per edit operator (ADR plan WS below), so "which kinds are
missing" becomes a measured list instead of a guess.

### D6 — Snapshot coverage is declared, not assumed

The structural diff sees only what extraction recorded. Each snapshot
declares which declaration families it collected (for example functions,
records, enums, class templates, aliases, macros) with ADR-062 fact status;
`surface_delta` reports a family as `not_collected` instead of counting it
as zero differences. A family that is `not_collected` on either side keeps
the pair from reading "no surface changes".

## Consequences

- A pair that changes only in an unmodeled field stops reading
  `COMPATIBLE`/"no changes"; with default severity it reads
  `COMPATIBLE_WITH_RISK`, exit code unchanged (risk does not gate by
  default). This is the one visible behaviour change and needs a
  migration note.
- Each new residual class found in practice is closed by adding a real
  kind (AGENTS.md "Adding a new ChangeKind"), which removes it from the
  residual; `UNCLASSIFIED_SURFACE_CHANGE` counts should trend to zero.
- Stored-snapshot comparisons must use the same projection; a snapshot
  whose schema lacks a field reports it as not compared, not as a
  difference.

## Implementation slices

1. **S1** `compare/surface_delta.py` (D1, D4) + unit tests on hand-built
   snapshots; report-only `surface_delta` counts, no new kind.
2. **S2** coverage declarations for the most common kinds (D2); measure
   the residual on `examples/` and the abiforge corpus.
3. **S3** `UNCLASSIFIED_SURFACE_CHANGE` (D3), report schema bump, golden
   updates, migration note.
4. **S4** abiforge per-operator residual and a no-op-edit noise lane
   (identical surface must give zero differences).

## Alternatives considered

- **Only add more detectors.** Never reaches a guarantee: without an
  oracle nobody knows what is still missing.
- **Report the raw structural diff as the primary output.** Loses the
  classification and impact users rely on; the residual design keeps
  findings primary and the raw diff as the safety net.
