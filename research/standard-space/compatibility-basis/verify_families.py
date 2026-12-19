# SPDX-License-Identifier: Apache-2.0
"""Verify the bounded stripped Linux L2 reduction from two replay reports.

Rebuild the layout classes independently of the Lean table and the generator.
The recorded observations are evidence for these inputs and this toolchain.
"""

import argparse
import json
import re
from itertools import product
from pathlib import Path
from typing import Any

Case = tuple[str, int, int]
Row = dict[str, Any]


def layout(family: str, count: int, width: int) -> tuple[int, int, int]:
    """Lay out members in bytes, padding the next int or array element."""
    if family == "nested":
        cursor = 1 + width  # tag and inserted char array
    else:
        cursor = 4 + (width if family == "template" else 0)  # Box<int>
    while cursor % 4:
        cursor += 1
    if family == "nested":
        stride = cursor + 4  # Leaf.value
        offset = 4 + (count - 1) * stride + cursor  # Packet.id precedes slots
        return stride, offset, 4 + count * stride
    return cursor, count * cursor, count * cursor + 4  # Packet.tail


def representatives() -> dict[Case, Case]:
    first: dict[tuple[str, int, int, int, int], Case] = {}
    result: dict[Case, Case] = {}
    for case in product(
        ("nested", "template", "template_static"), (2, 5), range(1, 12)
    ):
        family, count, _ = case
        result[case] = first.setdefault((family, count, *layout(*case)), case)
    return result


def check_build(build: Row, nested: bool) -> None:
    compiler, std = ("gcc", "c17") if nested else ("g++", "c++17")
    flags = [f"-std={std}", "-O2", "-g0", "-s", "-shared", "-fPIC"]
    sections = build["sections"]
    if build["compiler"] != compiler or build["flags"] != flags:
        raise ValueError("wrong release compiler or flags")
    if (
        not isinstance(sections, list)
        or ".dynsym" not in sections
        or any(
            not isinstance(s, str)
            or s.startswith((".debug", ".zdebug", ".gnu_debug", ".symtab"))
            for s in sections
        )
    ):
        raise ValueError("expected stripped dynamic ELF")
    for key in ("elf_sha256", "header_sha256"):
        if not re.fullmatch("[0-9a-f]{64}", build[key]):
            raise ValueError(f"invalid {key}")


def check_observation(case: Case, obs: Row) -> None:
    family, count, _ = case
    nested = family == "nested"
    stride, offset, size = layout(*case)
    before = 8 if nested else 4
    broken = stride != before
    # The checker's size and field offset values are decimal strings in bits.
    expected = {
        (
            "Packet",
            "TYPE_SIZE_CHANGED",
            None,
            str(8 * (4 + count * before)),
            str(8 * size),
        ),
        (
            ("Leaf", "TYPE_FIELD_OFFSET_CHANGED", "value", "32", str(8 * (stride - 4)))
            if nested
            else (
                "Packet",
                "TYPE_FIELD_OFFSET_CHANGED",
                "tail",
                str(8 * count * before),
                str(8 * offset),
            )
        ),
    }
    claims = obs["claims"]
    subjects = ["Leaf", "Packet"] if nested else ["Box", "Box<int>", "Packet"]
    required = (
        sorted((f[0], [f[1]]) for f in expected)
        if broken
        else [(s, []) for s in subjects]
    )
    if sorted((c["entity"], c["kinds"]) for c in claims) != required or any(
        c["required"] is not broken or c["attribution"] != "matched" for c in claims
    ):
        raise ValueError(f"incorrect claims at {case}")
    rejected = (
        ["always_compatible", "always_unknown", "wrong_entity"]
        if broken
        else ["always_breaking", "always_unknown"]
    )
    if obs["rejected"] != rejected:
        raise ValueError(f"fault coverage changed at {case}")
    if (
        not isinstance(obs["findings"], list)
        or sorted({f["kind"] for f in obs["findings"]}) != obs["kinds"]
        or not isinstance(obs["disclosed"], list)
        or "unresolved_exports" not in obs
    ):
        raise ValueError(f"incomplete finding evidence at {case}")
    blocking = [f for f in obs["findings"] if f["impact"] in ("BREAKING", "API_BREAK")]
    if not broken:
        if (
            blocking
            or obs["decision"] != "TN"
            or obs["verdict"] not in ("NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK")
        ):
            raise ValueError(f"false block at {case}")
        return

    observed = {
        (f["symbol"], f["kind"], f["field_name"], f["old_value"], f["new_value"])
        for f in blocking
        if f["impact"] == "BREAKING"
    }
    if (
        obs["verdict"] != "BREAKING"
        or obs["decision"] != "TP"
        or not expected <= observed
    ):
        raise ValueError(f"missed or misattributed layout change at {case}")


