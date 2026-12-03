# SPDX-License-Identifier: Apache-2.0
"""Check direct re-export edges through frozen clients and saved CLI operands."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.module_reexports import interface
from abiforge.model.pp_import import interface as pp_interface
from abiforge.run.single_factors import run
from formal.experiments.module_partitions import build as build_partition
from formal.experiments.module_reexports import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def _compare(tmp_path, before, after, *, depth="headers", contract="public"):
    output = tmp_path / "report.json"
    result = run(
        abicheck_command(
            "compare",
            before,
            after,
            "--depth",
            depth,
            "--contract",
            contract,
            "-o",
            f"json={output}",
        ),
        tmp_path,
        check=False,
    )
    assert output.is_file(), result.stderr
    report = json.loads(output.read_text())
    return report, {
        (change["kind"], change["symbol"], change["old_value"], change["new_value"])
        for change in report["changes"]
        if change["kind"].startswith("module_reexport_")
    }


@pytest.mark.parametrize("attribute", ["", " [[forge_vendor::marker]]"])
def test_saved_reexport_diff_keeps_elf_and_rejects_spelling_noise(tmp_path, attribute):
    def facade(state):
        return interface(state).replace(
            "export module facade;", f"export module facade{attribute};"
        )

    old_state, new_state = (True, False, 2), (False, True, 3)
    old, old_client = build(
        tmp_path / "old", old_state, "c++20", "clang++", facade_source=facade(old_state)
    )
    new, new_client = build(
        tmp_path / "new", new_state, "c++20", "clang++", facade_source=facade(new_state)
    )
    equivalent, _ = build(tmp_path / "equivalent", (True, False, 1), "c++20", "clang++")
    assert old_client == (True, False) and new_client == (False, True)

    for contract in ("all", "public"):
        report, changes = _compare(tmp_path, old, new, contract=contract)
        assert report["verdict"] == "COMPATIBLE_WITH_RISK"
        assert changes == {
            ("module_reexport_removed", "facade -> base.core", "base.core", None),
            ("module_reexport_added", "facade -> other", None, "other"),
        }

    report, changes = _compare(tmp_path, old, equivalent)
    assert report["verdict"] == "NO_CHANGE" and not changes
    assert not _compare(tmp_path, old, new, depth="binary", contract="all")[1]

    snap = load_snapshot(old)
    assert snap.module_reexports == {"facade": ("base.core",)}
    snap.module_reexports = None
    legacy = tmp_path / "legacy.json"
    save_snapshot(snap, legacy)
    assert not _compare(tmp_path, legacy, new)[1]


def test_reexport_diff_preserves_alternate_route_and_unknown_evidence(tmp_path):
    old, old_client = build(
        tmp_path / "old",
        (True, True, 0),
        "c++20",
        "clang++",
        alternate_path=True,
    )
    new, new_client = build(
        tmp_path / "new",
        (False, True, 0),
        "c++20",
        "clang++",
        alternate_path=True,
    )
    assert old_client == new_client == (True, True)
    report, changes = _compare(tmp_path, old, new)
    assert report["verdict"] == "COMPATIBLE_WITH_RISK"
    assert changes == {
        ("module_reexport_removed", "facade -> base.core", "base.core", None)
    }

    source = interface((True, True, 0)).replace(
        "export import base", "export /* comment */ import base"
    )
    unknown, client = build(
        tmp_path / "unknown",
        (True, True, 0),
        "c++20",
        "clang++",
        alternate_path=True,
        facade_source=source,
    )
    assert client == (True, True)
    assert load_snapshot(unknown).module_reexports == {"facade": None}
    report, changes = _compare(tmp_path, old, unknown)
    assert not changes
    assert next(
        row["declined"]
        for row in report["detectors"]
        if row["name"] == "module_reexports"
    ) == [
        {
            "entity": "facade",
            "reason": "direct module re-exports were not observed on both sides",
        }
    ]

    # An anchor-free interface with no imports establishes an empty set.
    empty, client = build(
        tmp_path / "empty",
        (False, False, 0),
        "c++20",
        "clang++",
        facade_source="export module facade;\n",
        anchor=False,
    )
    assert client == (False, False)
    assert load_snapshot(empty).module_reexports == {"facade": ()}


def test_macro_imports_use_expanded_targets_in_saved_comparison(tmp_path):
    def release(name, state):
        return build(
            tmp_path / name,
            state,
            "c++20",
            "clang++",
            facade_source=pp_interface(state),
        )

    plain, before = release("plain", (True, False, 0))
    whole, aliased = release("whole", (True, False, 1))
    suffix, component = release("suffix", (True, False, 2))
    retargeted, after = release("retargeted", (False, True, 3))
    assert before == aliased == component == (True, False)
    assert after == (False, True)
    for equivalent in (whole, suffix):
        report, changes = _compare(tmp_path, plain, equivalent)
        assert report["verdict"] == "NO_CHANGE" and not changes
    report, changes = _compare(tmp_path, whole, retargeted)
    assert report["verdict"] == "COMPATIBLE_WITH_RISK"
    assert changes == {
        ("module_reexport_removed", "facade -> base.core", "base.core", None),
        ("module_reexport_added", "facade -> other", None, "other"),
    }


@pytest.mark.parametrize("remapped", [False, True], ids=["same-line", "remapped"])
def test_import_target_probe_matches_compiler_source_locations(tmp_path, remapped):
    state = (True, True, 0)
    text = interface(state).replace("base.core;\nexport", "base.core; export")
    if remapped:
        text = text.replace(
            "export import base", '#line 300 "different.cppm"\nexport import base'
        )
    snapshot, observed = build(
        tmp_path / "location", state, "c++20", "clang++", facade_source=text
    )
    assert observed == (True, True)
    assert load_snapshot(snapshot).module_reexports == {
        "facade": None if remapped else ("base.core", "other")
    }


def test_saved_partition_retarget_reports_changed_edges(tmp_path):
    old, before = build_partition(
        tmp_path / "old", (False, False, 0), "c++20", "clang++"
    )
    one, changed = build_partition(
        tmp_path / "one", (True, False, 2), "c++20", "clang++"
    )
    both, after = build_partition(
        tmp_path / "both", (True, True, 1), "c++20", "clang++"
    )
    equivalent, _ = build_partition(
        tmp_path / "equivalent", (True, True, 3), "c++20", "clang++"
    )
    assert (before, changed, after) == ((False, False), (True, False), (True, True))
    run(
        [
            "clang++",
            old.parent / "client.o",
            both.parent / "libprobe.so",
            "-o",
            "old-client",
        ],
        tmp_path,
    )
    run([tmp_path / "old-client"], tmp_path)

    def retarget(stem):
        prior, current = f"facade:{stem}.core", f"facade:{stem}.next"
        return {
            ("module_reexport_removed", f"facade -> {prior}", prior, None),
            ("module_reexport_added", f"facade -> {current}", None, current),
        }

    report, changes = _compare(tmp_path, old, one)
    assert report["verdict"] == "COMPATIBLE_WITH_RISK"
    assert changes == retarget("api")
    report, changes = _compare(tmp_path, old, both, contract="all")
    assert report["verdict"] == "COMPATIBLE_WITH_RISK"
    assert changes == retarget("api") | retarget("other")
    assert _compare(tmp_path, both, equivalent)[0]["verdict"] == "NO_CHANGE"
    assert not _compare(tmp_path, old, both, depth="binary", contract="all")[1]
    assert load_snapshot(both).module_reexports == {
        "facade": ("facade:api.next", "facade:other.next")
    }
