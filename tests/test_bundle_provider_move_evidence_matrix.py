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

"""A symbol moved to a sibling library is one finding at every evidence level.

``bundle_provider_changed`` used to pair ``*_removed`` with ``*_added``. A
header that still declares the moved symbol turns those into visibility and
export kinds, so giving ``-H`` made the finding disappear. The oracle is the
pair of export tables each fixture builds; no kind name is part of it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.bundle import compare_bundle
from abicheck.bundle_models import BundleSnapshot
from abicheck.checker_policy import ChangeKind
from abicheck.checker_types import DiffResult
from abicheck.cli import main
from abicheck.model.change import Change
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol

Exports = dict[str, tuple[str, ...]]


def _bundle(exports: Exports) -> BundleSnapshot:
    from abicheck.bundle import _compute_resolution_graph

    metadata = {
        name: ElfMetadata(soname=f"{name}.1", symbols=[ElfSymbol(name=s) for s in syms])
        for name, syms in exports.items()
    }
    paths = {name: Path(f"/x/{name}") for name in exports}
    return BundleSnapshot(
        root=Path("/x"),
        libraries=paths,
        metadata=metadata,
        resolution=_compute_resolution_graph(paths, metadata),
    )


def _moves(old: Exports, new: Exports, *diffs: DiffResult) -> list[tuple[str, str]]:
    result = compare_bundle(_bundle(old), _bundle(new), list(diffs))
    return [
        (f.old_value or "", f.new_value or "")
        for f in result.bundle_findings
        if f.kind == ChangeKind.BUNDLE_PROVIDER_CHANGED
    ]


def _diff(library: str, kind: ChangeKind, where: str = "changes") -> DiffResult:
    change = Change(kind=kind, symbol="moved", description="")
    return DiffResult("1", "2", library, **{where: [change]})


_A, _B = "liba.so", "libb.so"


@pytest.mark.parametrize("where", ["changes", "out_of_surface_changes"])
@pytest.mark.parametrize(
    "kind",
    [
        ChangeKind.FUNC_REMOVED,
        ChangeKind.FUNC_REMOVED_ELF_ONLY,
        ChangeKind.FUNC_VISIBILITY_CHANGED,
        ChangeKind.VAR_REMOVED,
        ChangeKind.SYMBOL_ELF_VISIBILITY_CHANGED,
    ],
)
def test_the_kind_of_the_lost_export_does_not_matter(
    kind: ChangeKind, where: str
) -> None:
    moved = _moves(
        {_A: ("moved",), _B: ()}, {_A: (), _B: ("moved",)}, _diff(_A, kind, where)
    )
    assert moved == [(_A, _B)]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(
            {_A: ("moved",), _B: ()},
            {_A: ("moved",), _B: ("moved",)},
            id="also-exported-by-the-old-provider",
        ),
        pytest.param(
            {_A: ("moved",), _B: ("moved",)},
            {_A: (), _B: ("moved",)},
            id="sibling-already-exported-it",
        ),
        pytest.param({_A: ("moved",), _B: ()}, {_A: (), _B: ()}, id="only-removed"),
        pytest.param({_A: (), _B: ()}, {_A: (), _B: ("moved",)}, id="only-added"),
    ],
)
def test_not_a_move(old: Exports, new: Exports) -> None:
    assert _moves(old, new, _diff(_A, ChangeKind.FUNC_REMOVED)) == []


def test_a_suppressed_removal_stays_suppressed() -> None:
    old, new = {_A: ("moved",), _B: ()}, {_A: (), _B: ("moved",)}
    kind = ChangeKind.FUNC_VISIBILITY_CHANGED
    assert _moves(old, new, _diff(_A, kind, "suppressed_changes")) == []


_HEADER = """\
#pragma once
#define API __attribute__((visibility("default")))
API int c_function(int);
namespace ns { API int cxx_function(long); }
API extern int variable;
"""
_ANCHOR = '#include "api.h"\nAPI int anchor_%s() { return 1; }\n'
_BODY = """\
int c_function(int v) { return v; }
int ns::cxx_function(long v) { return (int)v; }
int variable = 3;
"""


def _release(root: Path, owner: str, *flags: str) -> None:
    (root / "include").mkdir(parents=True)
    (root / "lib").mkdir()
    (root / "include" / "api.h").write_text(_HEADER)
    for name in ("a", "b"):
        source = root / f"{name}.cpp"
        source.write_text(_ANCHOR % name + (_BODY if name == owner else ""))
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-fvisibility=hidden", *flags]
            + [f"-I{root / 'include'}", f"-Wl,-soname,lib{name}.so.1"]
            + ["-o", str(root / "lib" / f"lib{name}.so.1"), str(source)],
            check=True,
        )


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
@pytest.mark.parametrize("headers", [False, True], ids=["binary", "headers"])
@pytest.mark.parametrize("debug", [False, True], ids=["no-dwarf", "dwarf"])
def test_every_evidence_level_reports_the_same_moves(
    tmp_path: Path, headers: bool, debug: bool
) -> None:
    if shutil.which("g++") is None or (headers and shutil.which("castxml") is None):
        pytest.skip("needs g++ and castxml")
    flags = ("-g",) if debug else ()
    old, new = tmp_path / "old", tmp_path / "new"
    _release(old, "a", *flags)
    _release(new, "b", *flags)
    report = tmp_path / "r.json"
    args = ["compare", str(old / "lib"), str(new / "lib"), "-o", f"json={report}"]
    if headers:
        args += ["-H", f"old={old / 'include'}", "-H", f"new={new / 'include'}"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 4, result.output
    moved = {
        f["symbol"]
        for f in json.loads(report.read_text())["bundle_findings"]
        if f["kind"] == "bundle_provider_changed"
    }
    assert moved == {"_Z10c_functioni", "_ZN2ns12cxx_functionEl", "variable"}