def index(
    report: Row, backend: str, mode: str, domain: dict[Case, Case]
) -> dict[Case, Row]:
    if (
        report["mode"] != mode
        or report["backend"] != backend
        or report["domain_size"] != len(domain)
        or report["representatives"] != len(set(domain.values()))
        or report["failed"] != []
        or report["target"] != "x86_64-linux-gnu"
        or report["evidence"] != ["B", "H"]
        or not re.fullmatch("[0-9a-f]{64}", report["checker_sha256"])
        or any(
            not isinstance(report[k], str) or not report[k]
            for k in ("gcc", "gxx", "python")
        )
    ):
        raise ValueError(f"invalid {mode} profile")
    expected = set(domain) if mode == "full" else set(domain.values())
    rows: dict[Case, Row] = {}
    headers: set[tuple[str, int, str]] = set()
    baselines: dict[tuple[bool, int], str] = {}
    for row in report["rows"]:
        case = (row["family"], row["count"], row["width"])
        if any(
            type(row[k]) is not int
            for k in ("count", "width", "representative", "stride", "offset", "size")
        ):
            raise ValueError(f"non-integer coordinate in {mode}")
        if case not in expected or case in rows:
            raise ValueError(f"unexpected or duplicate {mode} case {case}")
        if row["representative"] != domain[case][2] or (
            row["stride"],
            row["offset"],
            row["size"],
        ) != layout(*case):
            raise ValueError(f"wrong projection at {case}")
        if row["accepted"] is not True:
            raise ValueError(f"failed replay at {case}")
        if not isinstance(row["witness"], str) or not row["witness"].strip():
            raise ValueError(f"missing witness at {case}")
        for side in ("old", "new"):
            check_build(row["builds"][side], case[0] == "nested")
        baseline = row["builds"]["old"]["header_sha256"]
        current = row["builds"]["new"]["header_sha256"]
        # Both template edits start from exactly the same Box definition.
        base_key = (case[0] == "nested", case[1])
        if baseline == current or baselines.setdefault(base_key, baseline) != baseline:
            raise ValueError(f"unexpected baseline header at {case}")
        headers.add((case[0], case[1], current))
        check_observation(case, row["observation"])
        rows[case] = row
    if rows.keys() != expected or len(headers) != len(expected):
        raise ValueError(f"incomplete {mode} domain or repeated header")
    if len(set(baselines.values())) != 4 or report["provider_builds"] != len(rows) + 4:
        raise ValueError("expected four distinct baseline providers")
    return rows


def exercised(report: Row) -> set[tuple[str, int]]:
    lines = report["checker_lines"]
    if not isinstance(lines, dict) or not lines:
        raise ValueError("missing checker instrumentation")
    result: set[tuple[str, int]] = set()
    for path, numbers in lines.items():
        if (
            not path
            or not isinstance(numbers, list)
            or not numbers
            or any(type(n) is not int or n < 1 for n in numbers)
            or numbers != sorted(set(numbers))
        ):
            raise ValueError(f"invalid line numbers for {path}")
        result.update((path, n) for n in numbers)
    return result


def verify(full: Row, reduced: Row, backend: str) -> None:
    domain = representatives()
    all_rows = index(full, backend, "full", domain)
    kept = index(reduced, backend, "reduced", domain)
    if any(full[k] != reduced[k] for k in ("gcc", "gxx", "python", "checker_sha256")):
        raise ValueError("toolchain mismatch")
    covered = exercised(full)
    missing = covered - exercised(reduced)
    if missing:
        raise ValueError(
            f"lost {len(missing)} checker lines including {sorted(missing)[:3]}"
        )
    for case, representative in domain.items():
        reference = all_rows[representative]
        replay = kept[representative]
        if (
            all_rows[case]["observation"] != reference["observation"]
            or replay["observation"] != reference["observation"]
        ):
            raise ValueError(f"observation differs at {case} vs {representative}")
        for side in ("old", "new"):
            if (
                reference["builds"][side]["header_sha256"]
                != replay["builds"][side]["header_sha256"]
            ):
                raise ValueError(f"representative input changed at {representative}")
    print(
        backend,
        f"{len(all_rows)} variants, {len(kept)} distinct layout classes verified, {len(covered)} checker lines retained",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument("full", type=Path)
    parser.add_argument("reduced", type=Path)
    args = parser.parse_args()
    try:
        verify(
            json.loads(args.full.read_text(encoding="utf-8")),
            json.loads(args.reduced.read_text(encoding="utf-8")),
            args.backend,
        )
    except (OSError, TypeError, KeyError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
