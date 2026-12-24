# SPDX-License-Identifier: Apache-2.0
"""Turn a confirmed generated failure into a committed regression case.

``python -m abiforge.run.promote_failure ARTIFACT --bug-class ID --name NAME``
replays the artifact with the installed tools first. It must still fail by the
same rule on the same entity: a failure that no longer happens proves nothing.
The case then records what was *measured* about the two libraries, never what
abicheck said, so nothing here can make a wrong report the expected one. The
committed case fails until the defect is fixed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

from abiforge.run.generated_edits import CAMPAIGN, SCHEMA, Judged, judge_case

#: Where ``tests/test_generated_regressions.py`` reads the cases.
CASES = Path(__file__).resolve().parents[2] / "tests/regressions/generated"


class NotConfirmed(ValueError):
    """The artifact does not show the failure it names."""


def confirm(data: dict[str, Any], work: Path) -> Judged:
    """Replay an artifact; its failure must recur, by the same rule and owner."""
    if data.get("schema") != SCHEMA or data.get("campaign") != CAMPAIGN:
        raise NotConfirmed("not an artifact of this campaign")
    judged = judge_case(data["minimal"], work, data["compiler"]["toolchain"])
    want = data["failure"]
    if judged.failure is None:
        raise NotConfirmed(f"the replay ended as {judged.status}: {judged.detail}")
    got = judged.failure
    if (got.rule, got.owner) != (want["rule"], want["owner"]):
        raise NotConfirmed(f"another failure: {got.rule} on {got.owner}")
    return judged


def promoted(data: dict[str, Any], judged: Judged, bug_class: str) -> dict[str, Any]:
    """The committed form: the case, its cause and the independent facts."""
    return {
        "schema": SCHEMA,
        "bug_class": bug_class,
        "case": data["minimal"],
        "toolchain": data["compiler"]["toolchain"],
        "origin": {
            "seed": data["seed"],
            "index": data["index"],
            "compiler": data["compiler"]["version"],
            "failure": data["failure"],
            "detail": data["detail"],
        },
        "measured": sorted(judged.measured),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--bug-class", required=True, help="id in tests/regressions")
    parser.add_argument("--name", required=True)
    parser.add_argument("--cases", type=Path, default=CASES)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9_]+", args.name):
        parser.error("--name takes lower-case letters, digits and underscores")
    target = args.cases / f"{args.name}.json"
    if target.exists():
        parser.error(f"{target} exists")
    data = json.loads(args.artifact.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as scratch:
        try:
            judged = confirm(data, Path(scratch))
        except NotConfirmed as e:
            print(f"not promoted: {e}", file=sys.stderr)
            return 1
    args.cases.mkdir(parents=True, exist_ok=True)
    case = promoted(data, judged, args.bug_class)
    target.write_text(json.dumps(case, indent=1) + "\n", encoding="utf-8")
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
