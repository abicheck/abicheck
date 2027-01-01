# SPDX-License-Identifier: Apache-2.0
"""Rebuild fixed C17 and C++17 clients against literal header pairs.

python -B -m formal.experiments.header_native --out /tmp/header-run
python -B -m formal.experiments.header_native --replay /tmp/header-run

Only source generated here is compiled. Replay checks the archive against
the fixed inputs and expectations without running any compiler or program.
The preprocessor check is restricted to one include and one LOCAL macro.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import coverage_cfg as cfg
from .coverage_cfg import sha

Sample = tuple[str, bytes, bytes, bytes, int, int | None]
BUILDS = {
    f"{family}/{std}": (cc, std)
    for family, drivers in cfg.BUILDS.items()
    for std, cc in zip(("c17", "c++17"), drivers, strict=True)
}


def check(ok: bool, where: object) -> None:
    if not ok:
        raise ValueError(where)


def header(body: str, local: str = "") -> str:
    return body + "#define LOCAL " + local + "\n"


def samples() -> list[Sample]:
    """Baseline results and replacement outcomes specified before compilation."""
    rows = []

    def group(
        expression: str,
        base: str,
        result: int,
        changes: dict[str, tuple[str, int | None]],
    ) -> None:
        client = cfg.CLIENT.replace("cfg.inner.n", expression).encode("ascii")
        for name, (replacement, value) in changes.items():
            rows.append(
                (
                    name,
                    client,
                    header(base).encode("ascii"),
                    replacement.encode("ascii"),
                    result,
                    value,
                )
            )

    outcomes = (7, None, None, None, None, 8, 7, 8)
    group(
        "cfg.inner.n",
        cfg.BASE,
        7,
        {
            name: (header(*case), value)
            for (name, case), value in zip(cfg.CASES.items(), outcomes, strict=True)
        },
    )

    count = "static const int count = 25;\n"
    wrapped = "struct Quantity { int value; };\nstatic const struct Quantity count = { 25 };\n"
    group(
        "count",
        count,
        25,
        {
            "countChanged": (header(count.replace("25", "26")), 26),
            "countRecord": (header(wrapped), None),
        },
    )

    box = """struct Box { int value; int mark; };
static const struct Box box = { 0, 255 };
"""
    swapped = box.replace("int value; int mark;", "int mark; int value;")
    group(
        "box.value",
        box,
        0,
        {
            "boxReorder": (header(swapped.replace("0, 255", "255, 0")), 0),
            "boxMoved": (header(swapped), 255),
            "boxRenamed": (header(box.replace("int value;", "int amount;")), None),
        },
    )

    points = """struct Point { int x; int y; };
struct Pair { struct Point left; struct Point right; };
"""
    pair = points + "static const struct Pair pair = { { 1, 2 }, { 3, 37 } };\n"
    local = "const struct Pair pair = { { 1, 2 }, { 3, 239 } };"
    group(
        "pair.right.y",
        pair,
        37,
        {
            "pairSibling": (header(pair.replace("1, 2", "1, 222")), 37),
            "pairShadow": (header(pair, local), 239),
            "pairAbsent": (header(points), None),
            "pairScalar": (header("static const int pair = 37;\n"), None),
        },
    )

    packet = """struct Section { int code; };
struct Frame { struct Section data; };
struct Packet { struct Frame body; int flag; };
static const struct Packet packet = { { { 19 } }, 3 };
"""
    flat = packet.replace("struct Frame body;", "int body;").replace("{ { 19 } }", "19")
    group(
        "packet.body.data.code",
        packet,
        19,
        {
            "packetScalar": (header(flat), None),
            "packetMissing": (header(packet.replace("data;", "part;")), None),
            "packetWhitespace": (header(packet).replace("#define", "  \t #define"), 19),
        },
    )

    grid_types = """struct Part { int level; };
