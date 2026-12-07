# SPDX-License-Identifier: Apache-2.0
"""Generate and compare header-only layouts with Clang or a DPC++ frontend."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import NamedTuple

from abicheck.serialization import load_snapshot
from abiforge.checkers import abicheck_cli
from abiforge.checkers.tools import run_tool

_LAYOUT_KINDS = {"type_size_changed", "type_alignment_changed"}


class Profile(NamedTuple):
    compiler: str
    context: str | None = None


def _header(alignment: int, *, sycl: bool) -> str:
    declaration = f"struct alignas({alignment}) Record {{ int value; }};"
    if sycl:
        declaration = (
            "#if defined(__SYCL_DEVICE_ONLY__)\n"
            f"{declaration}\n"
            "#else\n"
            "struct alignas(8) Record { int value; };\n"
            "struct alignas(8) HostOnly { int value; };\n"
            "#endif"
        )
    return f"{declaration}\nconst Record& inspect(const Record& value);\n"


def _dump(profile: Profile, out: Path, version: str, alignment: int) -> Path:
    header = out / version / "api.hpp"
    header.parent.mkdir(parents=True, exist_ok=True)
    header.write_text(_header(alignment, sycl=profile.context is not None))
    path = out / f"{version}.json"
    settings = [
        "compile.frontend=clang",
        f"compile.compiler={profile.compiler}",
        "compile.lang=c++",
        "compile.std=c++17",
    ]
    if profile.context is not None:
        settings += [
            f"compile.frontend_context={profile.context}",
            'compile.options=["-fsycl"]',
        ]
    argv = [*abicheck_cli.ABICHECK, "dump", "-H", str(header)]
    argv.extend(arg for setting in settings for arg in ("--set", setting))
    argv.extend(("-o", str(path)))
    step = run_tool(argv, out / f"dump-{version}.log")
    if step.exit != 0:
        raise RuntimeError(step.stderr_tail)
    return path


def check_profile(profile: Profile, out: Path) -> dict[str, object]:
    """Run the CLI and compare its serialized layout against known alignments."""
    old = _dump(profile, out, "old", 8)
    new = _dump(profile, out, "new", 16)
    layouts = []
    for path in (old, new):
        snap = load_snapshot(path)
        record = snap.type_by_name("Record")
        if record is None or snap.frontend_context_kind != profile.context:
            raise RuntimeError(f"Record absent or frontend context changed in {path}")
        if profile.context == "host":
            host_record = snap.type_by_name("HostOnly")
            if host_record is None or host_record.size_bits != 64:
                raise RuntimeError(f"host-only record layout missing in {path}")
        layouts.append((record.size_bits, record.alignment_bits))
    expected_new = 64 if profile.context == "host" else 128
    expected = sorted(_LAYOUT_KINDS) if expected_new != 64 else []
    runs = {}
    for stem, candidate, expected_kinds in (
        ("changed", new, expected),
        ("unchanged", old, []),
    ):
        result = abicheck_cli.run(old, candidate, out, headers=None, stem=stem)
        if result.steps[-1].exit not in abicheck_cli.ANSWER_EXITS:
            raise RuntimeError(result.steps[-1].stderr_tail)
        report = abicheck_cli.parse((out / f"{stem}.json").read_text())
        actual = sorted(
            change["kind"]
            for change in report["changes"]
            if change["symbol"] == "Record" and change["kind"] in _LAYOUT_KINDS
        )
        expected_verdict = "BREAKING" if expected_kinds else "NO_CHANGE"
        runs[stem] = {
            "expected": expected_kinds,
            "actual": actual,
            "verdict": report["verdict"],
            "matches": actual == expected_kinds
            and report["verdict"] == expected_verdict,
        }
    return {
        "context": profile.context,
        "layout_bits": layouts,
        "comparisons": runs,
        "matches": layouts == [(64, 64), (expected_new, expected_new)]
        and all(run["matches"] for run in runs.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--clang", default="clang++")
    parser.add_argument(
        "--dpcpp", help="DPC++ compiler for the host and device profiles"
    )
    args = parser.parse_args()
    out = args.out.resolve()
    rows = {"clang": check_profile(Profile(args.clang), out / "clang")}
    if args.dpcpp:
        for kind in ("host", "device"):
            rows[kind] = check_profile(Profile(args.dpcpp, kind), out / kind)
    (out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
