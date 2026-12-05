"""Replay base identities and changes through header readers and saved snapshots."""

from __future__ import annotations

import shutil

import pytest

from abicheck.model import Fact
from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.checkers.abicheck import CHECKER
from abiforge.run.base_alias_layout import Release, Spelling, build, judge_bases, replay
from abiforge.run.single_factors import inspect, run
from tests._callable_alias_reports import require_modern_clang


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_base_alias_layout_schedule(tmp_path, backend, monkeypatch):
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", "c++20", backend)
    compact = replay(compact_root, "clang++", "c++20", backend, reduced=True)
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert compact["compact_rows"] == full["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_base_alias_layout_survives_snapshot_roundtrip(tmp_path, backend, monkeypatch):
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    snapshots = []
    for index, release in enumerate(
        (
            Release(False, False),
            Release(False, False, Spelling.CV_ALIAS),
            Release(True, False),
            Release(False, True, Spelling.DIRECT),
        )
    ):
        root = tmp_path / str(index)
        snapshot = build(root, "clang++", "c++20", backend, release)
        save_snapshot(snapshot, root / "snapshot.json")
        snapshots.append(load_snapshot(root / "snapshot.json"))
    original, respelled, retargeted, virtual = snapshots
    assert judge_bases(original, respelled) == []
    assert judge_bases(original, retargeted) == ["TYPE_BASE_CHANGED"]
    assert judge_bases(original, virtual) == [
        "BASE_CLASS_VIRTUAL_CHANGED",
        "TYPE_BASE_CHANGED",
    ]

    # Old snapshots still compare their original spelling evidence.
    for record in original.declarations.types:
        record.cxx_direct_bases_fact = Fact.not_collected()
    assert judge_bases(original, retargeted) == []


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_same_short_base_names_preserve_order_and_access(
    tmp_path, backend, monkeypatch
):
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    common = """#pragma once
namespace left { struct Base { int left; }; }
namespace right { struct Base { int right; }; }
using Left = left::Base;
using Right = right::Base;
"""
    cxx = ["clang++", "-std=c++20", "-x", "c++", "-"]
    snapshots = []
    for side, bases, first, public_left in (
        ("old", "Left, Right", "left::Base", True),
        ("new", "right::Base, protected left::Base", "right::Base", False),
    ):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            common + f"struct Derived : {bases} {{ bool first() const; }};\n"
            'extern "C" bool first_base(const Derived&);\n',
            encoding="utf-8",
        )
        library = root / "libprobe.so"
        run(
            [*cxx, "-shared", "-fPIC", "-s", "-o", library],
            root,
            '#include "api.hpp"\n'
            "#include <cstdint>\n"
            f"bool Derived::first() const {{ return reinterpret_cast<std::uintptr_t>(this) == "
            f"reinterpret_cast<std::uintptr_t>(static_cast<const {first}*>(this)); }}\n"
            'extern "C" bool first_base(const Derived& value) { return value.first(); }\n',
        )
        run(
            [*cxx, "-L.", "-Wl,-rpath,$ORIGIN", "-lprobe", "-o", "client"],
            root,
            '#include "api.hpp"\nint main() { return first_base(Derived{}) ? 0 : 1; }',
        )
        run([root / "client"], root)
        conversion = run(
            [*cxx, "-fsyntax-only"],
            root,
            '#include "api.hpp"\nconst left::Base* left_base(const Derived* d) { return d; }',
            check=False,
        )
        assert conversion.returncode == int(not public_left)
        snapshots.append(inspect(library, header, backend, ["-std=c++20"]))

    result = CHECKER.judge(*snapshots)
    assert {
        finding.kind
        for finding in result.findings
        if finding.symbol == "Derived"
        and finding.kind
        in {
            "TYPE_BASE_CHANGED",
            "BASE_CLASS_POSITION_CHANGED",
            "BASE_CLASS_ACCESS_NARROWED",
        }
    } == {"BASE_CLASS_POSITION_CHANGED", "BASE_CLASS_ACCESS_NARROWED"}
