"""``contract.unresolved`` in a release report names where it came from.

An explicit ``--config`` and a ``--pack`` both set ``contract.unresolved:
warn``; the package/release report must carry the same value with each
run's own source (ADR-049 D7 provenance), and a real ABI break keeps its
exit code -- ``warn`` relaxes only the contract-coverage axis.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env
from tests.test_tar_include_root import _package

_CONFIG = "scope:\n  public: true\ncontract:\n  unresolved: warn\n"
_PACK = "id: p\nversion: 1\nkind: contract\nassignments:\n  contract.unresolved: warn\n"


@pytest.mark.integration
@pytest.mark.parametrize(("extra", "exit_code"), [("", 0), ("int b;", 4)])
def test_config_and_pack_report_same_value_with_their_own_source(
    tmp_path: Path, extra: str, exit_code: int
) -> None:
    if shutil.which("gcc") is None or shutil.which("castxml") is None:
        pytest.skip("needs gcc + castxml")
    old = _package(tmp_path, "old", "")
    new = _package(tmp_path, "new", extra)
    cfg = tmp_path / "cfg.yml"
    cfg.write_text(_CONFIG)
    base = tmp_path / "base.yml"
    base.write_text("scope:\n  public: true\n")
    pack = tmp_path / "pack.yml"
    pack.write_text(_PACK)

    def run(name: str, *args: object) -> dict:
        report = tmp_path / f"{name}.json"
        proc = subprocess.run(
            abicheck_command("compare", old, new, *args, "-o", f"json={report}"),
            env=abicheck_env(),
            capture_output=True,
            text=True,
        )
        assert proc.returncode == exit_code, proc.stderr[-2000:]
        return json.loads(report.read_text())

    via_config = run("config", "--config", cfg)
    via_pack = run("pack", "--config", base, "--pack", pack)
    a = via_config["contract_unresolved"]
    b = via_pack["contract_unresolved"]
    assert a["value"] == b["value"] == "warn"
    assert a["source"]["layer"] == "project_config"
    assert a["source"]["path"] == str(cfg)
    assert b["source"]["layer"] == "explicit_cli"
    assert b["source"]["source_kind"] == "pack_manifest"
    # The per-library entry carries the same block the summary lifts.
    assert via_config["libraries"][0]["contract_unresolved"] == a
    # Without the key the built-in default is reported as such, never as warn.
    assert run("none", "--config", base)["contract_unresolved"] == {
        "value": "not_checkable",
        "source": {"layer": "built_in_default"},
    }
