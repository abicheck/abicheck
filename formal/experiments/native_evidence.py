# SPDX-License-Identifier: Apache-2.0
"""Collect E12–E15 evidence without reducing observations to pass/fail totals."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from formal.experiments import (
    enum_fragment as enums,
    func_fragment as funcs,
    member_fragment as members,
    ret_fragment as returns,
    struct_ret_fragment as structs,
)
from formal.experiments.function_batch import compare_batch

TABLES = {"E12": enums, "E13": funcs, "E14": returns}
FRAGMENTS = (*TABLES, "E14b", "E15")


def collect(out: Path, fragment: str, cc: str, limit: int | None = None) -> None:
    from formal.experiments.provenance import capture

    compiler = {"gcc": "g++", "clang": "clang++"}[cc] if fragment == "E15" else cc
    with capture(out, fragment, compiler, limit):
        _collect(out, fragment, cc, limit)


def _collect(out: Path, fragment: str, cc: str, limit: int | None = None) -> None:
    out.mkdir(parents=True)
    compiler = {"gcc": "g++", "clang": "clang++"}[cc] if fragment == "E15" else cc
    target = subprocess.check_output([compiler, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(target)
    evidence: dict[str, Any] = {
        "fragment": fragment,
        "compiler": compiler,
        "target": target,
        "version": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "limit": limit,
    }
    if fragment in TABLES:
        mod = TABLES[fragment]
        rows = mod.load_export()["rows"][:limit]
        mod._write_sources(out, rows)
        evidence["probe"] = mod._build(out, cc)
        # Keep raw probes even when the CLI or extractor fails.
        (out / "probes.json").write_text(json.dumps(evidence), encoding="utf-8")
        evidence["reports"] = (
            enums._compare(out, cc)[1] if fragment == "E12" else compare_batch(out, cc)
        )
    elif fragment == "E14b":
        pairs = structs.space()[:limit]
        structs.write_sources(out, pairs)
        evidence["probe"] = structs.build_and_run(out, cc)
        evidence["reports"] = structs.abicheck_answers(out, cc, "castxml")
    else:
        cases = (members.e13_cases() + members.e14_cases() + members.mixed_cases())[
            :limit
        ]
        members._write_sources(out, cases)
        lines = members._build(out, compiler)
        from formal.experiments.member_report import assess

        evidence["reports"] = assess(out, compiler, len(cases))
        evidence["probe"] = {
            kind: {idx: text for (k, idx), text in lines.items() if k == kind}
            for kind in ("R", "A")
        }
    (out / "evidence.json").write_text(
        json.dumps(evidence, allow_nan=False), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("fragment", choices=FRAGMENTS)
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    collect(args.out.resolve(), args.fragment, args.cc, args.limit)
