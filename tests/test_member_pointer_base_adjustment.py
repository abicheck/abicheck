"""Measure converted calls and reads and require exact public export attribution."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.member_pointer_base_adjustment import (
    Release,
    affected,
    build,
    expected_findings,
    replay,
)
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_modern_clang

_DECLARATORS = [
    pytest.param(False, False, id="parameter-alias"),
    pytest.param(True, False, id="direct"),
    pytest.param(False, True, id="indirect"),
]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("direct", "indirect"), _DECLARATORS)
def test_member_pointer_base_adjustment_schedule(
    tmp_path: Path,
    backend: str,
    direct: bool,
    indirect: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend, direct=direct, indirect=indirect)
    compact = replay(
        compact_root, "clang++", backend, reduced=True, direct=direct, indirect=indirect
    )
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 4
    assert full["compiled_releases"] == 8
    assert compact["compiled_releases"] == 2
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("direct", "indirect"), _DECLARATORS)
def test_member_pointer_base_adjustment_live_and_saved(
    tmp_path: Path,
    backend: str,
    direct: bool,
    indirect: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    old, new = [tmp_path / side for side in ("old", "new")]
    before, after = Release(False, True), Release(True, False, True)
    for path, release in zip((old, new), (before, after), strict=True):
        build(path, "clang++", release, direct=direct, indirect=indirect)
        snap = inspect(
            path / "libprobe.so",
            path / "api.hpp",
            backend,
            ["-std=c++17"],
            castxml_compiler="clang++",
        )
        if direct or indirect:
            owners = {
                "invoke": "api::D",
                "read_slot" if indirect else "read_field": "api::D",
                "unconverted": "api::Base",
                "unconverted_field": "api::Base",
                "other": "control::D",
                "other_field": "control::D",
                "nested_field": None,
                "deep_field": None,
            }
            if indirect:
                owners["late_alias"] = "control::D" if backend == "castxml" else None
            assert {
                fn.mangled: fn.params[0].member_pointer_owner
                for fn in snap.declarations.functions
                if fn.mangled in owners
            } == owners
        save_snapshot(snap, path / "snapshot.json")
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
        "compile.std=c++17",
        *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
    ]
    saved = [old / "snapshot.json", new / "snapshot.json"]
    for route, inputs in (("live", live), ("saved", saved)):
        output = tmp_path / f"{route}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 4, proc.stderr
        report = json.loads(output.read_text(encoding="utf-8"))
        assert report["verdict"] == "BREAKING"
        assert affected(report["changes"]) == expected_findings(
            before, after, indirect=indirect
        )


@pytest.mark.integration
def test_direct_member_pointer_preserves_real_parameter_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    snapshots = []
    versions = (
        ("old", "int", "const", "D", "api::Owner"),
        ("new", "long", "", "Other", "::api::Owner"),
    )
    for side, field_type, method_cv, binding, owner in versions:
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            f"""struct ScopeOwner {{ int value; }};
struct HiddenOwner {{ int value; }};
namespace api {{
struct D {{ int value; }};
struct Other {{ int value; }};
struct ScopeOwner {{ long value; }};
namespace {{ struct HiddenOwner {{ long value; }}; }}
using Owner = D;
using Binding = {binding};
extern "C" int global_owner(int ::ScopeOwner::*);
extern "C" int unnamed_owner(long HiddenOwner::*);
}}
extern "C" int field({field_type} {owner}::*);
extern "C" int method(int ({owner}::*)() {method_cv});
extern "C" int retarget(int api::Binding::*);
""",
            encoding="utf-8",
        )
        library = root / "libprobe.so"
        run(
            [
                "clang++",
                "-std=c++17",
                "-pedantic-errors",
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
            f"""#include "api.hpp"
extern "C" int field({field_type} {owner}::*) {{ return 0; }}
extern "C" int method(int ({owner}::*)() {method_cv}) {{ return 0; }}
extern "C" int retarget(int api::Binding::*) {{ return 0; }}
int api::global_owner(int ::ScopeOwner::*) {{ return 0; }}
int api::unnamed_owner(long HiddenOwner::*) {{ return 0; }}
""",
        )
        snap = inspect(library, header, "clang", ["-std=c++17"])
        assert {
            fn.mangled: fn.params[0].member_pointer_owner
            for fn in snap.declarations.functions
            if fn.mangled in {"global_owner", "unnamed_owner"}
        } == {"global_owner": "ScopeOwner", "unnamed_owner": None}
        snapshots.append(snap)
    old, new = snapshots
    assert {
        c.symbol: (c.old_value, c.new_value)
        for c in compare(old, new).changes
        if c.kind.value == "func_params_changed"
    } == {
        "field": ("int api::D::*", "long api::D::*"),
        "method": ("int (api::D::*)() const", "int (api::D::*)()"),
        "retarget": ("int api::D::*", "int api::Other::*"),
    }
