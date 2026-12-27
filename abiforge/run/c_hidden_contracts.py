# SPDX-License-Identifier: Apache-2.0
"""Check hidden C contracts against frozen clients and public Linux L2 reports."""

from __future__ import annotations

import argparse
import json
import os
import platform
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from abiforge.run.c_abi_l2 import _check_report, _cli
from abiforge.run.c_hidden_clients import PARAMETERS, build_family
from abiforge.run.hidden_contract_proof import verify_observations

# The report names an unverified protocol only where the prototype shows one:
# an ellipsis or a void pointer. The other families have an ordinary typed
# prototype, and nothing in the public evidence marks their promise as unchecked.
_VOID_POINTER = "C void pointer payloads unverified"
_SCOPE = {
    "variadic": "C variadic argument protocols unverified",
    "payload": _VOID_POINTER,
    "callback": _VOID_POINTER,
}
# Separate oracle for each execution, including the negative controls.
_EXPECTED = {
    "control": (17, 17),
    "hidden": (17, 29),
    "hidden0": (29, 17),
    "hidden_both": (29, 29),
    "visible": (127, 127),
}


def _config(backend: str) -> list[str]:
    return ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]


def _dump(folder: Path, backend: str) -> None:
    _cli(
        "dump",
        folder / "libpilot.so",
        "-H",
        folder / "api.h",
        *_config(backend),
        "-o",
        folder / "snapshot.json",
    )


def _report(
    path: Path,
    operands: list[str | Path],
    family: str,
    backend: str,
    old: dict[str, Any],
    new: dict[str, Any],
    visible: bool,
) -> dict[str, Any]:
    """Bind the public report to the exact release objects the client used."""
    findings = (
        {("func_removed", "entry"), ("func_added", "replacement")} if visible else set()
    )
    changes = _check_report(
        path, "BREAKING" if visible else "NO_CHANGE", findings, operands
    )
    report = json.loads(path.read_text(encoding="utf-8"))
    code = report["exit"]["code"]
    if changes != findings or code != (4 if visible else 0):
        raise ValueError(f"{path}: unexpected release gate {code}, {changes}")
    for side, build in (("old", old), ("new", new)):
        provenance = report["input_provenance"][side]
        if (
            provenance["frontend"] != backend
            or provenance["binary_sha256"] != build["elf_sha256"]
            or report[f"{side}_evidence_depth"] != "headers"
        ):
            raise ValueError(f"{path}: unexpected {side} provenance: {provenance}")
    notes = [
        note
        for note in report["analysis_assurance"]["notes"]
        if any(prefix in note for prefix in _SCOPE.values())
    ]
    if visible:
        if notes:
            raise ValueError(f"{path}: withdrawn entry has no shared protocol: {notes}")
    elif family not in _SCOPE:
        if notes:
            raise ValueError(f"{path}: {family} gained a scope note: {notes}")
    elif len(notes) != 1 or _SCOPE[family] not in notes[0] or "entry" not in notes[0]:
        raise ValueError(f"{path}: missing or ambiguous {family} scope: {notes}")
    return {"verdict": report["verdict"], "exit_code": code, "scope": notes}


def _compare(
    root: Path,
    family: str,
    variant: str,
    backend: str,
    builds: dict[str, Any],
) -> dict[str, Any]:
    old, new = root / "old", root / variant
    args = family, backend, builds["old"], builds[variant], variant == "visible"
    stored = _report(
        new / "stored.json", [old / "snapshot.json", new / "snapshot.json"], *args
    )
    live = _report(
        new / "live.json",
        [
            old / "libpilot.so",
            new / "libpilot.so",
            "-H",
            f"old={old / 'api.h'}",
            "-H",
            f"new={new / 'api.h'}",
            *_config(backend),
        ],
        *args,
    )
    if live != stored:
        raise ValueError(
            f"{family}/{variant}: live {live} differs from stored {stored}"
        )
    return live


def _rows(
    family: str,
    variant: str,
    old: dict[str, Any],
    new: dict[str, Any],
    result: dict[str, Any],
) -> list[dict[str, Any]]:
    visible = variant == "visible"
    if (old["public"] != new["public"]) != visible:
        raise ValueError(f"{family}/{variant}: unexpected public projection")
    rows = []
    for key, expected in enumerate(_EXPECTED[variant]):
        before, after = old["observations"][key], new["observations"][key]
        outcome = "missing_symbol" if visible else "returned"
        if before != {"exit": 17, "outcome": "returned"} or after != {
            "exit": expected,
            "outcome": outcome,
        }:
            raise ValueError(f"{family}/{variant}/{key}: client {before} -> {after}")
        rows.append(
            {
                "family": family,
                "variant": variant,
                "selector": key,
                "before": before["exit"],
                "after": after["exit"],
                "outcome": after["outcome"],
                "client_sha256": new["client_sha256"],
                "old_public": old["public"],
                "new_public": new["public"],
                **result,
            }
        )
    return rows


def campaign(root: Path, backend: str) -> dict[str, Any]:
    """Compare each replacement once per input route, then join both selectors."""
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or platform.libc_ver()[0] != "glibc"
    ):
        raise ValueError("requires Linux x86-64 glibc")

    def family_rows(family: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        directory = root / family
        builds = build_family(directory, family)
        for name in builds:
            _dump(directory / name, backend)
        rows = []
        for variant in _EXPECTED:
            result = _compare(directory, family, variant, backend, builds)
            rows.extend(_rows(family, variant, builds["old"], builds[variant], result))
        return builds, rows

    # Each family has its own directory, client and libraries.
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        done = dict(zip(PARAMETERS, pool.map(family_rows, PARAMETERS), strict=True))
    rows = [row for _, found in done.values() for row in found]
    providers = {family: builds for family, (builds, _) in done.items()}
    return {
        "backend": backend,
        "rows": rows,
        "providers": providers,
        # Broken for the frozen client, NO_CHANGE for the report, and no note.
        "undisclosed": sorted(
            {
                r["family"]
                for r in rows
                if r["after"] != 17 and r["exit_code"] == 0 and not r["scope"]
            }
        ),
        "proof": verify_observations(rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    result = campaign(root, args.backend)
    (root / "summary.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
