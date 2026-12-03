"""Compare concrete C++26 pack selections in nested callable slots."""

import platform
import shutil
import sys

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.callable_pack_index_slots import (
    COMMON,
    OWNERS,
    PROFILES,
    State,
    declarations,
    replay,
)
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from tests._callable_alias_reports import assert_callable_alias_reports


def _standard(tmp_path, backend):
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(tool) for tool in ("clang++", "nm", backend))
    ):
        pytest.skip(f"requires x86-64 ELF, Clang, nm and {backend}")
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("compiler has no C++26 mode")
    macros = run(
        ["clang++", f"-std={standard}", "-dM", "-E", "-x", "c++", "-"],
        tmp_path,
        "",
    ).stdout
    if "#define __cpp_pack_indexing " not in macros:
        pytest.skip("compiler has no C++26 pack indexing")
    return standard


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_pack_index_slot_schedule(tmp_path, backend):
    _standard(tmp_path, backend)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend)
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert len(full["rows"]) == 256
    assert len(compact["rows"]) == 16
    assert full["changed_controls"] == compact["changed_controls"] == []
    for report in (full, compact):
        assert not [row for row in report["rows"] if row["found"] != row["expected"]]

    summary = {
        (row["profile"], row["old_type"], row["new_type"]): row["found"]
        for row in compact["rows"]
    }
    assert len(summary) == 16
    for row in full["rows"]:
        key = (row["profile"], row["old_type"], row["new_type"])
        assert summary[key] == row["found"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_pack_index_slot_reported_types_compile(tmp_path, backend):
    standard = _standard(tmp_path, backend)
    (tmp_path / "owners.hpp").write_text(OWNERS, encoding="utf-8")
    before, after = list(COMMON), list(COMMON)
    expected = {}
    for profile in PROFILES:
        before.extend(declarations(profile, profile.name, State(0, 0, 0)))
        after.extend(declarations(profile, profile.name, State(1, 1, 1)))
        expected[profile.name] = True
        control = f"Repeated{profile.name}"
        before.extend(declarations(profile, control, State(0, 0, 0), repeated=True))
        after.extend(declarations(profile, control, State(1, 1, 1), repeated=True))
        expected[control] = False
    changed = {name for name, differs in expected.items() if differs}
    found = check_alias_replay(
        tmp_path, "clang++", f"-std={standard}", backend, before, after, expected
    )
    assert found & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path,
        backend,
        changed,
        expected.keys(),
        cc="clang++",
        standard=standard,
        assert_handle_stability=True,
    )
