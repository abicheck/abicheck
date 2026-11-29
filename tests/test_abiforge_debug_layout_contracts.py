"""The DWARF observation and its public header finding describe the same edit."""

import shutil
import subprocess
import sys

import pytest

from abicheck.checker import compare
from abicheck.compare.type_layout_diff import diff_struct_layouts
from abicheck.dwarf_metadata import parse_dwarf_metadata
from abiforge.checkers.abicheck import snapshot
from abiforge.model.debug_layout_contracts import CASES


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="DWARF5 in ELF")
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_debug_and_header_layout_contract(tmp_path, case):
    if not shutil.which("gcc") or not shutil.which("castxml"):
        pytest.skip("requires GCC and CastXML")
    debug = []
    snapshots = []
    for version, members in (("old", case.old), ("new", case.new)):
        root = tmp_path / version
        root.mkdir()
        header = root / "api.h"
        header.write_text(
            f"struct Packet {{ {members} }};\nextern struct Packet packet;\n"
        )
        library = root / "libpacket.so"
        subprocess.run(
            [
                "gcc",
                "-std=c17",
                "-gdwarf-5",
                "-shared",
                "-fPIC",
                "-x",
                "c",
                "-",
                "-o",
                library,
            ],
            input='#include "api.h"\nstruct Packet packet;\n',
            cwd=root,
            text=True,
            check=True,
        )
        debug.append(parse_dwarf_metadata(library))
        snapshots.append(
            snapshot(
                library,
                [header],
                version=version,
                is_cxx=False,
                backend="castxml",
                gcc_options="-std=c17",
            )
        )
    raw = {(c.kind.name, c.symbol) for c in diff_struct_layouts(*debug)}
    reported = {
        (
            c.kind.name,
            f"{c.symbol}::{c.field_name}"
            if c.field_name and "::" not in c.symbol
            else c.symbol,
        )
        for c in compare(*snapshots).changes
    }
    assert (case.dwarf_kind, case.entity) in raw
    assert (case.header_kind, case.entity) in reported
    assert (case.dwarf_kind, case.entity) not in reported
