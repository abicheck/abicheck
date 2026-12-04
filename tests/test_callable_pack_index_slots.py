"""Compare concrete C++26 pack selections in nested callable slots."""

import pytest

from abiforge.run.callable_pack_index_slots import (
    COMMON,
    OWNERS,
    PROFILES,
    State,
    declarations,
    replay,
)
from abiforge.run.nested_callable_aliases import check_alias_replay
from tests._callable_alias_reports import (
    assert_callable_alias_reports,
    require_pack_index_standard,
)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_pack_index_slot_schedule(tmp_path, backend, monkeypatch):
    require_pack_index_standard(tmp_path, backend, monkeypatch)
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
def test_callable_pack_index_slot_reported_types_compile(
    tmp_path, backend, monkeypatch
):
    standard = require_pack_index_standard(tmp_path, backend, monkeypatch)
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
        tmp_path,
        "clang++",
        f"-std={standard}",
        backend,
        before,
        after,
        expected,
        castxml_compiler="clang++",
    )
    assert found & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path,
        backend,
        changed,
        expected.keys(),
        cc="clang++",
        castxml_compiler="clang++",
        standard=standard,
        assert_handle_stability=True,
    )
