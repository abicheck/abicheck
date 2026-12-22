# SPDX-License-Identifier: Apache-2.0
"""Replay Linux caller/callee observations, symbol findings and schedule minima."""

from __future__ import annotations

import argparse
import json
import re
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.clang_call_matrix import AMD64, ARM, FAMILIES, I386, Family
from abiforge.run.clang_abi_verify import check_target

_CC = "CALLING_CONVENTION_CHANGED"
_CLEAN = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}


def expected(f: Family, index: int) -> dict[str, str]:
    """Expected physical locations from the fixture specification."""
    if f.target == I386:
        calls = {"fixed": "cdecl i32", "variadic": "variadic stack"}
        for n, (symbol, ret) in enumerate(
            zip(f.symbols, ("void", "i32", "ptr", "i32"), strict=True), 1
        ):
            registers = min(n, index % 4)
            cc = "stdcall" if index % 8 >= 4 and n > registers else "cdecl"
            calls[symbol] = f"{cc} {ret}" + (
                f" regparm({registers})" if registers else ""
            )
        return calls
    if f.name == "destructor":
        record = "i64" if index else "ptr"
        ret = "i32" if index else "sret"
        values = [
            f"({record}) -> i32",
            f"(i32, {record}, i32) -> i32",
            f"(i32) -> {ret}",
            f"({record}) -> {ret}",
        ]
    else:
        indirect = index % 2
        word = "ptr" if indirect else ("i64" if f.target == ARM else "i32")
        two = "ptr" if indirect else "i64"
        wide = "ptr" if indirect else ("i64x2" if f.target == ARM else "i64, i64")
        values = [
            f"({args}) -> i32"
            for args in (
                f"i32, {word}",
                f"{word}, {word}",
                f"ptr, {word}, i32",
                wide,
                two,
            )
        ]
    return dict(zip(f.symbols + f.controls, [*values, "(ptr) -> i32"], strict=True))


def _label(f: Family, name: str, value: str) -> str:
    # The one-operand AMD64 snapshot field predates the full call image.
    if f.target == AMD64 and name == "_Z3duo3Two":
        return {"(ptr) -> i32": "invisible reference", "(i64) -> i32": "direct i64"}[
            value
        ]
    return value


def _check_findings(
    f: Family, before: dict[str, str], after: dict[str, str], result: dict[str, Any]
) -> int:
    delta = {
        s: (_label(f, s, old), _label(f, s, after[s]))
        for s, old in before.items()
        if old != after[s]
    }
    if not delta:
        if result != _CLEAN:
            raise ValueError("spurious finding on an equivalent call")
        return 0
    rows = result["findings"]
    if (
        result["verdict"] != "BREAKING"
        or result["kinds"] != [_CC]
        or len(rows) != len(delta)
        or any(len(r) != 9 or r[0] != _CC or r[2] != "BREAKING" for r in rows)
        or {r[1]: tuple(r[4:6]) for r in rows} != delta
    ):
        raise ValueError(f"missing or misattributed call change in {f.name}")
    return len(delta)


def validate(f: Family, data: dict[str, Any], full: bool) -> dict[str, int]:
    ids = f.indices(full)
    builds = data["builds"]
    rows = data["rows"]
    if builds.keys() != {
        s + str(i) for s in ("old", "new") for i in ids
    } or rows.keys() != {f"{i}:{j}" for i, j in product(ids, repeat=2)}:
        raise ValueError("incomplete call schedule")
    for side, i in product(("old", "new"), ids):
        build = builds[side + str(i)]
        if (
            build["flags"] != f.flags(i)
            or build["client"] != expected(f, i)
            or build["client"] != build["provider"]
            or not re.fullmatch("[a-f0-9]{64}", build["sha256"])
        ):
            raise ValueError(f"invalid call witness {f.name} {side}{i}")
        canonical = builds[side + str(f.representative(i))]
        if any(build[k] != canonical[k] for k in ("client", "provider", "sha256")):
            raise ValueError("aliased provider changed")
    observations = set()
    breaks = misses = changes = 0
    for i, j in product(ids, repeat=2):
        old, new = builds["old" + str(i)], builds["new" + str(j)]
        if old["sha256"] == new["sha256"]:
            raise ValueError("provider revision missing")
        row = rows[f"{i}:{j}"]
        left, right = old["client"], new["provider"]
        count = _check_findings(f, left, right, row["matched"])
        if row["database"] != row["matched"]:
            raise ValueError("compile database lost the actual call options")
        changes += count
        breaks += int(count > 0)
        if f.name == "destructor":
            if row["default"] != row["matched"]:
                raise ValueError("header-only evidence changed")
        else:
            if row["default"] != _CLEAN:
                raise ValueError("revisit missing flag baseline")
            misses += int(count > 0)
        if row != rows[f"{f.representative(i)}:{f.representative(j)}"]:
            raise ValueError("aliased checker result changed")
        observations.add(json.dumps((left, right, row), sort_keys=True))
    if len(observations) != len(f.representatives) ** 2:
        raise ValueError("observations do not separate directed keys")
    return {
        "builds": len(builds),
        "comparisons": len(rows),
        "breaks": breaks,
        "controls": len(rows) - breaks,
        "changed_exports": changes,
        "missed_without_flags": misses,
        "representatives": len(observations),
    }


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    check_target(report["compiler"], report["target"])
    if (
        "LLD 19." not in report["linker"]
        or type(report["full"]) is not bool
        or report["families"].keys() != {f.name for f in FAMILIES}
    ):
        raise ValueError("incorrect toolchain or family list")
    return {
        f.name: validate(f, report["families"][f.name], report["full"])
        for f in FAMILIES
    }


def verify(report: dict[str, Any], reference: dict[str, Any] | None = None) -> None:
    if report["summary"] != summarize(report):
        raise ValueError("incorrect call summary")
    if reference is None:
        return
    verify(reference)
    if (
        report["full"]
        or not reference["full"]
        or any(report[k] != reference[k] for k in ("compiler", "target", "linker"))
    ):
        raise ValueError("expected short and full schedules on identical toolchains")
    for f in FAMILIES:
        for field in ("builds", "rows"):
            all_data = reference["families"][f.name][field]
            if any(
                all_data[k] != v for k, v in report["families"][f.name][field].items()
            ):
                raise ValueError("independent call replay differs")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    reference = json.loads(args.reference.read_text()) if args.reference else None
    verify(report, reference)
    print(report["summary"])


if __name__ == "__main__":
    main()
