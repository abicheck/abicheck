# SPDX-License-Identifier: Apache-2.0
"""Reconstruct the nested-array reduction from two independent Linux L2 runs.

Run with python -I -S. No ABIForge, Lean table or checker imports.
"""

import argparse
import json
import re
from itertools import permutations, product
from pathlib import Path
from typing import Any

Row = dict[str, Any]
Edge = tuple[str, str]

# Manual byte offsets read from the declarations. Columns are mode width,
# alignment, array stride, second mode offset, batch marker offset and size.
_NATURAL = [4, 4, 12, 20, 28, 32]
_PACK1 = [4, 1, 6, 8, 13, 14]
_PACK2 = [4, 2, 8, 12, 18, 20]
_SHORT = [1, 1, 3, 5, 7, 8]
_DRIVERS = {"gcc", "g++", "clang", "clang++"}


def grid() -> dict[str, tuple[list[int], list[str]]]:
    out = {}
    for opt, cap, short in product((2, 0), (0, 1, 2, 4), (0, 1)):
        name = f"O{opt}-p{cap}-e{short}"
        flags = [f"-O{opt}"]
        if cap:
            flags.append(f"-fpack-struct={cap}")
        if short:
            flags.append("-fshort-enums")
        layout = _SHORT if short else {1: _PACK1, 2: _PACK2}.get(cap, _NATURAL)
        out[name] = (layout, flags)
    return out


def plan() -> dict[Edge, Edge]:
    """Pick the first -O2 old and -O0 new provider of each measured size."""
    points = grid()
    selected = {}
    for p, (layout, _) in points.items():
        selected.setdefault((p[:2], layout[-1]), p)
    return {
        (a, b): (selected["O2", points[a][0][-1]], selected["O0", points[b][0][-1]])
        for a, b in permutations(points, 2)
    }


def _hash(value: str) -> None:
    if not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("invalid digest")


def _check_provider(driver: str, name: str, info: Row) -> None:
    layout, flags = grid()[name]
    std = "-std=c++17" if driver.endswith("++") else "-std=c17"
    if info["layout"] != layout or info["flags"] != [
        std,
        "-g0",
        *flags,
        "-fPIC",
        "-shared",
        "-s",
    ]:
        raise ValueError(f"wrong provider layout or flags for {driver}/{name}")
    _hash(info["elf_sha256"])
    sections = info["sections"]
    if (
        not isinstance(sections, list)
        or ".dynsym" not in sections
        or any(
            x.startswith((".debug", ".zdebug", ".gnu_debug", ".symtab"))
            for x in sections
        )
    ):
        raise ValueError(f"unstripped release for {driver}/{name}")


def _observe(row: Row, old: list[int], new: list[int]) -> tuple[int, Row]:
    checker = row["checker"]
    sample = row["client"]
    if (
        type(sample) is not int
        or not {
            "verdict",
            "kinds",
            "findings",
            "disclosed",
            "surface_residual",
            "unresolved_exports",
        }
        <= checker.keys()
    ):
        raise ValueError("incomplete client or checker evidence")
    if checker["unresolved_exports"] != 0 or checker["disclosed"]:
        raise ValueError("unresolved or downgraded public evidence")
    if old == new:
        if (
            sample != 119
            or checker["verdict"] != "NO_CHANGE"
            or checker["kinds"]
            or checker["findings"]
        ):
            raise ValueError("compatible rebuild failed")
    else:
        if sample != (255 if old[-2] >= new[-1] else 0):
            raise ValueError("bad client read")
        if (
            checker["verdict"] != "BREAKING"
            or "SYMBOL_SIZE_CHANGED" not in checker["kinds"]
            or not any(
                (f["kind"], f["symbol"], f["old_value"], f["new_value"], f["impact"])
                == (
                    "SYMBOL_SIZE_CHANGED",
                    "batch",
                    str(old[-1]),
                    str(new[-1]),
                    "BREAKING",
                )
                for f in checker["findings"]
            )
        ):
            raise ValueError("expected an attributed object size change")
    return sample, checker


def _index(driver: str, run: Row, expected: set[Edge]) -> dict[Edge, tuple[int, Row]]:
    profiles = {p for edge in expected for p in edge}
    if run["providers"].keys() != profiles:
        raise ValueError("incomplete or extra provider builds")
    if (
        not run["target"].startswith("x86_64-")
        or "linux" not in run["target"]
        or not run["driver_version"]
    ):
        raise ValueError("invalid toolchain")
    for name, provider in run["providers"].items():
        _check_provider(driver, name, provider)
    points = grid()
    index = {}
    for row in run["rows"]:
        edge = (row["old"], row["new"])
        if edge not in expected or edge in index:
            raise ValueError(f"unexpected or repeated transition {edge}")
        a, b = edge
        index[edge] = _observe(row, points[a][0], points[b][0])
    if index.keys() != expected:
        raise ValueError("incomplete ordered transition set")
    return index


def verify(full: Row, reduced: Row, backend: str) -> None:
    for report, mode in [(full, "full"), (reduced, "reduced")]:
        if (
            report["backend"] != backend
            or report["mode"] != mode
            or report["runs"].keys() != _DRIVERS
        ):
            raise ValueError(f"invalid {mode} profile")
        for digest in ["checker_sha256", "header_sha256"]:
            _hash(report[digest])
            if report[digest] != full[digest]:
                raise ValueError(f"{digest} drift")
    mapping = plan()
    selected = set(mapping.values())
    if (
        len(mapping) != 240
        or len(selected) != 16
        or len({p for edge in selected for p in edge}) != 8
    ):
        raise ValueError("invalid schedule cardinalities")
    for driver in sorted(_DRIVERS):
        a = full["runs"][driver]
        b = reduced["runs"][driver]
        if (a["target"], a["driver_version"]) != (b["target"], b["driver_version"]):
            raise ValueError("producer changed")
        observed = _index(driver, a, set(mapping))
        replayed = _index(driver, b, selected)
        for name, info in b["providers"].items():
            if info != a["providers"][name]:
                raise ValueError(f"rebuilt provider changed at {driver}/{name}")
        for edge, rep in mapping.items():
            if observed[edge] != replayed[rep]:
                raise ValueError(f"{driver}: unstable observation {edge} versus {rep}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["castxml", "clang"], required=True)
    parser.add_argument("full", type=Path)
    parser.add_argument("reduced", type=Path)
    args = parser.parse_args()
    verify(
        json.loads(args.full.read_text(encoding="utf-8")),
        json.loads(args.reduced.read_text(encoding="utf-8")),
        args.backend,
    )
    print(
        f"{args.backend}: 4 producers, each 16 -> 8 profiles and 240 -> 16 ordered replacements"
    )
