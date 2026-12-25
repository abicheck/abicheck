"""What two builds' debug info and symbols say differently, read with binutils.

``model/common_debug_info.py`` names the common edits debug info does not show.
That claim is checked here and never taken from a checker's silence: the readelf
records of both libraries, without positions and offsets, must be equal.
"""

from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path

from abiforge.model.common_edits import Seed, Step
from abiforge.run.common_oracle import build_library

__all__ = ["recorded_difference"]

_POSITION = re.compile(
    r"DW_AT_(?:decl_\w+|sibling|stmt_list|low_pc|high_pc|producer|comp_dir)"
    r"|DW_AT_name\s*:.*lib\.c(?:pp)?$"
)
_REWRITES = (
    (
        re.compile(
            r"\((?:line_)?strp\) \(offset: 0x\w+\): |\((?:line_)?strp\) .*?\): "
        ),
        "",
    ),
    (re.compile(r"^\s*(<\w+>)?<\w+>:?"), r"\1"),
    (re.compile(r"Abbrev Number: \d+"), ""),
    (re.compile(r"<0x\w+>"), "<ref>"),
    (re.compile(r"(DW_AT_(?:location|frame_base)).*"), r"\1"),
    (re.compile(r"\s+"), " "),
)


def _records(library: Path) -> list[str]:
    dump = subprocess.run(
        ["readelf", "--debug-dump=info", "-W", str(library)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    lines = []
    for line in dump.splitlines():
        if "DW_" not in line or _POSITION.search(line):
            continue
        for pattern, text in _REWRITES:
            line = pattern.sub(text, line)
        lines.append(line.strip())
    return lines


def _symbols(library: Path) -> list[str]:
    """Name and type of each export, and an object's size; a function's size is code."""
    table = subprocess.run(
        ["nm", "-D", "-S", "--defined-only", str(library)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    rows = (row.split() for row in table.splitlines())
    return sorted(
        " ".join(row[1:] if row[-2] not in "TWi" else row[-2:]) for row in rows
    )


def recorded_difference(
    seed: Seed, step: Step, compiler: str, work: Path, *, symbols_only: bool = False
) -> tuple[str, ...]:
    """The records only one side has; empty when the edit leaves no trace."""
    built = [
        build_library(seed, step, compiler, work, side, debug=True)
        for side in ("old", "new")
    ]
    sides = [
        ([] if symbols_only else _records(library)) + _symbols(library)
        for library in built
    ]
    return tuple(
        line
        for line in difflib.unified_diff(*sides, lineterm="", n=0)
        if not line.startswith(("---", "+++", "@@"))
    )
