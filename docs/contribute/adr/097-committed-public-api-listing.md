# ADR-097: A Deterministic, Reviewable Public-API Listing That Projects Commit

**Date:** 2026-12-06
**Status:** Proposed — design only; no behaviour change until accepted.
Builds on ADR-024 (public surface resolution) and ADR-062 (snapshot
storage); the CLI surface must clear ADR-054's admission bar (it lands
under existing commands, see D3).

## Context

A surface change is only communicated if a reviewer sees it. Today that
requires opening an abicheck report or PR comment. Other ecosystems solve
this with a committed text file of the public API (`cargo public-api`,
API Extractor's `*.api.md`, Kotlin's `apiDump`/`apiCheck`): every change
to the surface appears as an ordinary diff in code review, owned by
CODEOWNERS, with no extra tool in the reviewer's loop.

abicheck already has everything needed to produce one: `dump` writes a
complete `AbiSnapshot`, but as JSON meant for machines, with provenance
and evidence fields that churn between runs and hosts.

## Decision

### D1 — One canonical text rendering of the public surface

`report/` gains a renderer from `AbiSnapshot` to a line-oriented listing:
one declaration per line (or a small stable block for records/enums),
grouped by header then namespace, sorted by stable identity, C/C++
spelling as the header declares it, optional ABI annotations (symbol
version, size/alignment, vtable slot) behind a level switch. It contains
no paths outside the project, timestamps, tool versions or host data, so
the same surface yields byte-identical output on every machine.

### D2 — Levels follow evidence

`api` (declarations only, from headers), `abi` (adds layout, symbol
binding and version, from binary + debug info). A level whose evidence is
missing is an error, not an empty or partial file (ADR-028/050: a failed
extractor is never an empty surface).

### D3 — Surface: an output format, and a check mode

- `abicheck dump ... --format api-listing[=LEVEL] -o api/libfoo.api` writes
  the file (new value of an existing option, no new root command).
- `abicheck compare --against-listing api/libfoo.api NEW` (or a
  `project` sub-mode, decided at implementation under ADR-054) fails with
  a dedicated, documented exit status when the committed listing is stale,
  and prints the unified diff.
- The Action gains `api-listing` / `api-listing-check` inputs mirroring
  the two modes.

The listing check is a freshness check, not a compatibility verdict: it
says the committed file does not describe the built library, never that
the change is breaking. Classification stays with `compare`.

### D4 — The listing and the report agree

A test asserts that for every `examples/` case the set of listing lines
that change equals the set of entities touched by findings plus the
ADR-096 residual. This keeps the two views from diverging.

## Consequences

- Projects get surface changes in normal code review at near-zero
  reviewer cost; abicheck's role grows from "gate" to "source of truth for
  the surface".
- The renderer becomes a public format with a stability promise; its
  changes need a format version line at the top of the file and a
  changelog entry.
- New exit status for the freshness check must be added to
  `docs/reference/exit-codes.md`.

## Implementation slices

1. **S1** renderer + determinism tests (same snapshot dumped twice, on
   two hosts' fixtures → identical bytes); `dump --format api-listing`.
2. **S2** freshness check mode, exit status, docs.
3. **S3** Action inputs and a documented workflow example.
4. **S4** D4 agreement test, after ADR-096 S1.

## Alternatives considered

- **Commit the JSON snapshot.** Unreadable in review and churns on
  provenance fields.
- **Rely on PR comments.** Not in the code-review diff, not owned by
  CODEOWNERS, and absent when the Action is not configured.
