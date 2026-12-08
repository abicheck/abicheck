"""Verify the minimum GCC option schedule against independently rebuilt providers."""

from __future__ import annotations

import platform
from collections import Counter
from itertools import combinations, product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_option_interactions import (
    PROFILES,
    REPRESENTATIVES,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import replay

_LEGACY = "_Z5probeU8__vectori"
_CURRENT = "_Z5probeDv4_i"
_EXPORTS = {
    (): 8,
    (_LEGACY,): 2,
    (_CURRENT,): 2,
    (_CURRENT, _LEGACY): 4,
}


def test_minimum_cover_preserves_every_export_set():
    cover = minimum_cover()
    assert len(cover) == 16
    assert Counter(profile.vector_exports() for profile in cover) == _EXPORTS
    assert set(cover.values()) == set(REPRESENTATIVES)
    assert all(
        profile.vector_exports() == rep.vector_exports()
        for profile, rep in cover.items()
    )
    assert len(REPRESENTATIVES) == len(_EXPORTS)
    assert not any(
        {p.vector_exports() for p in candidate} == _EXPORTS.keys()
        for candidate in combinations(PROFILES, 3)
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_full_and_compact_cover_identical_observations(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires native Linux x86-64")
    if not which("g++") or not which("nm"):
        pytest.skip("requires GCC and GNU nm")

    full_root, compact_root = tmp_path / "full", tmp_path / "compact"
    full = replay(full_root)
    compact = replay(compact_root, compact=True)
    assert full["compiler"] == compact["compiler"]
    assert full["controls"] == compact["controls"]
    assert {row["execution"]["symbol"] for row in full["controls"].values()} == {
        _LEGACY,
        _CURRENT,
    }
    assert all(
        row["execution"]["output"] == ["17", "11"] for row in full["controls"].values()
    )

    expected_domain = {
        f"{abi}-{alias}-{visibility}-{opt}"
        for abi, alias, visibility, opt in product(
            (3, 4), (3, 4), ("default", "hidden"), ("O0", "O2")
        )
    }
    assert set(full["rows"]) == expected_domain
    assert set(compact["rows"]) == {
        "3-3-default-O0",
        "4-4-default-O0",
        "4-3-default-O0",
        "4-3-hidden-O0",
    }
    for root, report in ((full_root, full), (compact_root, compact)):
        assert {p.parent.name for p in root.glob("*/liboption_probe.so")} == {
            "baseline-3",
            "baseline-4",
            *report["rows"],
        }
    certificate = full["certificate"]
    assert certificate == compact["certificate"]
    assert certificate["minimum_replacements"] == 4
    assert certificate["uncovered_by_single_switch"] == [(_CURRENT,)]
    assert set(certificate["profile_to_representative"]) == expected_domain

    observed_exports = Counter()
    client_patterns = set()
    for name, representative in certificate["profile_to_representative"].items():
        observation = full["rows"][name]["observation"]
        assert observation == compact["rows"][representative]["observation"], name
        exported = tuple(s for s in observation["exports"] if s != "release_id")
        observed_exports[exported] += 1
        assert observation["strong_alias"] == (exported == (_CURRENT, _LEGACY))
        exits = []
        for symbol in (_LEGACY, _CURRENT):
            result = observation["clients"][symbol]
            execution, checker = result["execution"], result["checker"]
            assert execution["symbol"] == symbol
            assert execution["output"][0] == "73"
            if symbol in exported:
                assert (execution["exit"], execution["output"][1:]) == (0, ["11"])
                assert execution["missing_symbol"] is None
                assert checker["verdict"] != "BREAKING"
            else:
                assert (execution["exit"], execution["output"][1:]) == (127, [])
                assert execution["missing_symbol"] == symbol
                assert checker["verdict"] == "BREAKING"
                assert any(
                    symbol in (subject, *affected) and impact == "BREAKING"
                    for _, subject, impact, affected in checker["findings"]
                )
            exits.append(execution["exit"])
        client_patterns.add(tuple(exits))
    assert observed_exports == _EXPORTS
    assert client_patterns == {(0, 0), (0, 127), (127, 0), (127, 127)}
