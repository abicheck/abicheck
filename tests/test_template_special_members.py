"""What a class template's instances can be made from, before any exists.

A constructor of any kind takes the implicit default one away
([class.default.ctor]/1). The oracle compiles a client that makes an object of
the instance from nothing, against both headers.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_source_names_integration import build, compare

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(not shutil.which("g++"), reason="needs g++"),
]

#: The members of ``template <class T> struct Two`` in both releases.
EDITS = {
    "value_constructor": ("T a; T b;", "Two(T x, T y); T a; T b;"),
    "all_defaults": ("T a; T b;", "Two(T x = T(), T y = T()); T a; T b;"),
    "defaulted": ("int a;", "Two() = default; explicit Two(T x); int a;"),
    "deleted": ("int a;", "Two() = delete; int a;"),
    "nested_instance": ("One<T> a;", "Two(const One<T> &x); One<T> a;"),
    "reference_member": ("T &a;", "Two(T &x); T &a;"),
    "had_one": ("Two(T x); T a;", "Two(T x); Two(T x, T y); T a;"),
    "member_added": ("T a;", "T a; T b;"),
}


def _made_of_nothing(where: Path) -> bool:
    (where / "use.cpp").write_text('#include "api.h"\nauto o = Two<int>();\n')
    done = subprocess.run(
        ["g++", "-std=c++17", "-fsyntax-only", str(where / "use.cpp")],
        capture_output=True,
    )
    return done.returncode == 0


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("instance", ["", "extern template struct Two<int>;"])
@pytest.mark.parametrize("edit", EDITS)
def test_a_lost_default_constructor_is_reported(
    tmp_path: Path, edit: str, instance: str, frontend: str
) -> None:
    could = []
    for side, members in zip(("old", "new"), EDITS[edit], strict=True):
        where = tmp_path / side
        where.mkdir()
        shown = "" if edit == "reference_member" else instance
        (where / "api.h").write_text(
            "template <class T> struct One { T v; };\n"
            f"template <class T> struct Two {{ {members} }};\n{shown}\nint anchor();\n"
        )
        build(where, "int anchor() { return 1; }")
        could.append(_made_of_nothing(where))
    lost = {
        symbol
        for symbol in compare(tmp_path, frontend=frontend).get(
            "inline_function_removed", ()
        )
        if symbol.replace(" ", "").endswith("Two()") or "Two<int>()" in symbol
    }
    assert bool(lost) == (could == [True, False]), lost
