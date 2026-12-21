# SPDX-License-Identifier: Apache-2.0
"""A distinct old and new build must witness every nested layout diagonal."""

from __future__ import annotations

import runpy
from collections import Counter
from itertools import combinations, product
from pathlib import Path
from typing import Any

import pytest

from abiforge.model.nested_upgrades import EXPORT, Profile, profiles, schedule

_VERIFY = (
    Path(__file__).resolve().parents[1]
    / "research/standard-space/compatibility-basis/verify_nested.py"
)
_SIZES = {8, 14, 20, 32}


def test_exact_ordered_minimum_and_compatible_rebuilds() -> None:
    full, reduced = schedule(False), schedule(True)
    assert len(full) == len(set(full)) == 240
    assert sum(a.layout == b.layout for a, b in full) == 72
    assert set(reduced) <= set(full)
    # One witness per ordered size pair. Four equal-size pairs are controls.
    assert Counter((a.layout[-1], b.layout[-1]) for a, b in reduced) == Counter(
        product(_SIZES, repeat=2)
    )
    assert all(a.flags != b.flags for a, b in reduced)
    assert len({p for edge in reduced for p in edge}) == 8
    # Exhaust every possible seven-build schedule. A smaller valid one could
    # be extended to seven, since adding a profile cannot remove a witness.
    for providers in combinations(profiles(), 7):
        counts = Counter(p.layout[-1] for p in providers)
        assert any(counts[n] < 2 for n in _SIZES)


def test_profile_table_binds_layout_and_representatives(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.csv"
    table = EXPORT.read_text()
    for token in ("O0-p0-e0", "12,20,28,32"):
        path.write_text(table.replace(token, "0", 1))
        with pytest.raises(ValueError, match="unexpected nested upgrade"):
            profiles(path)


def _row(a: Profile, b: Profile) -> dict[str, Any]:
    before, after = a.layout[-1], b.layout[-1]
    findings = (
        []
        if before == after
        else [
            dict(
                kind="SYMBOL_SIZE_CHANGED",
                symbol="batch",
                old_value=str(before),
                new_value=str(after),
                impact="BREAKING",
            )
        ]
    )
    return dict(
        old=a.name,
        new=b.name,
        client=119 if before == after else (0 if before < after else 255),
        checker=dict(
            verdict="BREAKING" if findings else "NO_CHANGE",
            kinds=[f["kind"] for f in findings],
            findings=findings,
            disclosed=[],
            unresolved_exports=0,
            surface_residual=None,
        ),
    )


def _report(reduced: bool) -> dict[str, Any]:
    edges = schedule(reduced)
    out: dict[str, Any] = {}
    for driver in ("gcc", "g++", "clang", "clang++"):
        std = "-std=c++17" if driver.endswith("++") else "-std=c17"
        out[driver] = dict(
            target="x86_64-linux-gnu",
            driver_version=driver + " 1",
            providers={
                p.name: dict(
                    layout=list(p.layout),
                    flags=[std, "-g0", *p.flags, "-fPIC", "-shared", "-s"],
                    sections=[".dynsym"],
                    elf_sha256="b" * 64,
                )
                for p in {q for edge in edges for q in edge}
            },
            rows=[_row(a, b) for a, b in edges],
        )
    return dict(
        backend="clang",
        mode="reduced" if reduced else "full",
        runs=out,
        header_sha256="1" * 64,
        checker_sha256="9" * 64,
    )


def test_replay_rejects_fault_not_preserved_by_the_layout_key() -> None:
    verify = runpy.run_path(str(_VERIFY))["verify"]
    full, reduced = _report(False), _report(True)
    verify(full, reduced, "clang")
    # A fault confined to -O0 old providers can pass the reduced suite.
    rows = full["runs"]["clang++"]["rows"]
    t = next(x for x in rows if x["old"].startswith("O0") and x["checker"]["findings"])
    t["checker"]["findings"].append(dict(t["checker"]["findings"][0]))
    with pytest.raises(ValueError, match="unstable observation"):
        verify(full, reduced, "clang")


@pytest.mark.parametrize(
    "damage",
    [
        "self",
        "duplicate",
        "incomplete",
        "offset",
        "debug",
        "subject",
        "client",
        "binary",
        "partial",
        "unresolved",
        "backend",
    ],
)
def test_replay_rejects_defective_evidence(damage: str) -> None:
    verify = runpy.run_path(str(_VERIFY))["verify"]
    full, reduced = _report(False), _report(True)
    run = reduced["runs"]["gcc"]
    rows = run["rows"]
    provider = run["providers"]["O2-p0-e0"]
    if damage == "self":
        rows[0]["old"] = rows[0]["new"]
    elif damage == "duplicate":
        rows.append(rows[0])
    elif damage == "incomplete":
        rows.pop()
    elif damage == "offset":
        provider["layout"][3] += 1
    elif damage == "debug":
        provider["sections"].append(".debug_info")
    elif damage == "subject":
        rows[1]["checker"]["findings"][0]["symbol"] = "other"
    elif damage == "client":
        rows[0]["client"] = 0
    elif damage == "binary":
        provider["elf_sha256"] = "0" * 64
    elif damage in {"partial", "unresolved"}:
        # Missing public evidence cannot pass even if both runs omit it.
        for report in [full, reduced]:
            for r in report["runs"]["gcc"]["rows"]:
                if damage == "partial":
                    del r["checker"]["disclosed"]
                else:
                    r["checker"]["unresolved_exports"] = 1
    else:
        reduced["backend"] = "castxml"
    with pytest.raises(ValueError):
        verify(full, reduced, "clang")
