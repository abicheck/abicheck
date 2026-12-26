# SPDX-License-Identifier: Apache-2.0
"""A constraint's integer bound is ordered by the values it admits.

The oracle enumerates the values of the operand; it knows nothing of how the
extractor states a bound.
"""

from __future__ import annotations

import itertools
import json
import operator
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.concept_constraints import (
    concept_constraint_entries,
)
from abicheck.model.concept_constraint import (
    classify_constraint_change,
    conjunctive_atoms,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("clang++") is None, reason="needs clang++"),
]

_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
}
_MIRROR = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "=="}
_CONSTANTS = range(6)
#: The operand as it is written, and the values it can have.
_OPERANDS = {
    "size": ("sizeof(T)", [range(1, 20)]),
    "alignment": ("alignof(T)", [[1, 2, 4, 8, 16]]),
    "count": ("N", [range(-10, 20)]),
    # Its type is the client's: an integer, or one with values in between.
    "dependent": ("T::value", [range(-10, 20), [n / 2 for n in range(-20, 40)]]),
}


def _concepts() -> dict[str, tuple[str, str, int, bool]]:
    return {
        f"C_{operand}_{index}": (operand, opcode, constant, mirrored)
        for operand in _OPERANDS
        for index, (opcode, constant, mirrored) in enumerate(
            itertools.product(_OPERATORS, _CONSTANTS, (False, True))
        )
    }


@pytest.fixture(scope="module")
def atoms(tmp_path_factory: pytest.TempPathFactory) -> dict[str, frozenset[str]]:
    header: Path = tmp_path_factory.mktemp("bounds") / "api.h"
    lines = []
    for name, (operand, opcode, constant, mirrored) in _concepts().items():
        spelled = _OPERANDS[operand][0]
        bound = (
            f"{constant} {_MIRROR[opcode]} {spelled}"
            if mirrored
            else f"{spelled} {opcode} {constant}"
        )
        lines.append(f"template <class T, int N> concept {name} = {bound};")
    header.write_text("\n".join(lines) + "\n")
    command = ["clang++", "-std=c++20", "-x", "c++-header", "-fsyntax-only"]
    dump = subprocess.run(
        [*command, "-Xclang", "-ast-dump=json", str(header)],
        capture_output=True,
        check=True,
        text=True,
    )
    out = {}
    for key, value, _ in concept_constraint_entries(json.loads(dump.stdout)):
        read = conjunctive_atoms(value)
        if key.startswith("concept C_"):
            assert read is not None
            out[key.removeprefix("concept ")] = read
    assert out.keys() == _concepts().keys()
    return out


def _admitted(name: str) -> list[frozenset[float]]:
    operand, opcode, constant, _ = _concepts()[name]
    accepts = _OPERATORS[opcode]
    return [
        frozenset(value for value in domain if accepts(value, constant))
        for domain in _OPERANDS[operand][1]
    ]


@pytest.mark.parametrize("operand", _OPERANDS)
def test_the_direction_follows_the_admitted_values(
    atoms: dict[str, frozenset[str]], operand: str
) -> None:
    names = [n for n, facts in _concepts().items() if facts[0] == operand]
    wrong = []
    for old, new in itertools.permutations(names, 2):
        before, after = _admitted(old), _admitted(new)
        change = classify_constraint_change("C", atoms[old], atoms[new])
        text = change[1] if change else "equivalent"
        pairs = list(zip(before, after, strict=True))
        # A size that common types have, admitted before and rejected now, breaks
        # its caller whatever else changed.
        narrower = all(a < b for b, a in pairs) or all(
            {1, 2, 4, 8, 16} & (b - a) for b, a in pairs
        )
        wider = all(b < a for b, a in pairs)
        same = all(a == b for b, a in pairs)
        # The checker does not know the domain, so it may order two bounds of
        # which one admits everything or nothing.
        if any(
            not admitted or admitted == frozenset(domain)
            for side in (before, after)
            for admitted, domain in zip(side, _OPERANDS[operand][1], strict=True)
        ):
            continue
        proven = {
            "tightened": change is not None and change[0].value == "concept_tightened",
            "relaxed": "relaxed" in text,
            "equivalent": "equivalent" in text,
        }
        expected = {"tightened": narrower, "relaxed": wider, "equivalent": same}
        if proven != expected:
            wrong.append((_concepts()[old][1:], _concepts()[new][1:], text))
    assert not wrong


def test_the_type_of_the_constant_counts_for_an_unknown_operand(
    tmp_path: Path,
) -> None:
    """``-1 < 5`` holds and ``-1 < 5u`` does not, so the bound is not narrower."""
    header = tmp_path / "api.h"
    header.write_text(
        "template <class T> concept Old = T::value < 5;\n"
        "template <class T> concept New = T::value < 9u;\n"
    )
    dump = subprocess.run(
        ["clang++", "-std=c++20", "-x", "c++-header", "-fsyntax-only"]
        + ["-Xclang", "-ast-dump=json", str(header)],
        capture_output=True,
        check=True,
        text=True,
    )
    table = {k: v for k, v, _ in concept_constraint_entries(json.loads(dump.stdout))}
    change = classify_constraint_change(
        "C",
        conjunctive_atoms(table["concept Old"]),
        conjunctive_atoms(table["concept New"]),
    )
    assert change is not None
    assert "not decidable" in change[1]
