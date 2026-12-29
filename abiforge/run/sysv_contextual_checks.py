# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from elftools.common.exceptions import ELFError

from abiforge.checkers.sysv_contextual import compare_builds


def _pairs(args: list[list[str]]) -> dict[str, tuple[Path, Path]]:
    pairs: dict[str, tuple[Path, Path]] = {}
    for role, left, right in args:
        if role in pairs:
            raise ValueError(f"duplicate component role {role!r}")
        pairs[role] = Path(left), Path(right)
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--component",
        action="append",
        nargs=3,
        required=True,
        metavar=("ROLE", "OLD_ELF", "NEW_ELF"),
        help="Matched provider component, repeated for a build with several DSOs",
    )
    parser.add_argument(
        "--compile-db",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_DB", "NEW_DB"),
        help="Clang replay from the two compile databases for the named provider",
    )
    parser.add_argument(
        "--clang", default="clang", help="Clang executable for source replay"
    )
    args = parser.parse_args()
    try:
        findings = compare_builds(
            _pairs(args.component),
            source_pairs=_pairs(args.compile_db),
            clang=args.clang,
        )
    except (ELFError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {
                "scope": "linux-x86-64-sysv-lp64",
                "findings": [asdict(row) for row in findings],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
