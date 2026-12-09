# SPDX-License-Identifier: Apache-2.0
"""Compile partial-specialization clients and compare their paired headers."""

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model.partial_specializations import PATTERNS
from abiforge.run.single_factors import header_campaign


def replay(out: Path, cc: str) -> list[dict[str, Any]]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = header_campaign(
        out, cc, "c++20", "clang", edits=tuple(pattern.edit() for pattern in PATTERNS)
    )
    for row in rows:
        checker = row["checker"]
        row["matches"] = (
            not row["old_client_compiles"]
            and checker["verdict"] == "BREAKING"
            and [kind for kind, _ in checker["findings"]] == ["TYPE_FIELD_REMOVED"]
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for generated releases")
    parser.add_argument("--cc", default="c++")
    args = parser.parse_args()
    rows = replay(args.out, args.cc)
    (args.out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
