# ADR-100: Nothing Is Cached Between Runs Unless the User Asks

**Date:** 2026-12-29
**Status:** Accepted — implemented.
**Decision maker:** Nikolay Petrov

---

## Context

abicheck kept four caches in the user's cache directory after every run: whole
snapshots, frontend ASTs, header include passes and header-graph projections.
They help only a later run that reads the same bytes with the same tools.

Measured on 100 conda-forge libraries with headers, two versions each:

| | |
|---|---|
| Disk used by one comparison | median 13 MB, 10% above 145 MB, at most 2.9 GB |
| Cost of writing it | about 4–14% of the wall time |
| Repeat of an unchanged comparison | median 4.4 s instead of 11.8 s |

The caches also have a correctness cost: a stale entry gives a wrong answer
that looks like a normal one, and one such case was found and fixed.

Most comparisons are not repeated. A pull request run has a new binary, and a
hosted CI runner starts with an empty disk. The GitHub Action never carried
these directories from one job to the next. abicheck has no telemetry, so how
often users repeat a run is an estimate, not a measurement.

## Decision

1. **Nothing outlives the run by default.** `ABICHECK_PERSISTENT_CACHE` is off
   when unset, empty or not recognized. `1`, `true`, `yes` or `on` restores the
   previous behavior.
2. **Work is still shared inside a run.** The two sides of a comparison and the
   libraries of a release share each frontend parse through a temporary directory,
   which is removed with the process. The processes that `compare-clients` and
   `project capture-baselines` start share the directory their parent made. If the run is killed, the next one
   removes it (POSIX).
3. **Directories the user names are kept.** `ABICHECK_L4_CACHE_DIR` and
   `ABICHECK_TEMPORARY_SNAPSHOT_DIR` work as before. So do debuginfod downloads
   and GCC plugin builds, which are not derived from the compared inputs.
4. **The switch changes cost, never findings.**

## Consequences

- A repeated local comparison takes as long as the first one. A user who
  repeats runs, or a self-hosted runner that sees the same baseline, sets
  `ABICHECK_PERSISTENT_CACHE=1`.
- The parse files go to the temporary directory (`TMPDIR`) instead of the cache
  directory. A small `tmpfs` there may need `TMPDIR` set to a larger disk.
- Files of earlier releases in `~/.cache/abi_check` are neither read nor
  removed. They can be deleted by hand.
- This repository's example validation restores the AST caches between jobs, so
  its `cache-ast-dumps` action turns the switch on.

## Alternatives considered

- **Remove the persistent caches.** Rejected for now: self-hosted runners and
  local reruns gain from them, and the parse files are also how the processes of one
  run share work.
- **Turn the cache off only on CI.** Rejected: the behavior would depend on a
  guess about the environment, and most local runs are not repeated either.
- **Leave the default on.** Rejected: every run pays for a gain that few see.
