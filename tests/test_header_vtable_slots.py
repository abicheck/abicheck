# SPDX-License-Identifier: Apache-2.0
"""A header scan knows the slot of each virtual the debug info places.

No header frontend states one, so a method whose slot moved without a change to
its own class went unnamed."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux" or not shutil.which("g++"), reason="needs g++"
    ),
]

#: name -> old header, new header, definitions, the methods whose slot moved
_CASES = {
    # Without its member the virtual base is nearly empty, so it is the primary
    # base and its method comes first.
    "virtual base becomes primary": (
        "struct A { virtual int f(); bool m; };\n"
        "struct B : virtual A { virtual int g(); };",
        "struct A { virtual int f(); };\nstruct B : virtual A { virtual int g(); };",
        "int A::f() { return 1; }\nint B::g() { return 2; }",
        {"_ZN1B1gEv"},
    ),
    "methods swapped": (
        "struct A { virtual int f(); virtual int g(); };",
        "struct A { virtual int g(); virtual int f(); };",
        "int A::f() { return 1; }\nint A::g() { return 2; }",
        {"_ZN1A1fEv", "_ZN1A1gEv"},
    ),
    "base gains a method": (
        "struct A { virtual int f(); };\nstruct B : A { virtual int g(); };",
        "struct A { virtual int f(); virtual int h(); };\n"
        "struct B : A { virtual int g(); };",
        "int A::f() { return 1; }\nint B::g() { return 2; }",
        {"_ZN1B1gEv"},
    ),
    "override declared elsewhere in the class": (
        "struct A { virtual int f(); virtual int h(); };\n"
        "struct B : A { int f(); virtual int g(); };",
        "struct A { virtual int f(); virtual int h(); };\n"
        "struct B : A { virtual int g(); int f(); };",
        "int A::f() { return 1; }\nint A::h() { return 3; }\n"
        "int B::f() { return 4; }\nint B::g() { return 2; }",
        set(),
    ),
    "unchanged": (
        "struct A { virtual int f(); };",
        "struct A { virtual int f(); };",
        "int A::f() { return 1; }",
        set(),
    ),
}


def _dump(home: Path, side: str, header: str, code: str, backend: str) -> AbiSnapshot:
    root = home / side
    root.mkdir()
    (root / "a.h").write_text(header + "\n")
    extra = (
        "int A::h() { return 3; }\n" if "h()" in header and "h()" not in code else ""
    )
    (root / "a.cpp").write_text(f'#include "a.h"\n{code}\n{extra}')
    library = root / "liba.so"
    command = ["g++", "-g", "-shared", "-fPIC", "a.cpp", "-o", str(library)]
    subprocess.run(command, cwd=root, check=True)
    return dump(
        library, [root / "a.h"], [], side, "c++", lang="c++", header_backend=backend
    )


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", sorted(_CASES))
def test_every_moved_slot_names_its_method(
    tmp_path: Path, case: str, backend: str
) -> None:
    if not shutil.which(backend):
        pytest.skip(f"needs {backend}")
    old, new, code, moved = _CASES[case]
    sides = [_dump(tmp_path, s, h, code, backend) for s, h in (("o", old), ("n", new))]
    found = [
        change.symbol
        for change in compare(*sides).changes
        if change.kind.value == "type_vtable_changed" and "→" in change.description
    ]
    assert sorted(found) == sorted(moved)


def test_bases_that_trade_places_move_each_others_virtuals(tmp_path: Path) -> None:
    """Each method keeps the slot its own class gives it. The table of the class
    that inherits both changes, and castxml lists it."""
    if not shutil.which("castxml"):
        pytest.skip("needs castxml")
    header = (
        "struct A {{ virtual int f(); }};\nstruct B {{ virtual int g(); }};\n"
        "struct C : {} {{ int m; }};"
    )
    code = "int A::f() { return 1; }\nint B::g() { return 2; }\nC c;"
    old = _dump(tmp_path, "o", header.format("A, B"), code, "castxml")
    new = _dump(tmp_path, "n", header.format("B, A"), code, "castxml")
    found = {
        change.symbol
        for change in compare(old, new).changes
        if change.kind.value == "type_vtable_changed"
    }
    assert found == {"C"}
