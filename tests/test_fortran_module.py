# SPDX-License-Identifier: Apache-2.0
"""Intel compiler module validation and standalone comparisons."""

import json
import os
import shutil
import struct
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.errors import SnapshotError, ValidationError
from abicheck.extract.fortran_module import _gnu_public_names, _named_candidates
from abicheck.model.fortran_module import FortranModule
from abicheck.model.snapshot import AbiSnapshot
from abiforge.run.fortran_modules import replay


def test_intel_module_names_handle_reexports_and_reject_truncation():
    records = [b"gen@ACTION", b"ALIAS+PROVIDER=ORIGINAL", b"ACTION%FORMAL"]
    table = b"".join(
        struct.pack("<4I", 17 + len(name), 12, 0, 0) + name + b"\0" for name in records
    )
    module = struct.pack("<HHII", 13, 1, 16, len(records)) + b"\0" * 4 + table
    assert _named_candidates(module) == {"action", "alias"}
    with pytest.raises(SnapshotError, match="Invalid Intel Fortran module name entry"):
        _named_candidates(module[:-1])


def test_gnu_module_uses_only_the_public_symtree():
    module = (
        b"GFORTRAN module version '16' created from m.f90\n"
        b"()\n()\n(('action' 'm' 1 2))\n()\n()\n()\n"
        b"('nested' ('unicode ()'))\n"
        b"('stable' 0 2 'reexport' 0 4 '__generated' 0 7)\n"
    )
    assert _gnu_public_names(module) == ("action", "reexport", "stable")
    with pytest.raises(SnapshotError, match="Truncated GNU Fortran module"):
        _gnu_public_names(module[:-2])


def test_fortran_names_are_compared_without_claiming_binary_symbol_changes():
    before = AbiSnapshot(
        library="m.mod", version="old", fortran_module=FortranModule("m", ("retired",))
    )
    after = AbiSnapshot(
        library="m.mod",
        version="new",
        fortran_module=FortranModule("m", ("replacement",)),
    )
    result = compare(before, after)
    assert result.verdict.value == "API_BREAK"
    assert {(c.kind.value, c.symbol) for c in result.changes} == {
        ("fortran_module_name_added", "m::replacement"),
        ("fortran_module_name_removed", "m::retired"),
    }


def test_intel_module_cannot_compare_as_a_host_binary():
    old = AbiSnapshot(library="m.mod", version="old", platform="intel-fortran-module")
    new = AbiSnapshot(library="m.so", version="new", platform="elf")
    with pytest.raises(ValidationError, match="requires the same compiler family"):
        compare(old, new)


@pytest.mark.integration
def test_fortran_module_comparison_live_and_stored(tmp_path):
    ifx = shutil.which(os.environ.get("ABICHECK_IFX", "ifx"))
    if ifx is None:
        pytest.skip("requires Intel ifx")
    result = replay(tmp_path, Path(ifx))
    assert result["matches"], result
    binary = json.loads((tmp_path / "old/witness.json").read_text())["sections"][
        "binary"
    ]
    assert binary["extensions"]["abicheck.fortran_module"]["imports"] == [
        "alias",
        "retired",
        "stable",
        "stable_generic",
    ]


@pytest.mark.integration
def test_gnu_fortran_module_comparison_live_and_stored(tmp_path):
    compiler = shutil.which(os.environ.get("ABICHECK_GFORTRAN", "gfortran"))
    if compiler is None:
        pytest.skip("requires GNU Fortran")
    result = replay(tmp_path, Path(compiler), gnu=True)
    assert result["matches"], result
