"""Require compiler-confirmed return evidence on the exact C++ overload."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pack_index_overload_returns import (
    FREE,
    MEMBERS,
    NESTED_FREE,
    Lookup,
    OverloadSet,
    State,
    check_client_types,
    compile_release,
    expected_returns,
    replay,
)
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_pack_index_standard

_PROFILES = [
    pytest.param(FREE, Lookup.ANCHORED, id="anchored-free"),
    pytest.param(MEMBERS, Lookup.ANCHORED, id="anchored-members"),
    pytest.param(FREE, Lookup.RELATIVE, id="relative-free"),
    pytest.param(MEMBERS, Lookup.RELATIVE, id="relative-members"),
    pytest.param(NESTED_FREE, Lookup.NAMESPACE, id="namespace-free"),
    pytest.param(MEMBERS, Lookup.BASE_USING, id="base-using-members"),
]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("fixture", "lookup"), _PROFILES)
def test_pack_index_overload_return_schedule(
    tmp_path: Path,
    backend: str,
    fixture: OverloadSet,
    lookup: Lookup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_pack_index_standard(tmp_path, backend, monkeypatch)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend, fixture=fixture, lookup=lookup)
    compact = replay(
        compact_root,
        "clang++",
        backend,
        reduced=True,
        fixture=fixture,
        lookup=lookup,
    )
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("fixture", "lookup"), _PROFILES)
def test_pack_index_overload_returns_live_and_saved(
    tmp_path: Path,
    backend: str,
    fixture: OverloadSet,
    lookup: Lookup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialect = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={dialect}"
    states = {
        "base": State(0, 1),
        "short": State(1, 1),
        "long": State(0, 0),
        "swap": State(1, 0),
        "spelling": State(0, 1, 1),
    }
    roots = {name: tmp_path / name for name in states}
    for name, state in states.items():
        root = roots[name]
        snapshot = compile_release(
            root, "clang++", flag, backend, state, fixture, lookup=lookup
        )
        save_snapshot(snapshot, root / "snapshot.json")

    before = expected_returns(states["base"], fixture)
    old = roots["base"]
    for name in ("short", "long", "swap", "spelling"):
        after = expected_returns(states[name], fixture)
        changed = {symbol for symbol in before if before[symbol] != after[symbol]}
        new = roots[name]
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
        for route, inputs in (("live", live), ("saved", saved)):
            output = tmp_path / f"report-{name}-{route}.json"
            result = subprocess.run(
                abicheck_command("compare", *inputs, "-o", f"json={output}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == (4 if changed else 0), result.stderr
            report = json.loads(output.read_text(encoding="utf-8"))
            assert (report["verdict"] == "BREAKING") == bool(changed)
            findings = {
                row["symbol"]: row
                for row in report["changes"]
                if row["kind"] == "func_return_changed"
            }
            assert set(findings) == changed
            for root, expected, field in (
                (old, before, "old_value"),
                (new, after, "new_value"),
            ):
                observed = {symbol: findings[symbol][field] for symbol in changed}
                assert observed == {symbol: expected[symbol] for symbol in changed}
                if changed:
                    check_client_types(
                        root, "clang++", flag, expected | observed, fixture
                    )
