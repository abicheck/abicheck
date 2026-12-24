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

"""DWARF states a signature, so an import compared through it is verified.

``bundle_intra_dep_signature_unverified`` read a DWARF-only function as
unevidenced, because only a header parse fills ``contract_attributes``; DWARF
records the calling convention in a table of its own. The oracles are the
sources each fixture compiles.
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

from abicheck.bundle import _compute_resolution_graph
from abicheck.bundle_models import BundleSnapshot
from abicheck.bundle_signature_evidence import find_unverified_signature_findings
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.dwarf_facts import AdvancedDwarfMetadata
from abicheck.model.elf_facts import ElfImport, ElfMetadata, ElfSymbol
from abicheck.workflows.bundle_symbol_status import build_bundle_signature_evidence

_PROVIDER, _CONSUMER = "libcore.so", "libuser.so"


def _bundle() -> BundleSnapshot:
    metadata = {
        _PROVIDER: ElfMetadata(soname=_PROVIDER, symbols=[ElfSymbol(name="f")]),
        _CONSUMER: ElfMetadata(
            soname=_CONSUMER, needed=[_PROVIDER], imports=[ElfImport(name="f")]
        ),
    }
    paths = {name: Path(f"/x/{name}") for name in metadata}
    return BundleSnapshot(
        root=Path("/x"),
        libraries=paths,
        metadata=metadata,
        resolution=_compute_resolution_graph(paths, metadata),
    )


def _side(headers: bool, dwarf: bool) -> AbiSnapshot:
    function = Function(
        name="f",
        mangled="f",
        return_type="int",
        visibility=Visibility.PUBLIC,
        is_variadic=False,
        contract_attributes=[] if headers else None,
    )
    advanced = AdvancedDwarfMetadata(
        has_dwarf=dwarf, calling_conventions={"f": "normal"} if dwarf else {}
    )
    return AbiSnapshot(
        library=_PROVIDER, version="1", functions=[function], dwarf_advanced=advanced
    )


_SIDES = list(itertools.product((False, True), repeat=2))


@pytest.mark.parametrize("compact", [False, True], ids=["snapshot", "projection"])
@pytest.mark.parametrize("old", _SIDES)
@pytest.mark.parametrize("new", _SIDES)
def test_verified_exactly_when_one_source_covers_both_sides(
    old: tuple[bool, bool], new: tuple[bool, bool], compact: bool
) -> None:
    sides = [_side(*old), _side(*new)]
    if compact:
        sides = [build_bundle_signature_evidence(s) for s in sides]
    bundle = _bundle()
    findings = find_unverified_signature_findings(
        bundle, bundle, [], {_PROVIDER: sides[0]}, {_PROVIDER: sides[1]}
    )
    verified = (old[0] and new[0]) or (old[1] and new[1])
    assert [f.symbol for f in findings] == ([] if verified else ["f"])


def test_dwarf_that_does_not_name_the_function_verifies_nothing() -> None:
    side = _side(False, True)
    side.declarations.debug_advanced.calling_conventions = {"other": "normal"}
    bundle = _bundle()
    findings = find_unverified_signature_findings(
        bundle, bundle, [], {_PROVIDER: side}, {_PROVIDER: side}
    )
    assert len(findings) == 1


_CORE = (
    'extern "C" int c_fn(int v) { return v; }\nint cxx_fn(%s v) { return (int)v; }\n'
)
_USER = """\
extern "C" int c_fn(int);
int cxx_fn(int);
int use() { return c_fn(1) + cxx_fn(2); }
"""


def _release(root: Path, core: str, flag: str) -> None:
    root.mkdir()
    for name, body, link in (
        ("libcore", core, []),
        ("libuser", _USER, [str(root / "libcore.so")]),
    ):
        source = root.parent / f"{root.name}_{name}.cpp"
        source.write_text(body)
        subprocess.run(
            ["g++", flag, "-shared", "-fPIC", f"-Wl,-soname,{name}.so"]
            + ["-o", str(root / f"{name}.so"), str(source), *link],
            check=True,
        )


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
@pytest.mark.parametrize(
    ("flag", "unverified", "exit_code"),
    # Exit 1 is the UNCONFIRMED decision for a pair with export tables only.
    [("-g", set(), 0), ("-g0", {"c_fn", "_Z6cxx_fni"}, 1)],
)
def test_real_libraries(
    tmp_path: Path, flag: str, unverified: set[str], exit_code: int
) -> None:
    if shutil.which("g++") is None:
        pytest.skip("needs g++")
    core = _CORE % "int"
    _release(tmp_path / "old", core, flag)
    _release(tmp_path / "new", core + "int added() { return 0; }\n", flag)
    kind = "bundle_intra_dep_signature_unverified"
    assert _kinds(tmp_path, kind, exit_code) == unverified


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries")
def test_a_real_signature_change_is_still_reported(tmp_path: Path) -> None:
    if shutil.which("g++") is None:
        pytest.skip("needs g++")
    core = _CORE % "int"
    _release(tmp_path / "old", core, "-g")
    changed = core.replace("int c_fn(int v)", "int c_fn(double v)")
    _release(tmp_path / "new", changed, "-g")
    assert _kinds(tmp_path, "bundle_intra_dep_signature_changed", 4) == {"c_fn"}


def _kinds(root: Path, kind: str, exit_code: int = 0) -> set[str]:
    report = root / "r.json"
    args = ["compare", str(root / "old"), str(root / "new"), "-o", f"json={report}"]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == exit_code, result.output
    found = json.loads(report.read_text())["bundle_findings"]
    return {f["symbol"] for f in found if f["kind"] == kind}
