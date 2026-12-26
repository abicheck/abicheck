"""Fields of anonymous members at any depth keep their names and offsets.

The oracle is the compiler: ``offsetof`` of every name, compiled into the
library's own data and read back through ``ctypes``.
"""

from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.dwarf_metadata import parse_dwarf_metadata

pytestmark = pytest.mark.integration

#: Every body holds ``int x`` at 0 and ``int y`` at 4, in 8 bytes.
_SAME_PLACES = {
    "struct": "struct { int x; int y; };",
    "union_of_struct": "union { struct { int x; int y; }; int v[2]; };",
    "struct_of_unions": "struct { union { int x; float p; }; union { int y; float q; }; };",
    "three_deep": "union { struct { union { int x; float p; }; int y; }; int v[2]; };",
    "after_a_named_one": "int x; struct { union { struct { int y; }; float q; }; };",
}
_MOVED = "union { struct { int pad; int x; int y; }; int v[3]; };"


def _build(home: Path, compiler: str, body: str) -> Path:
    if sys.platform != "linux":
        pytest.skip("reads the DWARF of an ELF image")
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} is not installed")
    home.mkdir()
    names = sorted(set(re.findall(r"\b(\w+)(?:\[\d\])?;", body)))
    offsets = ", ".join(f"__builtin_offsetof(struct p, {n})" for n in names)
    source = home / "p.c"
    source.write_text(
        f"struct p {{ {body} }};\nint take(struct p *a) {{ return a->x; }}\n"
        f"int truth[] = {{ {offsets} }};\n"
    )
    library = home / "libp.so"
    subprocess.run(
        [compiler, "-g", "-shared", "-fPIC", source, "-o", library], check=True
    )
    values = (ctypes.c_int * len(names)).in_dll(ctypes.CDLL(str(library)), "truth")
    fields = parse_dwarf_metadata(library).structs["p"].fields
    assert {f.name: f.byte_offset for f in fields} == dict(
        zip(names, values, strict=True)
    )
    return library


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize("shape", sorted(_SAME_PLACES))
def test_grouping_fields_moves_none_and_a_real_move_is_still_a_break(
    tmp_path: Path, compiler: str, shape: str
) -> None:
    old = dump(_build(tmp_path / "old", compiler, "int x; int y;"), headers=[])
    new = dump(_build(tmp_path / "new", compiler, _SAME_PLACES[shape]), headers=[])
    kinds = {c.kind.name for c in compare(old, new).changes}
    assert not {k for k in kinds if "REMOVED" in k or "OFFSET" in k}, kinds
    moved = dump(_build(tmp_path / "moved", compiler, _MOVED), headers=[])
    assert compare(new, moved).verdict.name == "BREAKING"
