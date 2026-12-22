# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abiforge.run.bridge_values import compare, run, vectors


def test_every_byte_is_a_standalone_case() -> None:
    rows = vectors()
    assert len(rows) == len({r["id"] for r in rows})
    assert {f"{b:02x}" for b in range(256)} <= {r["hex"] for r in rows}


@pytest.mark.parametrize("bad", [[], [None], [{"id": False}], [{"id": 1}], [{"id": 0}]])
def test_rejects_incomplete_or_misidentified_rows(bad: list[object]) -> None:
    with pytest.raises(ValueError):
        compare([dict(id=0, trim="", utf16="", sha256=[0] * 32)], bad)


def test_rejects_duplicate_identity_even_with_correct_count() -> None:
    row = dict(id=0, trim="", utf16="", sha256=[0] * 32)
    with pytest.raises(ValueError, match="duplicate"):
        compare([row, {**row, "id": 1}], [row, row])


@pytest.mark.parametrize(
    ("digest", "reason"),
    [
        ([0] * 31, "width"),
        ([0] * 33, "width"),
        ([256] * 32, "byte"),
        ([-1] * 32, "byte"),
        ([False] * 32, "byte"),
        ([0.0] * 32, "byte"),
        ([1] * 32, "value"),
    ],
)
def test_digest_contracts_are_independent(digest: list[object], reason: str) -> None:
    row = dict(id=0, trim="", utf16="", sha256=[0] * 32)
    (error,) = compare([row], [{**row, "sha256": digest}])
    assert (error["field"], error["reason"]) == ("sha256", reason)


@pytest.mark.integration
@pytest.mark.skipif(
    not sys.platform.startswith("linux")
    or not shutil.which("node")
    or not shutil.which("gcc"),
    reason="Linux with Node.js and GCC required",
)
def test_native_and_js_boundary_with_replayed_candidate(tmp_path: Path) -> None:
    out = tmp_path / "control"
    assert run(out)["errors"] == {"node": []}
    inputs = json.loads((out / "inputs.json").read_bytes())
    indexed = {r["hex"]: r["id"] for r in inputs}
    answers = json.loads((out / "node.json").read_bytes())
    assert (
        bytes(answers[indexed["616263"]]["sha256"]).hex()
        == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    assert answers[indexed["0b"]]["trim"] == "0b"
    assert answers[indexed["80"]]["utf16"] is None
    assert answers[indexed["610062"]]["trim"] == "610062"
    earth = indexed["09f09f8c8d0d0a"]
    assert answers[earth]["utf16"] == "3cd80ddf"
    answers[earth]["utf16"] = "3cd8"
    answers[indexed["0b"]]["trim"] = ""
    answers[indexed["00"]]["sha256"][0] ^= 1
    candidate = tmp_path / "candidate.json"
    candidate.write_text(json.dumps(answers[::-1]))
    result = run(tmp_path / "trial", candidate=candidate)
    assert not result["errors"]["node"]
    assert {(e["id"], e["field"]) for e in result["errors"]["candidate"]} == {
        (earth, "utf16"),
        (indexed["0b"], "trim"),
        (indexed["00"], "sha256"),
    }
