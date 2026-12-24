# SPDX-License-Identifier: Apache-2.0
"""Where a member lies and how large it is, from either compiler's DWARF."""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import sys

import pytest

from abicheck.dwarf_metadata import parse_dwarf_metadata
from abicheck.service import CompareRequest, InputSpec, run_compare_request

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="needs Linux ELF"),
    pytest.mark.parametrize("compiler", ["gcc", "clang"]),
]

POINTERS = {
    "data": "int *m;",
    "function": "int (*m)(long, ...);",
    "alias": "P m;",
    "qualified": "int *const m;",
    "array": "char *m[3];",
    "atomic": "_Atomic(int *) m;",
    "reference": "int &m;",
    "rvalue": "int &&m;",
}


def _build(tmp_path, compiler: str, text: str, name: str, language: str = "c"):
    driver = {"c": compiler, "c++": {"gcc": "g++", "clang": "clang++"}[compiler]}
    if shutil.which(driver[language]) is None:
        pytest.skip(f"needs {driver[language]}")
    folder = tmp_path / name
    folder.mkdir()
    source = folder / ("a.c" if language == "c" else "a.cpp")
    source.write_text(text)
    library = folder / "liba.so"
    subprocess.run(
        [driver[language], "-g", "-shared", "-fPIC", str(source), "-o", str(library)],
        check=True,
    )
    return library


@pytest.mark.parametrize("shape", sorted(POINTERS))
def test_a_pointer_has_the_size_the_compiler_gives_it(tmp_path, compiler, shape):
    language = "c++" if shape in {"reference", "rvalue"} else "c"
    text = f"""typedef int *P; struct S {{ {POINTERS[shape]} char end; }};
        int use(struct S *p) {{ return p->end; }}
        extern const char at[] = {{ __builtin_offsetof(struct S, end) }};\n"""
    library = _build(tmp_path, compiler, text, "one", language)
    # ``end`` needs no alignment, so its offset is the size of ``m``.
    dump = subprocess.run(
        ["readelf", "-p", ".rodata", str(library)], capture_output=True, text=True
    )
    assert dump.returncode == 0
    expected = 24 if shape == "array" else 8
    layout = parse_dwarf_metadata(library).structs["S"]
    fields = {f.name: f for f in layout.fields}
    assert fields["m"].byte_size == expected == fields["end"].byte_offset


MEMBERS = {
    "whole": "_Bool m;",
    "bits": "int m : 25;",
    "one": "unsigned m : 1;",
}


@pytest.mark.parametrize("lead", ["", "int a;", "long a;", "short a;"])
@pytest.mark.parametrize("old,new", list(itertools.permutations(MEMBERS, 2)))
def test_a_bit_field_that_stays_in_place_has_not_moved(
    tmp_path, compiler, lead, old, new
):
    def text(member: str) -> str:
        # Alignment to four bytes keeps the first bit where it was.
        body = f"{lead} int pad; {MEMBERS[member]}"
        return f"struct S {{ {body} }}; int use(struct S *p) {{ return p->m; }}\n"

    libraries = [
        _build(tmp_path, compiler, text(m), side)
        for side, m in (("old", old), ("new", new))
    ]
    starts = []
    for library in libraries:
        debug = subprocess.run(
            ["readelf", "--debug-dump=info", str(library)],
            capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip
        member = re.search(r"DW_AT_name\s*:.*\bm\n(?:.*\n)*?.*Abbrev", debug)
        assert member is not None
        bit = re.search(r"DW_AT_data_bit_offset: (\d+)", member[0])
        byte = re.search(r"DW_AT_data_member_location: (\d+)", member[0])
        starts.append(int(bit[1]) if bit else int(byte[1]) * 8)
    assert starts[0] == starts[1]
    result = run_compare_request(
        CompareRequest(*(InputSpec(path=lib) for lib in libraries))
    ).diff
    kinds = {c.kind.value for c in result.changes}
    assert not kinds & {"struct_field_offset_changed", "type_field_offset_changed"}
    assert kinds
