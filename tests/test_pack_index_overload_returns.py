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
from abiforge.run.single_factors import inspect, run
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


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_out_of_line_definition_preserves_pack_index_return_on_save(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialect = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={dialect}"
    live = []
    headers = []
    saved = []
    types = ["int (*(*)[][2])(char)", "long (*(*)[][2])(char)"]
    for index, concrete in enumerate(types):
        root = tmp_path / str(index)
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"""template<unsigned I, class... T> using Pick = T...[I];
using Chosen = Pick<{index}, int (*)(char), long (*)(char)>;
using Row = Chosen[2];
using Grid = Row[];
struct Owner {{ using RowGrid = ::Grid; auto read() const & -> RowGrid*; }};
auto Owner::read() const & -> RowGrid* {{ return nullptr; }}
""",
            encoding="utf-8",
        )
        library = root / "libprobe.so"
        run(
            [
                "clang++",
                flag,
                "-shared",
                "-fPIC",
                "-s",
                "-x",
                "c++",
                "-",
                "-o",
                library,
            ],
            root,
            '#include "api.hpp"\n'
            f"using Expected = {concrete};\n"
            "Owner const& receiver();\n"
            "static_assert(__is_same(decltype(receiver().read()), Expected));\n",
        )
        snapshot = root / "snapshot.json"
        save_snapshot(
            inspect(library, header, backend, [flag], castxml_compiler="clang++"),
            snapshot,
        )
        live.append(library)
        headers.append(header)
        saved.append(snapshot)
    live.extend(("-H", f"old={headers[0]}", "-H", f"new={headers[1]}"))
    live.extend(
        ("--set", f"compile.frontend={backend}", "--set", f"compile.std={dialect}")
    )
    if backend == "castxml":
        live.extend(("--set", "compile.compiler=clang++"))
    for route, operands in (("live", live), ("saved", saved)):
        output = tmp_path / f"{route}.json"
        proc = subprocess.run(
            abicheck_command("compare", *operands, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        report = json.loads(output.read_text(encoding="utf-8"))
        assert report["verdict"] == "BREAKING"
        assert {
            row["symbol"]: [row["old_value"], row["new_value"]]
            for row in report["changes"]
            if row["kind"] == "func_return_changed"
        } == {"_ZNKR5Owner4readEv": types}
