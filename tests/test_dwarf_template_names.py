# SPDX-License-Identifier: Apache-2.0
"""``clang -gsimple-template-names`` leaves arguments out; abicheck restores them.

The oracle is Clang: one source, compiled with and without the option. The two
objects are kept (``tests/fixtures/dwarf_template_names``), and rebuilt with
the installed compiler in the integration lane.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.extract.dwarf_template_names import declared_name

FIXTURES = Path(__file__).parent / "fixtures" / "dwarf_template_names"
#: Clang writes no DIE for the ``const`` of a function type that belongs to no
#: member, with or without the option: the qualifier is not in the debug info.
_NOT_WRITTEN = {
    "Types<void () const, void () &, void () &&, void () const &>": (
        "Types<void (), void () &, void () &&, void () &>"
    )
}


def _names(library: Path) -> tuple[set[str], set[str]]:
    """The recorded and the restored name of every template instance."""
    recorded, restored = set(), set()
    with library.open("rb") as stream:
        for unit in ELFFile(stream).get_dwarf_info().iter_CUs():
            for die in unit.iter_DIEs():
                tags = {child.tag for child in die.iter_children()}
                if "DW_AT_name" not in die.attributes or not any(
                    tag.startswith("DW_TAG_template_")
                    or tag.startswith("DW_TAG_GNU_template_")
                    for tag in tags
                ):
                    continue
                if die.tag == "DW_TAG_GNU_template_parameter_pack":
                    continue
                recorded.add(die.attributes["DW_AT_name"].value.decode())
                restored.add(declared_name(die))
    return recorded, restored


def _assert_restored(full: Path, simple: Path) -> None:
    expected, unchanged = _names(full)
    assert expected == unchanged
    shortened, restored = _names(simple)
    assert "Types" in shortened and "Values" in shortened
    assert len(expected) >= 25
    assert {_NOT_WRITTEN.get(name, name) for name in expected} <= restored


def test_every_kind_of_argument_is_spelled_as_clang_spells_it() -> None:
    _assert_restored(FIXTURES / "full.elf", FIXTURES / "simple.elf")


@pytest.mark.integration
@pytest.mark.parametrize("version", range(14, 21))
def test_the_installed_clang_agrees(tmp_path: Path, version: int) -> None:
    clang = shutil.which(f"clang++-{version}")
    if clang is None:
        pytest.skip(f"clang++-{version} is not installed")
    built = []
    for name, extra in (("full", []), ("simple", ["-gsimple-template-names"])):
        built.append(tmp_path / name)
        command = [clang, "-w", "-std=c++20", "-g", "-gdwarf-5", *extra]
        source = FIXTURES / "names.cpp"
        subprocess.run([*command, "-c", source, "-o", built[-1]], check=True)
    _assert_restored(*built)
