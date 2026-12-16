# SPDX-License-Identifier: Apache-2.0
"""Replay an ELF or archive release pair against GNU readelf's link names."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck_cli import ABICHECK, ANSWER_EXITS, parse
from abiforge.checkers.tools import run_tool

EXPORT_FINDINGS = frozenset(
    {
        "func_removed",
        "func_removed_elf_only",
        "func_likely_renamed",
        "func_params_changed",
        "var_removed",
        "var_removed_elf_only",
        "symbol_leaked_from_dependency_changed",
    }
)


def _is_archive(path: Path) -> bool:
    with path.open("rb") as stream:
        return stream.read(8) == b"!<arch>\n"


def readelf_names(path: Path) -> set[str]:
    if _is_archive(path):
        result = subprocess.check_output(
            ["readelf", "--archive-index", path], text=True
        )
        return {line.strip() for line in result.splitlines() if line.startswith("\t")}
    with path.open("rb") as stream:
        header = stream.read(18)
    # ET_REL link names live in .symtab. Applying --dyn-syms to an
    # object succeeds with empty output even when global definitions exist.
    relocatable = header.startswith(b"\x7fELF") and header[16:18] in (
        b"\x01\x00",
        b"\x00\x01",
    )
    symbols = "--syms" if relocatable else "--dyn-syms"
    result = subprocess.check_output(["readelf", "--wide", symbols, path], text=True)
    names = set()
    for line in result.splitlines():
        columns = line.split()
        if len(columns) < 8 or not columns[0].endswith(":"):
            continue
        _, value, size, kind, binding, visibility, index, name, *_ = columns
        if (
            binding not in {"GLOBAL", "WEAK", "UNIQUE"}
            or visibility not in {"DEFAULT", "PROTECTED"}
            or index == "UND"
            or kind in {"FILE", "SECTION"}
        ):
            continue
        if (
            index == "ABS"
            and kind == "OBJECT"
            and "@" not in name
            and int(value, 16) == int(size, 0) == 0
        ):
            continue
        names.add(name.partition("@")[0])
    return names


def account(old: Path, new: Path, out: Path, timeout: float) -> dict[str, object]:
    removed = readelf_names(old) - readelf_names(new)
    report_path = out / "compare.json"
    report_path.unlink(missing_ok=True)
    run = run_tool(
        [
            *ABICHECK,
            "compare",
            str(old),
            str(new),
            "--depth",
            "binary",
            "--contract",
            "exports",
            "-o",
            f"json={report_path}",
        ],
        out / "compare.log",
        timeout=timeout,
    )
    result: dict[str, object] = {"exit": run.exit, "expected": len(removed)}
    if run.exit not in ANSWER_EXITS or not report_path.is_file():
        result["status"] = "timeout" if run.timed_out else "no_answer"
        return result
    doc = parse(report_path.read_text(encoding="utf-8"))
    archive_pair = _is_archive(old) and _is_archive(new)
    accounted: dict[str, set[str]] = {}
    for change in doc["changes"]:
        kind = change["kind"]
        name = change["symbol"]
        if not archive_pair and name not in removed:
            name = name.partition("@")[0]
        if name not in removed or kind not in EXPORT_FINDINGS:
            continue
        if (
            kind == "symbol_leaked_from_dependency_changed"
            and change.get("new_value") is not None
        ):
            continue
        accounted.setdefault(name, set()).add(kind)
    return dict(
        result,
        status="measured",
        verdict=doc["verdict"],
        attributed={name: sorted(kinds) for name, kinds in sorted(accounted.items())},
        missing=sorted(removed - accounted.keys()),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = account(args.old, args.new, args.out, args.timeout)
    (args.out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
    return int(result.get("status") != "measured" or bool(result.get("missing")))


if __name__ == "__main__":
    raise SystemExit(main())
