#!/usr/bin/env python3
"""Record or verify the scoped generation fingerprints (ADR-062 D2).

Use --defer-to-release --reason TEXT for semantic edits in ordinary PRs.
The fingerprint moves at the current generation. The axis stays pending
until release preparation bumps it once for all accumulated changes.

Use --no-semantic-change --reason TEXT for a refactor, rename or comment.
This also writes the initial record and preserves any pending release bump.

During release preparation, declare an affected axis's next generation in
generation_spelling_rows.py (extractor) or generation_ledger.py (resolver
and source), then record it with --bump. The declaration must advance by
exactly one. --check-release verifies all axes and refuses publication with
pending changes or stale fingerprints.
"""

from __future__ import annotations

import argparse
import sys

from abicheck.storage import generation_ledger, generation_scope as scope

AXES = ("extractor", "resolver", "source")


def _entry(axis: str, generation: int, reason: str) -> dict[str, object]:
    """The record entry for *axis* at *generation*."""
    files = scope.file_digests(scope.scope_files(axis))
    return {
        "generation": generation,
        "fingerprint": scope.fingerprint(files),
        "reason": reason,
        "files": files,
    }


def _check_release(record: dict[str, object]) -> int:
    problems: list[str] = []
    for axis in AXES:
        generation = getattr(generation_ledger, f"{axis.upper()}_GENERATION")
        entry = record.get(axis)
        if not isinstance(entry, dict) or entry.get("generation") != generation:
            problems.append(f"{axis}: missing record for generation {generation}")
            continue
        live = _entry(axis, generation, "")
        if any(entry.get(key) != live[key] for key in ("files", "fingerprint")):
            problems.append(f"{axis}: fingerprint does not match the source")
        if entry.get("pending_release", False) is not False:
            problems.append(
                f"{axis}: semantic changes pending at generation {generation}; "
                f"declare the release generation and run --axis {axis} --bump"
            )
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    print("Generation fingerprints are ready for release.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Record a change on one axis, or check all axes before publication."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--axis", choices=AXES)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--bump", action="store_true")
    mode.add_argument("--no-semantic-change", action="store_true")
    mode.add_argument("--defer-to-release", action="store_true")
    mode.add_argument("--check-release", action="store_true")
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)

    if args.check_release:
        if args.axis or args.reason:
            parser.error("--check-release checks all axes without a reason")
        return _check_release(scope.load_record())
    if args.axis is None:
        parser.error("--axis is required when recording a fingerprint")

    constant_name = f"{args.axis.upper()}_GENERATION"
    constant = int(getattr(generation_ledger, constant_name))
    record = scope.load_record()
    previous = record.get(args.axis)
    recorded = int(previous["generation"]) if isinstance(previous, dict) else None
    reason = args.reason.strip()

    if args.bump:
        if recorded is None or constant != recorded + 1:
            print(
                f"refusing: generation_ledger.{constant_name} is {constant} but the record is "
                f"at {recorded}; raise the constant by exactly one first",
                file=sys.stderr,
            )
            return 2
        if (
            not isinstance(previous, dict)
            or previous.get("pending_release") is not True
        ):
            print(
                f"refusing: {args.axis} has no semantic changes pending for release",
                file=sys.stderr,
            )
            return 2
        entry = _entry(
            args.axis, constant, reason or f"bumped to {constant} for a semantic change"
        )
    else:
        if not reason:
            mode_name = (
                "--defer-to-release"
                if args.defer_to_release
                else "--no-semantic-change"
            )
            print(
                f"refusing: {mode_name} requires a non-empty --reason",
                file=sys.stderr,
            )
            return 2
        if (recorded is not None and constant != recorded) or (
            args.defer_to_release and recorded is None
        ):
            print(
                f"refusing: generation_ledger.{constant_name} is {constant} but the record is "
                f"at {recorded}; a release generation change uses --bump",
                file=sys.stderr,
            )
            return 2
        entry = _entry(args.axis, constant, reason)
        if args.defer_to_release or (
            isinstance(previous, dict) and previous.get("pending_release")
        ):
            entry["pending_release"] = True

    record[args.axis] = entry
    scope.write_record(record)
    print(f"recorded {args.axis} at generation {constant}: {entry['fingerprint']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
