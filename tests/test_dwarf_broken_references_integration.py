# SPDX-License-Identifier: Apache-2.0
"""A reference that names nothing in its own unit refuses the dump.

It used to read as an absent attribute: a definition without its declaration,
a member function without its ``const``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.dumper import dump
from abicheck.errors import SnapshotError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="patches an ELF section"),
]

_SOURCE = """
struct R { int m; int get(int) const; static int count; };
int R::get(int a) const { return a + m; }
int R::count = 1;
R make() { return R(); }
"""


def _library(home: Path) -> Path:
    if shutil.which("g++") is None:
        pytest.skip("g++ is not installed")
    (home / "r.cpp").write_text(_SOURCE)
    library = home / "libr.so"
    command = ["g++", "-g", "-gdwarf-5", "-shared", "-fPIC", "r.cpp", "-o", library]
    subprocess.run(command, cwd=home, check=True)
    return library


def _reference_offset(library: Path, attribute: str) -> int:
    """The file offset of the first 4-byte *attribute* value."""
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name(".debug_info")
        assert not section.compressed
        for unit in elf.get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                found = die.attributes.get(attribute)
                if found is not None and found.form == "DW_FORM_ref4":
                    return int(section["sh_offset"] + found.offset)
    raise AssertionError(f"no {attribute} in the seed")


@pytest.mark.parametrize("target", [0, 0x7FFFFFFF], ids=["the-header", "past-the-unit"])
@pytest.mark.parametrize(
    "attribute", ["DW_AT_specification", "DW_AT_object_pointer", "DW_AT_type"]
)
def test_a_broken_reference_is_a_failed_read(
    tmp_path: Path, attribute: str, target: int
) -> None:
    library = _library(tmp_path)
    assert dump(library, [], [], "1", "c++").declarations.functions
    at = _reference_offset(library, attribute)
    data = bytearray(library.read_bytes())
    data[at : at + 4] = target.to_bytes(4, "little")
    library.write_bytes(data)
    with pytest.raises(SnapshotError, match="broken reference"):
        dump(library, [], [], "1", "c++")
