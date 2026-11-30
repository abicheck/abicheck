"""Keep executable witnesses and edition-specific production IDs in sync."""

import csv
import json
import platform
import shutil
import sys

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.single_factors import FUNDAMENTALS, HEADERS, OPTIONS, PARAMETERS
from abiforge.run import single_factors


def test_each_edit_has_a_unique_id_and_a_production_in_every_applicable_edition():
    edits = PARAMETERS + HEADERS
    assert len({e.name for e in edits}) == len(edits)
    assert set(FUNDAMENTALS) <= {e.name for e in PARAMETERS}
    with single_factors.MAP.open() as file:
        grammar = {r["production"]: r for r in csv.DictReader(file)}
    for std, draft in single_factors.DRAFT.items():
        for e in edits:
            if e.since <= STANDARD_BY_NAME[std].year:
                assert grammar[e.grammar][draft] == "1", (e.name, draft)


@pytest.mark.integration
def test_single_factor_cpp20_receipt(tmp_path, monkeypatch):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("Linux x86-64 witnesses")
    if not all(shutil.which(tool) for tool in ("g++", "castxml")):
        pytest.skip("requires GCC and CastXML")
    output = tmp_path / "receipt.json"
    monkeypatch.setattr(sys, "argv", ["single_factors", str(output)])
    single_factors.main()
    receipt = json.loads(output.read_text())
    assert {e.name for e in PARAMETERS} == {r["name"] for r in receipt["parameters"]}
    assert {e.name for e in HEADERS} == {r["name"] for r in receipt["header_edits"]}
    assert {None, *OPTIONS} == {r["flag"] for r in receipt["option_trials"]}
    assert all(
        r["checker"]["verdict"] == "BREAKING"
        for r in receipt["parameters"]
        if not r["frozen_object_links"]
    )
    assert receipt["option_trials"][0]["checker"]["verdict"] == "NO_CHANGE"
