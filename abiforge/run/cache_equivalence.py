# SPDX-License-Identifier: Apache-2.0
"""Replay a transitive C++ header edit in private cold, warm and reference caches."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from abiforge.checkers import abicheck_cli, warm_cli


def _extract(folder: Path, cache: Path, output: Path, reference: bool = False) -> dict:
    env = dict(os.environ, XDG_CACHE_HOME=str(cache))
    env["ABICHECK_PERSISTENT_CACHE"] = "1"
    env.pop("ABICHECK_REFERENCE_MODE", None)
    if reference:
        env["ABICHECK_REFERENCE_MODE"] = "1"
    subprocess.run(
        [
            *warm_cli.command(),
            "dump",
            str(folder / "libsample.so"),
            "-H",
            str(folder / "api.hpp"),
            "--label",
            "1",
            "-o",
            str(output),
        ],
        env=env,
        check=True,
        capture_output=True,
        timeout=300,
    )
    sections = json.loads(output.read_bytes())["sections"]
    records = sections["types"]["payload"]["types"]
    (record,) = [r for r in records if r["name"] == "Payload"]
    return dict(
        identity=record["entity_id"],
        bits=record["size_bits"],
        fields=[(f["name"], f["offset_bits"]) for f in record["fields"]],
        functions=sorted(
            f["mangled"] for f in sections["declarations"]["payload"]["functions"]
        ),
        profile=sections["layout"]["payload"]["contract"]["profile_fields"],
    )


def run(out: Path, driver: str = "g++") -> dict:
    out = out.resolve()
    out.mkdir(parents=True)
    live = out / "live"
    live.mkdir()
    (live / "api.hpp").write_text(
        '#include "decl.hpp"\nextern "C" int sample(Payload*);\n'
    )
    decl = live / "decl.hpp"
    decl.write_text("struct Payload { int tag; int value; };\n")
    # The provider never accesses the fields. Keep its bytes and the umbrella
    # header fixed, so only a transitive dependency can invalidate extraction.
    cpp = live / "api.cpp"
    cpp.write_text(
        '#include "api.hpp"\nextern "C" int sample(Payload*) { return 7; }\n'
    )
    subprocess.run(
        [driver, "-std=c++17", "-shared", "-fPIC", cpp, "-o", live / "libsample.so"],
        check=True,
    )
    cache = out / "cache"
    states = {}

    def measure(label: str, reference: bool = False) -> dict:
        return _extract(live, cache, out / (label + ".json"), reference)

    states["cold"] = measure("cold")
    states["warm"] = measure("warm")
    states["reference"] = measure("reference", True)
    decl.write_text("struct Payload { int tag; int gap; int value; };\n")
    states["incremental"] = measure("incremental")
    states["clean"] = measure("clean", True)
    cache = out / "concurrent-cache"
    with ThreadPoolExecutor(max_workers=2) as pool:
        for label, value in zip(
            ("first", "second"), pool.map(measure, ("first", "second")), strict=True
        ):
            states[label] = value
    states["after_parallel"] = measure("after_parallel")
    (out / "observations.json").write_text(json.dumps(states, indent=2))
    check(states)
    check_reports(out)
    return states


def check_reports(out: Path) -> None:
    """The same directed offset must reach the public report in both lanes."""
    answers = []
    for old, new in (("cold", "incremental"), ("reference", "clean")):
        step = abicheck_cli.run(
            out / f"{old}.json",
            out / f"{new}.json",
            out,
            headers=None,
            stem=f"from-{old}",
        )
        if step.steps[0].exit != 4:
            raise ValueError(f"expected an ABI break after {old}")
        report = abicheck_cli.parse((out / step.reports["report"]).read_text())
        findings = sorted(
            (
                c["kind"],
                c["symbol"],
                c.get("field_name") or "",
                str(c.get("old_value")),
                str(c.get("new_value")),
            )
            for c in report["changes"]
        )
        if (
            "type_field_offset_changed",
            "Payload",
            "value",
            "32",
            "64",
        ) not in findings:
            raise ValueError("lost public offset")
        answers.append((report["verdict"], findings))
    if answers[0] != answers[1] or answers[0][0] != "BREAKING":
        raise ValueError("divergent cached judgement")


def check(states: dict) -> None:
    for ref, others, expected in (
        ("reference", ("cold", "warm"), 32),
        ("clean", ("incremental", "first", "second", "after_parallel"), 64),
    ):
        if dict(states[ref]["fields"]).get("value") != expected:
            raise ValueError(f"unexpected reference layout: {ref}")
        for label in others:
            if states[label] != states[ref]:
                raise ValueError(f"stale or divergent extraction: {label}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--driver", choices=("g++", "clang++"), default="g++")
    args = p.parse_args()
    run(args.out, args.driver)
