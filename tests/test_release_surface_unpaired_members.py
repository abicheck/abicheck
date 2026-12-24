# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The release contract is answered by every library a side ships.

``public_surface_reconciliation`` read the compared pairs only, so a library
with no counterpart (or out of scope) left its exports out and OLD "lacked"
symbols it exports. The other half is ADR-065: a library NEW was not given is
not proven removed, so its symbols are unknown there, not missing.

The unit matrix enumerates who exports a symbol on each side; its oracle is
written as set logic over those facts.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import AbiSnapshot
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol
from abicheck.model.release_surface import PublicObligation, ReleasePublicSurface
from abicheck.model.scope_acquisition import (
    AcquisitionState,
    InventoryCompleteness,
    MemberAcquisition,
    ScopeAcquisitionRecord,
    SideInventory,
)
from abicheck.workflows.release_public_surface import reconcile_member_sets
from abicheck.workflows.release_unpaired_members import (
    ReleaseMembers,
    read_member_exports,
)


def _member(*exports: str) -> AbiSnapshot:
    elf = ElfMetadata(soname="lib.so", symbols=[ElfSymbol(name=n) for n in exports])
    return AbiSnapshot(library="lib.so", version="1", elf=elf)


def _surface(side: str) -> ReleasePublicSurface:
    return ReleasePublicSurface(
        acquisition_key="k",
        side=side,
        resolvable=True,
        declared_symbols=frozenset({"api", "gone"}),
        obligations=tuple(
            PublicObligation(symbol=s, name=s, entity="function")
            for s in ("api", "gone")
        ),
    )


_BOOL = (False, True)


@pytest.mark.parametrize(
    ("old_paired", "old_extra", "new_paired", "proven"),
    list(itertools.product(_BOOL, repeat=4)),
)
def test_who_exports_the_symbol_decides_every_state(
    old_paired: bool, old_extra: bool, new_paired: bool, proven: bool
) -> None:
    """``core`` is compared; ``extra`` is in OLD only. ``gone`` is exported by
    OLD's core and by nobody in NEW: the real break, present in every cell."""

    def _core(exports_api: bool, *more: str) -> AbiSnapshot:
        return _member("other", *(["api"] if exports_api else []), *more)

    extra = _member("extra", *(["api"] if old_extra else []))
    result = reconcile_member_sets(
        old_members={"core": _core(old_paired, "gone"), "extra": extra},
        old_surface=_surface("old"),
        new_members={"core": _core(new_paired)},
        new_surface=_surface("new"),
        new_not_supplied={} if proven else {"extra": extra},
    )
    found = {f.symbol: f.cross_source_evolution.value for f in result.findings}
    assert found.pop("gone") == "introduced"

    in_old = old_paired or old_extra
    unknown_in_new = not new_paired and old_extra and not proven
    assert result.old is not None and result.old.coverage_complete
    assert [o.symbol for o in result.old.missing] == ([] if in_old else ["api"])
    assert [o.symbol for o in result.new.unresolved] == (
        ["api"] if unknown_in_new else []
    )
    assert result.new.coverage_complete is not unknown_in_new
    if in_old and not new_paired and not unknown_in_new:
        assert found == {"api": "introduced"}
    elif not in_old and new_paired:
        assert found == {"api": "resolved"}
    elif not in_old and not new_paired:
        assert found == {"api": "persistent"}
    else:
        assert found == {}


def _record(proven: bool, *members: MemberAcquisition) -> ScopeAcquisitionRecord:
    unproven = SideInventory(InventoryCompleteness.UNPROVEN, "listing")
    state = InventoryCompleteness.PROVEN if proven else InventoryCompleteness.UNPROVEN
    return ScopeAcquisitionRecord(
        members=members,
        old_inventory=unproven,
        new_inventory=SideInventory(state, "inventory"),
        selection="all_expected",
    )


@pytest.mark.parametrize("proven", _BOOL)
def test_only_an_inventory_proves_a_library_gone(proven: bool) -> None:
    record = _record(
        proven,
        MemberAcquisition("core", AcquisitionState.AVAILABLE, True, True),
        MemberAcquisition("extra", AcquisitionState.NOT_SUPPLIED, True, False),
    )
    old = {"core": Path("o/libcore.so.1"), "extra": Path("o/libextra.so.1")}
    new = {"core": Path("n/libcore.so.2")}
    members = ReleaseMembers.of(old, new, ["core"], record, {})
    assert members.compared == ("libcore.so.1",)
    assert members.old.unpaired == {"libextra.so.1": old["extra"]}
    assert members.new.not_supplied == ({} if proven else members.old.unpaired)
    assert not members.new.unpaired and not members.old.not_supplied


