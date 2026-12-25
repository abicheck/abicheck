# SPDX-License-Identifier: Apache-2.0
"""A record's alignment read from DWARF, against the compiler's ``_Alignof``.

Both readers are checked: the declarations a binary-only dump compares and the
layout records a header dump keeps for ``--depth binary``.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.dumper import dump
from abicheck.model import AbiSnapshot

pytestmark = pytest.mark.integration

_RECORDS = """
struct Int { int x; };
struct Bits { unsigned a : 16; unsigned b : 16; };
struct Mixed { char c; double d; short s; };
struct Nested { char c; struct Mixed m[2]; };
struct Wide { _Alignas(64) char a[64]; };
struct Short { short s[3]; };
union Either { char c[8]; unsigned long l; };
"""
_NAMES = re.findall(r"^(?:struct|union) (\w+)", _RECORDS, re.M)
_TAGS = {name: "union" if name == "Either" else "struct" for name in _NAMES}


def _build(
    home: Path, compiler: str, *flags: str
) -> tuple[AbiSnapshot, dict[str, int]]:
    if sys.platform == "darwin":
        pytest.skip("a dylib keeps its DWARF in a dSYM, not in the image read here")
    if sys.platform == "win32" and compiler == "clang":
        pytest.skip("this clang targets MSVC, which writes a PDB, not DWARF")
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} is not installed")
    parameters = ", ".join(f"{_TAGS[n]} {n} *p{n}" for n in _NAMES)
    probe = "".join(f"int align_{n} = _Alignof({_TAGS[n]} {n});\n" for n in _NAMES)
    source = home / "rec.c"
    source.write_text(f"{_RECORDS}void take({parameters}) {{}}\n{probe}")
    library = home / "librec.so"
    command = [compiler, "-g", *flags, "-shared", "-fPIC", source, "-o", library]
    subprocess.run(command, check=True)
    listing = subprocess.run(
        [compiler, *flags, "-S", source, "-o", "-"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    truth = {
        name: int(value)
        for name, value in re.findall(
            r"^align_(\w+):\n\s+\.long\s+(\d+)", listing, re.M
        )
    }
    assert set(truth) == set(_NAMES)
    return dump(library, [], [], "1", "c"), truth


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_each_reader_gives_the_compilers_alignment(
    tmp_path: Path, compiler: str
) -> None:
    snap, truth = _build(tmp_path, compiler, "-gdwarf-5")
    declared = {t.name: t.alignment_bits for t in snap.declarations.types}
    assert snap.declarations.debug_layout is not None
    layouts = {
        name: layout.alignment
        for name, layout in snap.declarations.debug_layout.structs.items()
    }
    for name, bytes_ in truth.items():
        assert declared[name] == bytes_ * 8, name
        assert layouts[name] == bytes_, name


def test_a_unit_packed_by_an_option_states_no_natural_alignment(tmp_path: Path) -> None:
    """The layout of ``Int`` and ``Bits`` is the same packed or not."""
    snap, truth = _build(tmp_path, "gcc", "-gdwarf-5", "-fpack-struct=1")
    assert truth["Int"] == truth["Bits"] == 1
    assert snap.declarations.debug_layout is not None
    records = {t.name: t for t in snap.declarations.types}
    # A MinGW DLL also holds the records of the C runtime linked into it.
    for record in map(records.__getitem__, _NAMES):
        assert record.alignment_bits in (None, truth[record.name] * 8), record.name
        layout = snap.declarations.debug_layout.structs[record.name]
        assert layout.alignment in (0, truth[record.name]), record.name


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize(
    ("options", "packed"),
    [
        (("-fpack-struct=1",), True),
        (("-fno-pack-struct", "-fpack-struct"), True),
        (("-fpack-struct=1", "-fno-pack-struct"), True),
        (("-fpack-struct", "-fno-pack-struct"), False),
        ((), False),
    ],
)
def test_no_alignment_is_guessed_for_a_build_that_packs_records(
    tmp_path: Path, compiler: str, options: tuple[str, ...], packed: bool
) -> None:
    """``Short`` fits its natural layout, so only the option says it is packed;
    Clang's debug information never does."""
    _, truth = _build(tmp_path, compiler, *options)
    snapshot = dump(tmp_path / "librec.so", [], [], "1", "c", gcc_option_tokens=options)
    records = {t.name: t.alignment_bits for t in snapshot.declarations.types}
    assert truth["Short"] == (1 if packed else 2)
    for name in _NAMES:
        assert records[name] in (None, truth[name] * 8), name
    assert (records["Short"] is None) == packed
