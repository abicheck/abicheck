"""Declaration pairs beside the API basis: Lean's outcomes, and gcc's.

``abiforge.model.api_witnesses`` holds other declarations of the rules behind
the basis rows. ``formal/lean/AbiLean/ApiBasis/Witnesses.lean`` computes the
outcomes of each; here both compilers show them.
"""

from __future__ import annotations

import csv
import platform
import shutil

import pytest

from abiforge.model.api_witnesses import WITNESSES, Witness
from abiforge.run import api_witnesses


def test_lean_judges_exactly_the_compiled_pairs() -> None:
    names = [w.name for w in WITNESSES]
    with api_witnesses.LEAN.open(encoding="utf-8", newline="") as f:
        assert [r["witness"] for r in csv.DictReader(f)] == names
    assert len(set(names)) == len(names)


def test_the_pairs_show_every_outcome() -> None:
    """A rule only ever seen to keep and accept would prove nothing."""
    outcomes = set(api_witnesses.computed().values())
    assert outcomes == {
        ("keeps", "accepts"),
        ("keeps", "rejects"),
        ("keeps", "differs"),
        ("breaks", "accepts"),
        ("breaks", "rejects"),
    }


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="Requires the ELF loader")
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize("witness", WITNESSES, ids=lambda w: w.name)
def test_a_compiler_shows_what_lean_computed(witness: Witness, compiler: str) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"Requires {compiler}")
    got = api_witnesses.measure(witness, compiler)
    assert got == api_witnesses.computed()[witness.name]
