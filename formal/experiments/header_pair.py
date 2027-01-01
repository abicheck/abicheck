# SPDX-License-Identifier: Apache-2.0
"""Observe all four integer leaves of the fixed pairSibling replacement.

python -B -m formal.experiments.header_pair --out /tmp/read-pair
python -B -m formal.experiments.header_pair --replay /tmp/read-pair
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .header_native import BUILDS, check, expanded, flags, measure, samples, sha, tokens

_, _, OLD, NEW, _, _ = next(s for s in samples() if s[0] == "pairSibling")
HEADERS = {"old": OLD, "new": NEW}
STATUS = {"left.x": (1, 1), "left.y": (2, 222), "right.x": (3, 3), "right.y": (37, 37)}
# HeaderPrint.render leaves a space even after the function's closing brace.
CLIENTS = {
    key: (
        '#include "config.h"\nint main ( void ) { LOCAL return pair . '
        + key.replace(".", " . ")
        + " ; } \n"
    ).encode("ascii")
    for key in STATUS
}
FILES = {"old.h": OLD, "new.h": NEW, **{k + ".txt": v for k, v in CLIENTS.items()}}


def capture(root: Path) -> None:
    root.mkdir(parents=True)
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    builds = {}
    for label, (cc, std) in BUILDS.items():
        results = {}
        for key, client in CLIENTS.items():
            folder = root / label / key
            folder.mkdir(parents=True)
            results[key] = {
                side: measure(cc, std, client, source, folder / side)
                for side, source in HEADERS.items()
            }
        builds[label] = dict(driver=cc, flags=flags(std), results=results)
    doc = dict(sha256={k: sha(v) for k, v in FILES.items()}, builds=builds)
    (root / "receipt.json").write_text(
        json.dumps(doc, indent=2) + "\n", encoding="ascii"
    )


def load(root: Path) -> list[tuple[bytes, int, int]]:
    """Read only the archived bytes and observations, checking every build."""
    root = root.resolve()

    def read(path: Path) -> bytes:
        check(path.is_file() and path.resolve() == path, path)
        return path.read_bytes()

    doc = json.loads(read(root / "receipt.json"))
    files = {name: read(root / name) for name in FILES}
    check(
        files == FILES and doc["sha256"] == {k: sha(v) for k, v in files.items()},
        "inputs",
    )
    check(doc["builds"].keys() == BUILDS.keys(), "builds")
    rows = []
    for key, expected in STATUS.items():
        client = files[key + ".txt"]
        observed = set()
        for label, (cc, std) in BUILDS.items():
            build = doc["builds"][label]
            check(build["driver"] == cc and build["flags"] == flags(std), label)
            check(build["results"].keys() == STATUS.keys(), label)
            results = build["results"][key]
            check(results.keys() == HEADERS.keys(), key)
            for side, value in zip(HEADERS, expected, strict=True):
                path = root / label / key / side
                pp = read(path.with_suffix(".i"))
                log = read(path.with_suffix(".log"))
                check(
                    not log and tokens(pp) == expanded(client, files[side + ".h"]), path
                )
                row = dict(
                    status=0, returned=value, pp_sha256=sha(pp), log_sha256=sha(log)
                )
                check(
                    type(results[side]["returned"]) is int and results[side] == row,
                    path,
                )
            observed.add((results["old"]["returned"], results["new"]["returned"]))
        (pair,) = observed
        rows.append((client, *pair))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    for key, (_, old, new) in zip(STATUS, load(args.out or args.replay), strict=True):
        print(key, old, new)


if __name__ == "__main__":
    main()
