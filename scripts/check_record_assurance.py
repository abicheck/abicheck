#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck public field starts. Exit 2 on incomplete or contradictory evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from abicheck.workflows.record_assurance import Inputs, check_record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record")
    for side in ("old", "new"):
        parser.add_argument(side + "_library", type=Path)
        parser.add_argument(side + "_header", type=Path)
    args = parser.parse_args()
    report = check_record(
        Inputs(args.old_library, args.old_header),
        Inputs(args.new_library, args.new_header),
        args.record,
    )
    print(json.dumps(report, indent=2))
    return 2 if report["assurance"] in {"unknown", "conflict"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
