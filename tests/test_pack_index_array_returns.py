"""Exercise callable array bounds through compiler, checker and stored snapshots."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pack_index_array_returns import (
    PROBES,
    State,
    check_client_types,
    compile_release,
    expected_returns,
    replay,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_pack_index_standard


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_pack_index_array_return_schedule(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_pack_index_standard(tmp_path, backend, monkeypatch)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend)
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_pack_index_array_returns_live_and_saved(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialect = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={dialect}"
    states = {
        "base": State(0, 0),
        "spelling": State(0, 0, 1),
        "callback": State(1, 0),
        "bound": State(0, 1),
        "both": State(1, 1),
    }
    roots = {name: tmp_path / name for name in states}
    for name, state in states.items():
        root = roots[name]
        snapshot = compile_release(root, "clang++", flag, backend, state)
        save_snapshot(snapshot, root / "snapshot.json")

    old = roots["base"]
    for name, state in states.items():
        if name == "base":
            continue
        new = roots[name]
        changed = state[:2] != states["base"][:2]
        live = [
            old / "libprobe.so",
            new / "libprobe.so",
            "-H",
            f"old={old / 'api.hpp'}",
            "-H",
            f"new={new / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            f"compile.std={dialect}",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        saved = [old / "snapshot.json", new / "snapshot.json"]
        for route, operands in (("live", live), ("saved", saved)):
            output = tmp_path / f"report-{name}-{route}.json"
            result = subprocess.run(
                abicheck_command("compare", *operands, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == (4 if changed else 0), result.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert (report["verdict"] == "BREAKING") == changed
            findings = {
                row["symbol"]: row
                for row in report["changes"]
                if row["kind"] == "func_return_changed"
            }
            assert set(findings) == (PROBES.keys() if changed else set())
            if not changed:
                continue
            for root, key, field in (
                (old, states["base"], "old_value"),
                (new, state, "new_value"),
            ):
                reported = {
                    symbol: finding[field] for symbol, finding in findings.items()
                }
                expected = expected_returns(key)
                assert reported == {symbol: expected[symbol] for symbol in PROBES}
                check_client_types(root, "clang++", flag, reported)
