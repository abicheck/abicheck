# SPDX-License-Identifier: Apache-2.0
"""Observe different source values with identical Linux process status.

python -B -m formal.experiments.header_exit --out /tmp/header-exit
python -B -m formal.experiments.header_exit --replay /tmp/header-exit

Only the four fixed decimal literals below enter the compiler. The full-value
observation uses a different executable with printf, independent of the status.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .header_native import BUILDS, check, flags, run, sha

PAIRS = {"zero": (0, 256), "max": (255, 2147483647)}
CLIENT = b'#include "config.h"\nint main(void) { LOCAL return count; }\n'
HELPER = b"#include <stdio.h>\n" + CLIENT.replace(
    b"return count;", b'printf("%d\\n", count); return 0;'
)
HEADERS = {
    n: f"static const int count = {n};\n#define LOCAL\n".encode("ascii")
    for pair in PAIRS.values()
    for n in pair
}
FILES = {
    "client.txt": CLIENT,
    "helper.txt": HELPER,
    **{f"v{n}.h": h for n, h in HEADERS.items()},
}


def observe(cc: str, std: str, header: bytes, source: bytes) -> tuple[int, str]:
    src = "client.c" if std == "c17" else "client.cpp"
    with TemporaryDirectory() as temp:
        cwd = Path(temp)
        (cwd / "config.h").write_bytes(header)
        (cwd / src).write_bytes(source)
        build = run([cc, *flags(std), src, "-o", "client"], cwd)
        check(
            build.returncode == 0 and not build.stderr and not build.stdout,
            build.stderr,
        )
        result = run(["./client"], cwd)
        check(not result.stderr, result.stderr)
        return result.returncode, result.stdout.decode("ascii")


def capture(root: Path) -> None:
    root.mkdir(parents=True)
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    builds = {}
    for label, (cc, std) in BUILDS.items():
        observations = {}
        for n, header in HEADERS.items():
            observations[str(n)] = {
                "client": observe(cc, std, header, CLIENT),
                "helper": observe(cc, std, header, HELPER),
            }
        builds[label] = dict(
            compiler=run([cc, "--version"], root).stdout.decode().splitlines()[0],
            flags=flags(std),
            observations=observations,
        )
    doc = dict(pairs=PAIRS, sha256={k: sha(v) for k, v in FILES.items()}, builds=builds)
    (root / "receipt.json").write_text(
        json.dumps(doc, indent=2) + "\n", encoding="utf-8"
    )


def replay(root: Path) -> None:
    doc = json.loads((root / "receipt.json").read_bytes())
    for name, body in FILES.items():
        path = root / name
        check(not path.is_symlink() and path.read_bytes() == body, path)
    check(doc["sha256"] == {k: sha(v) for k, v in FILES.items()}, "inputs")
    check(doc["pairs"] == {k: list(v) for k, v in PAIRS.items()}, "pairs")
    check(doc["builds"].keys() == BUILDS.keys(), "matrix")
    for label, (_, std) in BUILDS.items():
        build = doc["builds"][label]
        check(build["flags"] == flags(std), label)
        observations = build["observations"]
        expected = {
            str(n): {"client": [n % 256, ""], "helper": [0, f"{n}\n"]} for n in HEADERS
        }
        check(observations == expected, label)
        for name, (a, b) in PAIRS.items():
            left, right = observations[str(a)], observations[str(b)]
            check(
                left["client"] == right["client"] and left["helper"] != right["helper"],
                name,
            )
            print(label, name, a, b, "both exit", left["client"][0])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    replay(args.out or args.replay)


if __name__ == "__main__":
    main()