def test_members_sharing_a_file_name_stay_apart_and_unread_ones_are_named() -> None:
    old = {"a/x": Path("o/a/libx.so"), "b/x": Path("o/b/libx.so")}
    members = ReleaseMembers.of(
        old, {}, [], _record(False), {"new_failed": {"b/x": "truncated"}}
    )
    assert set(members.old.unpaired) == {"a/x", "b/x"}
    assert members.new.unread == {"b/x": "truncated"}
    assert set(members.new.not_supplied) == {"a/x"}


def test_a_file_that_cannot_be_read_is_unread_not_empty(tmp_path: Path) -> None:
    truncated = tmp_path / "libbad.so"
    truncated.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9)
    read, failed = read_member_exports({"libbad.so": truncated, "gone": tmp_path / "n"})
    assert not [n for n, m in read.items() if m.elf is not None]
    assert "libbad.so" in failed


_HEADER = """\
#pragma once
int core_fn(void); int side_fn(void); int extra_fn(void);
%s
"""


def _release(root: Path, libraries: dict[str, str], more: str = "") -> None:
    (root / "include").mkdir(parents=True)
    (root / "lib").mkdir()
    (root / "include" / "sdk.h").write_text(_HEADER % more)
    for name, functions in libraries.items():
        source = root / f"{name}.c"
        body = "".join(f"int {f}(void) {{ return 1; }}\n" for f in functions.split())
        source.write_text(body)
        subprocess.run(
            ["gcc", "-shared", "-fPIC", f"-Wl,-soname,lib{name}.so.1"]
            + ["-o", str(root / "lib" / f"lib{name}.so.1"), str(source)],
            check=True,
        )


def _compare(
    tmp_path: Path, old_operand: Path, *extra: str
) -> tuple[dict[str, object], dict[str, dict[str, object]]]:
    report = tmp_path / "r.json"
    old, new = tmp_path / "old", tmp_path / "new"
    args = ["compare", str(old_operand), str(new / "lib"), "-o", f"json={report}"]
    if old_operand.is_dir():
        args += ["-H", f"old={old / 'include'}"]
    args += ["-H", f"new={new / 'include'}", *extra]
    result = CliRunner().invoke(main, args)
    assert report.exists(), result.output
    block = json.loads(report.read_text())["public_surface_reconciliation"]
    return block, block["sides"]


def _symbols(side: dict[str, object], key: str) -> list[str]:
    return [o["symbol"] for o in side[key]]


_BASE = {"core": "core_fn", "side": "side_fn", "extra": "extra_fn"}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
@pytest.mark.parametrize("operand", ["live", "stored"])
def test_unmatched_libraries_on_both_sides(tmp_path: Path, operand: str) -> None:
    """NEW lacks ``extra``, ships a new ``plugin`` with its own function, and
    stops exporting ``side_fn``, which is the one real missing export."""
    if shutil.which("gcc") is None or shutil.which("castxml") is None:
        pytest.skip("needs gcc and castxml")
    old, new = tmp_path / "old", tmp_path / "new"
    _release(old, _BASE)
    new_libraries = {"core": "core_fn", "side": "unrelated", "plugin": "plugin_fn"}
    _release(new, new_libraries, "int plugin_fn(void);")
    facts = tmp_path / "old.facts.json"
    block, sides = _compare(tmp_path, old / "lib", "--bundle-facts-out", str(facts))
    if operand == "stored":
        block, sides = _compare(tmp_path, facts)
    assert _symbols(sides["old"], "missing_from_bundle") == []
    assert sides["old"]["satisfied_by_bundle_exports"] == 3
    assert _symbols(sides["new"], "missing_from_bundle") == ["side_fn"]
    unresolved = _symbols(sides["new"], "unresolved_under_incomplete_coverage")
    assert unresolved == ["extra_fn"]
    assert sides["new"]["coverage_complete"] is False
    assert "libextra.so" in sides["new"]["coverage_reason"]
    assert [
        (f["symbol"], f["cross_source_evolution"]) for f in block["missing_exports"]
    ] == [("side_fn", "introduced")]
