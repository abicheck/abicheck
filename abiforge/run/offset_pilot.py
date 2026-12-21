# SPDX-License-Identifier: Apache-2.0
"""Generate all three insertions into rec(a,b) and recheck the evidence offline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from abiforge.checkers.offset_certificate import certify

FORMAL = Path(__file__).resolve().parents[2] / "formal"
BASE = ("a", "b")
VALUES = {"a": 1, "b": 42, "x": 7}
CASES = ("prepend", "middle", "append")


def fields(case: str) -> tuple[str, ...]:
    index = CASES.index(case)
    return (*BASE[:index], "x", *BASE[index:])


def model(names: tuple[str, ...]) -> dict[str, int]:
    return {name: i * 32 for i, name in enumerate(names)}


def _run(
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input: str | None = None,
) -> str:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        cwd=cwd,
        env=env,
        input=input,
    ).stdout


def _probe(cc: str, source: Path, names: tuple[str, ...], v2: bool) -> dict[str, int]:
    # Compile the same translation unit and measure field starts independently.
    offsets = ", ".join(f"offsetof(struct rec, {name}) * CHAR_BIT" for name in names)
    fmt = " ".join(["%zu"] * len(names))
    code = f'''#include <stddef.h>
#include <stdio.h>
#include <limits.h>
#include "rec.c"
_Static_assert(CHAR_BIT == 8 && sizeof(int) == 4, "requires 32-bit int");
_Static_assert(sizeof(struct rec) == {len(names) * 4}, "unexpected padding");
int main(void) {{ printf("{fmt}", {offsets}); }}
'''
    exe = source / ("probe2" if v2 else "probe1")
    _run(
        [
            cc,
            "-g",
            "-O0",
            "-fno-strict-aliasing",
            "-fPIC",
            "-I",
            "v2" if v2 else "v1",
            *(["-DREC_V2"] if v2 else []),
            "-x",
            "c",
            "-",
            "-o",
            str(exe),
        ],
        cwd=source,
        input=code,
    )
    return dict(zip(names, map(int, _run([str(exe)]).split()), strict=True))


def _header(names: tuple[str, ...]) -> str:
    members = " ".join(f"int {name};" for name in names)
    return f"""struct rec {{ {members} }};