struct Tile { struct Part part; };
struct Block { struct Tile tile; };
struct Grid { struct Block block; };
"""
    grid = grid_types + "static const struct Grid grid = { { { { 143 } } } };\n"
    group(
        "grid.block.tile.part.level",
        grid,
        143,
        {
            "gridLocal": (
                header(grid_types, "const struct Grid grid = { { { { 0 } } } };"),
                0,
            ),
            "gridHidden": (header(grid, "const int grid = 143;"), None),
            "gridChanged": (header(grid.replace("143", "248")), 248),
        },
    )

    tree = """struct Node1 { int key; };
struct Node2 { struct Node1 page; };
struct Node3 { struct Node2 unit; };
struct Node4 { struct Node3 link; };
struct Node5 { struct Node4 branch; };
static const struct Node5 tree2 = { { { { { 255 } } } } };
"""
    group(
        "tree2.branch.link.unit.page.key",
        tree,
        255,
        {
            "treeExtra": (header("struct Spare { int mark; };\n" + tree), 255),
            "treeRenamed": (header(tree.replace("page;", "page2;")), None),
            "treeChanged": (header(tree.replace("255", "1")), 1),
        },
    )
    check(len(set(row[0] for row in rows)) == len(rows), "duplicate label")
    return rows


def tokens(text: bytes) -> list[bytes]:
    # Every punctuation token in this tiny language is a single byte.
    return re.findall(rb"[a-zA-Z][a-zA-Z0-9]*|[0-9]+|[^ \t\n]", text)


def expanded(client: bytes, source: bytes) -> list[bytes]:
    include, body = client.split(b"\n", 1)
    check(include == b'#include "config.h"', include)
    *decls, directive = source.splitlines(keepends=True)
    directive = directive.lstrip(b" \t")
    check(directive.startswith(b"#define LOCAL "), directive)
    replacement = tokens(directive.removeprefix(b"#define LOCAL "))
    code = tokens(body)
    check(code.count(b"LOCAL") == 1, body)
    i = code.index(b"LOCAL")
    return tokens(b"".join(decls)) + code[:i] + replacement + code[i + 1 :]


def flags(std: str) -> list[str]:
    return [f"-std={std}", "-pedantic-errors", "-O0"]


def run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[bytes]:
    env = {"LC_ALL": "C"}
    if command[0] != "./client":
        env.update(
            {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH") if k in os.environ}
        )
    return subprocess.run(command, cwd=cwd, capture_output=True, timeout=30, env=env)


def measure(
    cc: str, std: str, client: bytes, source: bytes, target: Path
) -> dict[str, Any]:
    src = "client.c" if std == "c17" else "client.cpp"
    with TemporaryDirectory() as temp:
        cwd = Path(temp)
        (cwd / src).write_bytes(client)
        (cwd / "config.h").write_bytes(source)
        pp = run([cc, *flags(std), "-E", "-P", src], cwd)
        check(pp.returncode == 0 and not pp.stderr, (target, pp.stderr))
        check(tokens(pp.stdout) == expanded(client, source), target)
        build = run([cc, *flags(std), src, "-o", "client"], cwd)
        check(build.returncode in (0, 1) and not build.stdout, (target, build.stderr))
        value = None
        if build.returncode == 0:
            observed = run(["./client"], cwd)
            check(
                not observed.stdout
                and not observed.stderr
                and 0 <= observed.returncode <= 255,
                target,
            )
            value = observed.returncode
    target.with_suffix(".i").write_bytes(pp.stdout)
    target.with_suffix(".log").write_bytes(build.stderr)
    return dict(
        status=build.returncode,
        returned=value,
        pp_sha256=sha(pp.stdout),
        log_sha256=sha(build.stderr),
    )


def capture(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=False)
    inputs = {}
    rows = samples()
    for name, client, old, new, _, _ in rows:
        folder = root / "inputs" / name
        folder.mkdir(parents=True)
        files = {"client.txt": client, "old.h": old, "new.h": new}
        for key, data in files.items():
            (folder / key).write_bytes(data)
        inputs[name] = {key: sha(data) for key, data in files.items()}
    builds = {}
    for label, (cc, std) in BUILDS.items():
        version = run([cc, "--version"], root)
        check(version.returncode == 0 and not version.stderr, cc)
        cases = {}
        for name, client, old, new, before, after in rows:
            folder = root / label / name
            folder.mkdir(parents=True)
            cases[name] = {}
            for side, data, expected in (("old", old, before), ("new", new, after)):
                record = measure(cc, std, client, data, folder / side)
                check(record["returned"] == expected, (folder, side, record))
                cases[name][side] = record
        builds[label] = dict(
            driver=cc,
            compiler=version.stdout.decode().splitlines()[0],
            flags=flags(std),
            cases=cases,
        )
        print(label, len(rows), "pairs compiled and preprocessed", flush=True)
    (root / "receipt.json").write_text(
        json.dumps(dict(inputs=inputs, builds=builds), indent=2) + "\n",
        encoding="utf-8",
    )


def load(root: Path) -> list[Sample]:
    """Check fixed input bytes, all four measurements and preprocessed tokens."""
    root = root.resolve()
    paths = set()

    def read(file: Path) -> bytes:
        check(file.is_file() and file.resolve() == file, file)
        paths.add(file)
        return file.read_bytes()

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj = dict(pairs)
        check(len(obj) == len(pairs), "duplicate JSON field")
        return obj

    doc = json.loads(read(root / "receipt.json"), object_pairs_hook=unique)
    matrix = samples()
    names = {s[0] for s in matrix}
    check(
        doc.keys() == {"inputs", "builds"} and doc["inputs"].keys() == names, "inputs"
    )
    check(doc["builds"].keys() == BUILDS.keys(), "compiler set")
    verified = []
    for name, client, old, new, before, after in matrix:
        folder = root / "inputs" / name
        raw = {k: read(folder / k) for k in ("client.txt", "old.h", "new.h")}
        check(tuple(raw.values()) == (client, old, new), folder)
        check(doc["inputs"][name] == {k: sha(v) for k, v in raw.items()}, name)
        observed = set()
        for label, (cc, std) in BUILDS.items():
            build = doc["builds"][label]
            check(build.keys() == {"driver", "compiler", "flags", "cases"}, label)
            check(build["driver"] == cc and build["flags"] == flags(std), label)
            check(
                ("clang" if cc.startswith("clang") else cc) in build["compiler"], label
            )
            check(
                build["cases"].keys() == names
                and build["cases"][name].keys() == {"old", "new"},
                label,
            )
            for side, source, value in (("old", old, before), ("new", new, after)):
                base = root / label / name / side
                pp = read(base.with_suffix(".i"))
                log = read(base.with_suffix(".log"))
                check(tokens(pp) == expanded(client, source), base)
                if value is None:
                    # Reject malformed test fixtures: the diagnostic must point
                    # at this client's return expression, never the header.
                    src = b"client.c" if std == "c17" else b"client.cpp"
                    errors = [line for line in log.splitlines() if b"error:" in line]
                    check(
                        bool(errors)
                        and all(e.startswith(src + b":4:") for e in errors),
                        base,
                    )
                else:
                    check(not log, base)
                expected = dict(
                    status=int(value is None),
                    returned=value,
                    pp_sha256=sha(pp),
                    log_sha256=sha(log),
                )
                record = build["cases"][name][side]
                check(
                    record == expected
                    and type(record["status"]) is int
                    and type(record["returned"]) is type(value),
                    base,
                )
            pair = build["cases"][name]
            observed.add((pair["old"]["returned"], pair["new"]["returned"]))
        check(len(observed) == 1, name)
        (measured,) = observed
        verified.append(
            (name, raw["client.txt"], raw["old.h"], raw["new.h"], *measured)
        )
    check(
        {p for p in root.rglob("*") if p.is_file() or p.is_symlink()} == paths,
        "unexpected files",
    )
    return verified


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    checked = load(args.out or args.replay)
    print(
        len(checked),
        "verified pairs;",
        sum(s[-1] is None for s in checked),
        "replacements rejected per build",
    )


if __name__ == "__main__":
    main()
