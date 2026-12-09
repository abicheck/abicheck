# SPDX-License-Identifier: Apache-2.0
"""Check declarator-owned unions through a compiled client and stored snapshots."""

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abiforge.model.single_factors import HEADERS
from abiforge.run.single_factors import header_campaign

EDIT_KINDS = {
    "embedded-union-member-type": "UNION_FIELD_TYPE_CHANGED",
    "embedded-union-remove-member": "UNION_FIELD_REMOVED",
    "embedded-union-add-member": "UNION_FIELD_ADDED",
    "embedded-union-bitfield-width": "FIELD_BITFIELD_CHANGED",
}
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
    assert case["checker"]["findings"] == [(kind, "Tensor")]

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
    assert [(c["kind"], c["symbol"], c["field_name"]) for c in changes] == [
        (kind.lower(), "Tensor", "layout.id"),
    ]
