"""Saved function constraints retain the operator of an explicit concept fold."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.fold_expanded_subsumption import FALLBACK, PREFERRED, header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize(
    ("compound", "base_disjunction"),
    ((False, False), (True, False), (True, True)),
    ids=("named", "compound", "disjunctive-base"),
)
def test_fold_operator_survives_saved_compare(
    tmp_path: Path, backend: str, compound: bool, base_disjunction: bool
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    flag = "-std=c++23"
    preferred, fallback = f"template {PREFERRED}", f"template {FALLBACK}"
    paths: dict[str, Path] = {}
    atoms: dict[str, str] = {}
    base_atoms: set[str] = set()
    cases = (
        ("and", 0, False),
        ("spelling", 0, True),
        ("or", 1, False),
        ("twin-and", 2, True),
        ("twin-or", 3, True),
    )
    if compound:
        cases += (
            ("broad-and", 4, False),
            ("broad-or", 5, True),
            ("broad-twin-and", 6, True),
            ("broad-twin-or", 7, False),
        )
    for label, form, trailing in cases:
        api, library = build_release(
            tmp_path / label,
            "clang++",
            flag,
            header(
                (form, trailing), compound=compound, base_disjunction=base_disjunction
            ),
        )
        snap = inspect(library, api, backend, [flag])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])
        table = load_snapshot(paths[label]).cxx_concept_constraints
        assert table is not None and table == snap.cxx_concept_constraints
        atoms[label] = table[preferred]
        base_atoms.add(table[fallback])
    assert atoms["spelling"] == atoms["and"]
    assert len(set(atoms.values())) == len(cases) - 1
    assert len(base_atoms) == 1

    legacy = load_snapshot(paths["and"])
    table = legacy.cxx_concept_constraints
    assert table is not None
    for key in (preferred, fallback):
        prefix, _, encoded = table[key].partition("fold-op:")
        base, sep, decoded = encoded.partition("@")
        assert prefix == "conj:" and sep and len(base) == len(decoded) == 24
        table[key] = prefix + base
    paths["legacy"] = tmp_path / "legacy.json"
    save_snapshot(legacy, paths["legacy"])

    transitions = (
        ("and", "or", True),
        ("or", "and", True),
        ("and", "twin-and", True),
        ("and", "twin-or", True),
        ("and", "spelling", False),
        ("legacy", "and", False),
        ("or", "legacy", False),
        ("legacy", "twin-and", True),
    )
    if compound:
        transitions += (
            ("and", "broad-and", True),
            ("broad-and", "broad-or", True),
            ("broad-or", "broad-and", True),
            ("broad-and", "broad-twin-or", True),
        )
    for old, new, changed in transitions:
        report = tmp_path / f"{old}-to-{new}.json"
        proc = subprocess.run(
            abicheck_command("compare", paths[old], paths[new], "-o", f"json={report}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode in {0, 2, 4}, proc.stderr
        recorded = [
            (change["kind"], change["symbol"])
            for change in json.loads(report.read_text())["changes"]
            if change["kind"]
            in {"concept_tightened", "concept_constraint_changed", "concept_removed"}
        ]
        assert recorded == (
            [("concept_constraint_changed", PREFERRED)] if changed else []
        )
