# SPDX-License-Identifier: Apache-2.0
"""Check declarator-owned unions through a compiled client and stored snapshots."""

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker import compare
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Variable
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from abicheck.serialization import snapshot_from_dict, snapshot_to_dict
from abiforge.model.single_factors import HEADERS
from abiforge.run.single_factors import header_campaign
from abiforge.run.variable_aggregate import build

EDIT_KINDS = {
    "embedded-union-member-type": "UNION_FIELD_TYPE_CHANGED",
    "embedded-union-remove-member": "UNION_FIELD_REMOVED",
    "embedded-union-add-member": "UNION_FIELD_ADDED",
    "embedded-union-bitfield-width": "FIELD_BITFIELD_CHANGED",
}
#: The added ``int id`` is declared first, so ``Tensor t{{1}}`` now sets it and
#: not ``spare[0]``: a rebuilt client writes other bytes.
FIRST_MEMBER_EDIT = "embedded-union-add-member"
EDITS = tuple(edit for edit in HEADERS if edit.name in EDIT_KINDS)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("edit", EDITS, ids=lambda edit: edit.name)
def test_embedded_union_member_change(tmp_path: Path, backend: str, edit) -> None:
    if any(shutil.which(tool) is None for tool in ("g++", "clang++", backend)):
        pytest.skip(f"requires g++, clang++, and {backend}")
    kind = EDIT_KINDS[edit.name]
    (case,) = header_campaign(tmp_path, "g++", "c++17", backend, edits=(edit,))
    assert case["old_client_compiles"] is edit.compatible
    new_first = edit.name == FIRST_MEMBER_EDIT
    expected = [(kind, "Tensor")]
    if new_first:
        expected.append(("UNION_FIRST_MEMBER_CHANGED", "Tensor"))
    assert sorted(case["checker"]["findings"]) == expected

    cli = CliRunner()
    snapshots = []
    for side in ("old", "new"):
        header = tmp_path / f"{edit.name}-{side}" / "api.hpp"
        snapshot = tmp_path / f"{side}.json"
        dumped = cli.invoke(
            main,
            [
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                f"compile.frontend={backend}",
                "-o",
                str(snapshot),
            ],
        )
        assert dumped.exit_code == 0, dumped.output
        declarations = json.loads(snapshot.read_text())["sections"]["declarations"]
        shapes = declarations["extensions"]["abicheck.embedded_aggregates"]
        assert shapes["Tensor"]["layout"][0] == "union"
        snapshots.append(str(snapshot))

    report = tmp_path / "report.json"
    compared = cli.invoke(main, ["compare", *snapshots, "-o", f"json={report}"])
    if not edit.compatible:
        assert compared.exit_code == 4, compared.output
    changes = json.loads(report.read_text())["changes"]
    first = [c for c in changes if c["kind"] == "union_first_member_changed"]
    assert [(c["symbol"], c["old_value"], c["new_value"]) for c in first] == (
        [("Tensor", "spare", "id")] if new_first else []
    )
    assert [
        (c["kind"], c["symbol"], c["field_name"]) for c in changes if c not in first
    ] == [
        (kind.lower(), "Tensor", "layout.id"),
    ]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("language", ("c", "c++"))
@pytest.mark.parametrize("retyped", (True, False), ids=("changed", "moved"))
def test_unnamed_union_of_header_variable(
    tmp_path: Path, backend: str, language: str, retyped: bool
) -> None:
    compiler = "gcc" if language == "c" else "g++"
    if not all(shutil.which(tool) for tool in (compiler, backend)):
        pytest.skip(f"requires {compiler} and {backend}")
    headers, client_exits = build(tmp_path, language=language, retyped=retyped)
    assert client_exits == (0, int(retyped))
    snapshots = []
    cli = CliRunner()
    for header, expected in zip(
        headers, ("float", "double" if retyped else "float"), strict=True
    ):
        stored = header.with_suffix(".json")
        dumped = cli.invoke(
            main,
            [
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                f"compile.frontend={backend}",
                "--set",
                f"compile.lang={language}",
                "-o",
                str(stored),
            ],
        )
        assert dumped.exit_code == 0, dumped.output
        declarations = json.loads(stored.read_text())["sections"]["declarations"]
        assert all(
            "embedded_aggregate" not in row
            for row in declarations["payload"]["variables"]
        )
        shapes = declarations["extensions"]["abicheck.variable_embedded_aggregates"]
        (shape,) = shapes.values()
        assert shape == [
            "union",
            [
                ["bits", "unsigned int", None],
                ["value", expected, None],
                ["reserve", "double", None],
            ],
        ]
        snapshots.append(str(stored))

    report = tmp_path / "report.json"
    compared = cli.invoke(main, ["compare", *snapshots, "-o", f"json={report}"])
    assert compared.exit_code == (4 if retyped else 0), compared.output
    changes = json.loads(report.read_text())["changes"]
    assert [c["kind"] for c in changes] == (["var_type_changed"] if retyped else [])
    if retyped:
        assert "float value;" in changes[0]["old_value"]
        assert "double value;" in changes[0]["new_value"]


def test_missing_variable_aggregate_is_unknown_in_flat_snapshots() -> None:
    variable = Variable(
        "marker",
        "marker",
        "const union (unnamed union:api.h#1)",
        embedded_aggregate=EmbeddedAggregate(
            "union", (EmbeddedAggregateMember("value", "float", None),)
        ),
    )
    original = AbiSnapshot(library="lib", version="1", variables=[variable])
    document = snapshot_to_dict(original)
    rich = snapshot_from_dict(document)
    assert (
        rich.declarations.variables[0].embedded_aggregate == variable.embedded_aggregate
    )
    document["variables"][0].pop("embedded_aggregate")
    legacy = snapshot_from_dict(document)
    assert legacy.declarations.variables[0].embedded_aggregate is None
    assert not compare(rich, legacy).changes