struct rec *rec_new(void);
int rec_get_b(const struct rec *r);
"""


def generate(out: Path, case: str, cc: str) -> None:
    src = out / "src"
    shutil.copytree(FORMAL / "fixtures", src, ignore=shutil.ignore_patterns("*.csv"))
    pair = (BASE, fields(case))
    layouts = []
    for version, names in enumerate(pair, 1):
        (src / "exposed" / f"v{version}" / "rec.h").write_text(
            _header(names), encoding="utf-8"
        )
        layouts.append(_probe(cc, src / "exposed", names, version == 2))
    stdout = _run(
        ["bash", str(src / "run_experiment.sh"), str(out)], env={**os.environ, "CC": cc}
    )
    (out / "observations.json").write_text(
        json.dumps(
            {
                "compiler": _run([cc, "--version"]).splitlines()[0],
                "target": _run([cc, "-dumpmachine"]).strip(),
                "layouts": layouts,
                "stdout": stdout,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _require(condition: bool, stage: str) -> None:
    if not condition:
        raise ValueError(f"offset pilot failed: {stage}")


def _case(out: Path, case: str) -> dict[str, Any]:
    obs = json.loads((out / "observations.json").read_text(encoding="utf-8"))
    target = obs["target"]
    _require(
        isinstance(target, str) and target.startswith("x86_64-") and "linux" in target,
        "target",
    )
    new = fields(case)
    expected = [model(BASE), model(new)]
    for version, names in enumerate((BASE, new), 1):
        header = out / "src" / "exposed" / f"v{version}" / "rec.h"
        _require(
            header.read_text(encoding="utf-8") == _header(names), "generated interface"
        )
    _require(obs["layouts"] == expected, "offsetof")
    lines = obs["stdout"].splitlines()
    reads = {
        "reader_a": [1, VALUES[new[0]]],
        "reader_b": [42, VALUES[new[1]]],
        "accessor_user": [42, 42],
        "opaque_user": [42, 42],
    }
    for name, values in reads.items():
        rows = [line.split()[1:] for line in lines if line.startswith(name + " ")]
        _require(rows == [list(map(str, values))], name)
    _require(
        [line for line in lines if line.startswith("exit=")]
        == ["exit=0" if case == "append" else "exit=4", "exit=0"],
        "CLI exits",
    )
    report = json.loads((out / "exposed.json").read_text(encoding="utf-8"))
    opaque = json.loads((out / "opaque.json").read_text(encoding="utf-8"))
    public = certify(report, "rec", target, True, expected, obs["layouts"])
    # Public declarations of orec expose no fields. Its implementation is private.
    for side in ("v1", "v2"):
        relative = Path("opaque") / side / "orec.h"
        original = (FORMAL / "fixtures" / relative).read_bytes()
        _require(
            b"struct orec;" in original
            and (out / "src" / relative).read_bytes() == original,
            "opaque header",
        )
    hidden = certify(opaque, "orec", target, False, [{}, {}], [{}, {}])
    _require(
        hidden["status"] == "opaque"
        and opaque["verdict"] in ("COMPATIBLE", "NO_CHANGE"),
        "opaque",
    )
    table = json.loads(
        (FORMAL / "lean/fires_truth_table.json").read_text(encoding="utf-8")
    )
    fires = {(a, b): flag for a, b, flag in table["rows"]}
    moved = sorted(k for k in BASE if fires[expected[0][k], expected[1][k]])
    _require(
        public["status"] == ("verified" if moved else "no_offset_change"),
        public["reason"],
    )
    _require(sorted(c["field"] for c in public["claims"]) == moved, "Lean table")
    _require(
        report["verdict"] == ("COMPATIBLE" if case == "append" else "BREAKING"),
        "default release verdict",
    )
    return {
        "case": case,
        "target": target,
        "compiler": obs["compiler"],
        "expected_bits": expected,
        "measured_bits": obs["layouts"],
        "clients": reads,
        "public": public,
        "opaque": hidden,
        "overall_verdict": report["verdict"],
        "checks": [
            "header",
            "offsetof",
            "old clients",
            "Lean fires table",
            "exact offset claims",
            "default verdict and exits",
        ],
    }


def receipt(root: Path) -> dict[str, Any]:
    cases = [_case(root / case, case) for case in CASES]
    files = [p for p in root.rglob("*") if p.is_file() and p != root / "receipt.json"]
    return {
        "schema": 1,
        "lean_table_sha256": hashlib.sha256(
            (FORMAL / "lean/fires_truth_table.json").read_bytes()
        ).hexdigest(),
        "model": "AbiLean.emitsBreaking_sound",
        "cases": cases,
        "assumptions": [
            "same target and build flags",
            "ordinary int fields matched by name",
            "fixture headers govern the linked libraries",
            "library owns the allocation",
            "trusted compiler, loader, fixture and Lean table",
        ],
        "sha256": {
            str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(files)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    root = args.out.resolve()
    path = root / "receipt.json"
    if not args.replay:
        root.mkdir(parents=True, exist_ok=False)
        for case in CASES:
            generate(root / case, case, os.environ.get("CC", "gcc"))
    data = json.dumps(receipt(root), indent=2, sort_keys=True) + "\n"
    if args.replay:
        _require(
            data == path.read_text(encoding="utf-8"), "receipt or evidence changed"
        )
    else:
        path.write_text(data, encoding="utf-8")
    print(f"Checked {len(CASES)} insertions and opaque controls: {path}")


if __name__ == "__main__":
    main()
