# SPDX-License-Identifier: Apache-2.0
"""Measure four hidden C promises against the same released client at L2 and L4."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model.calibration import Source
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.c_hidden_clients import _observe, build_family
from abiforge.run.linux_calibration import _build

FAMILIES = ("ownership", "capacity", "callback", "lifecycle")
SOURCE_EFFECTS = {
    "ownership": ("no modeled direct calls", "call free on parameter[1]"),
    "capacity": (
        "call memset on parameter[1] with length parameter[2]",
        "call memset on parameter[1] with length parameter[2] + 1",
    ),
    "callback": (
        "invoke callback parameter[1]",
        "invoke callback parameter[1]; invoke callback parameter[1]",
    ),
}


def expected_source_findings(family: str, changed: bool) -> list[tuple[str, ...]]:
    if not changed:
        return []
    if family == "lifecycle":
        return [
            (
                "source_scalar_history_return_changed",
                "entry",
                "parameter[0] history (1, 1, 0)",
                "argument[1]",
                "29",
            )
        ]
    return [
        (
            "source_parameter_effect_changed",
            "entry",
            "parameter[0] == 1",
            *SOURCE_EFFECTS[family],
        )
    ]


def replay_declared_export(root: Path, *, cpp: bool) -> dict[str, Any]:
    """Reorder two fields without altering the exported function's ELF name."""
    root = root.resolve()
    root.mkdir()
    name = "wire::" if cpp else ""
    for side, fields in (
        ("old", "int first; int second;"),
        ("control", "int first; int second;"),
        ("new", "int second; int first;"),
    ):
        decl = f"struct Pair {{ {fields} }}; int read_pair(const struct Pair *p);"
        body = "int read_pair(const struct Pair *p) { return p->first; }"
        if side == "control":
            body = "int read_pair(const struct Pair *p) { volatile int value = p->first; return value; }"
        if cpp:
            decl, body = f"namespace wire {{ {decl} }}", f"namespace wire {{ {body} }}"
        _build(
            root / side,
            Source(decl + "\n", '#include "api.h"\n' + body + "\n", is_cxx=cpp),
        )
    client = root / ("client.cpp" if cpp else "client.c")
    client.write_text(
        '#include "api.h"\nint main(void) { '
        + (f"{name}Pair" if cpp else "struct Pair")
        + f" x = {{17,29}}; return {name}read_pair(&x); }}\n"
    )
    binary = root / "client"
    subprocess.run(
        [
            "g++" if cpp else "gcc",
            "-I.",
            str(client),
            "./libpilot.so",
            "-Wl,-z,now",
            "-o",
            str(binary),
        ],
        cwd=root / "old",
        check=True,
        timeout=30,
    )
    sides = ("old", "control", "new")
    exits = {
        side: subprocess.run([binary], cwd=root / side, timeout=10).returncode
        for side in sides
    }
    if list(exits.values()) != [17, 17, 29]:
        raise ValueError(f"unexpected old client results: {exits}")
    cases = {}
    for candidate in sides[1:]:
        broken = candidate == "new"
        reports = {}
        for level, depth, exit_code in (
            ("L0", "binary", 1),
            ("L2", "headers", 4 if broken else 0),
        ):
            path = root / f"{candidate}-{level.lower()}.json"
            args: list[str | Path] = [
                "compare",
                root / "old/libpilot.so",
                root / candidate / "libpilot.so",
                "--depth",
                depth,
            ]
            if level == "L2":
                args.extend(
                    [
                        "--header",
                        f"old={root / 'old/api.h'}",
                        "--header",
                        f"new={root / candidate / 'api.h'}",
                        "--set",
                        f"compile.lang={'c++' if cpp else 'c'}",
                        "--set",
                        "compile.frontend=clang",
                    ]
                )
            _cli(*args, "-o", f"json={path}", expected=exit_code)
            reports[level] = json.loads(path.read_text())
        if (
            reports["L0"]["verdict"] != "UNCONFIRMED"
            or reports["L0"]["changes"]
            or set(reports["L0"]["evidence_tiers"]) != {"elf"}
        ):
            raise ValueError(
                f"unexpected binary-level evidence: {reports['L0']['changes']}"
            )
        changes = reports["L2"]["changes"]
        if (
            broken
            and not any(c["kind"] == "type_field_offset_changed" for c in changes)
        ) or (not broken and changes):
            raise ValueError(f"{candidate}: unexpected L2 findings {changes}")
        if not report_has_l2_header_evidence(reports["L2"]):
            raise ValueError(f"{root}: expected a header-level ELF comparison")
        cases[candidate] = {
            "L0": reports["L0"]["verdict"],
            "L2": reports["L2"]["verdict"],
            "old_client_exits": [exits["old"], exits[candidate]],
        }
    return cases


def replay_family(root: Path, family: str) -> dict[str, Any]:
    """Require the old client to distinguish a control from a key-specific break."""
    builds = build_family(root, family)
    expected = {"old": [17, 17], "control": [17, 17], "hidden": [17, 29]}
    checked: dict[str, Any] = {}
    for name, wanted in expected.items():
        build = builds[name]
        exits = [row["exit"] for row in build["observations"]]
        if exits != wanted or build["public"] != builds["old"]["public"]:
            raise ValueError(f"{family}/{name}: unexpected observation {exits}")
        path = root / name
        _compile_database(
            path,
            "pilot.c",
            [build["compiler"], *build["flags"], "pilot.c", "-o", "libpilot.so"],
        )
        checked[name] = {"old_client_exits": exits}
        if family == "lifecycle":
            repeat = _observe((root / "client").resolve(), path, 2)["exit"]
            if repeat != wanted[1]:
                raise ValueError(
                    f"{family}/{name}: unexpected repeat-open result {repeat}"
                )
            checked[name]["repeat_open_exit"] = repeat
        if name == "old":
            continue
        for mode, source in (("L2", False), ("L4+L5", True)):
            report = _compare(
                root, "clang", "libpilot.so", source=source, replacement=name
            )
            wanted_changes = expected_source_findings(
                family, source and name == "hidden"
            )
            changes = [
                (
                    change["kind"],
                    change["symbol"],
                    change.get("field_name"),
                    change.get("old_value"),
                    change.get("new_value"),
                )
                for change in report["changes"]
            ]
            verdict = "COMPATIBLE_WITH_RISK" if wanted_changes else "NO_CHANGE"
            if report["verdict"] != verdict or changes != wanted_changes:
                raise ValueError(f"{family}/{name}/{mode}: {report['changes']}")
            checked[name][mode] = report["verdict"]
            if source:
                checked[name]["L4_findings"] = changes
    return {"client_sha256": builds["old"]["client_sha256"], "versions": checked}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True)
    cases = {family: replay_family(root / family, family) for family in FAMILIES}
    cases.update(
        {
            name: replay_declared_export(root / name, cpp=cpp)
            for name, cpp in (("c-declaration", False), ("cxx-declaration", True))
        }
    )
    (root / "summary.json").write_text(json.dumps(cases, indent=2) + "\n")


if __name__ == "__main__":
    main()
