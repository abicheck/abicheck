"""Members of the kinds a rule was not written with: arrays, unions, nullptr_t.

Each pair is one edit made to several member types. The compiler says whether
the old source still compiles and whether the layout moved, and both header
backends must grade the edit the same way.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_source_names_integration import build, report

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(not shutil.which("g++"), reason="needs g++"),
]

_FN = "int f(const R *r);"


def _judge(
    tmp_path: Path, old: str, new: str, client: str, frontend: str, lang: str = "c++"
) -> tuple[bool, str, set[str]]:
    """``(the old source still compiles, verdict, kinds)``."""
    std = "c11" if lang == "c" else "c++20"
    compiler, ext = ("gcc", "c") if lang == "c" else ("g++", "cpp")
    accepted = []
    for side, header in (("old", old), ("new", new)):
        where = tmp_path / side
        where.mkdir()
        (where / "api.h").write_text(f"#pragma once\n{header}\n{_FN}\n")
        if lang == "c":
            (where / "lib.c").write_text(
                '#include "api.h"\nint f(const R *r) { return r != 0; }\n'
            )
            subprocess.run(
                ["gcc", "-shared", "-fPIC", "-s", str(where / "lib.c")]
                + ["-o", str(where / "liba.so")],
                check=True,
            )
        else:
            build(where, "int f(const R *r) { return r != 0; }", "-std=c++20")
        source = where / f"client.{ext}"
        source.write_text(f'#include "api.h"\nvoid use(R *r) {{ {client} }}\n')
        done = subprocess.run(
            [compiler, f"-std={std}", "-w", "-fsyntax-only", str(source)],
            capture_output=True,
        )
        accepted.append(done.returncode == 0)
    assert accepted[0]
    found = report(tmp_path, frontend=frontend, std=std)
    return accepted[1], found["verdict"], {c["kind"] for c in found["changes"]}


#: A member that becomes const, and an assignment to it. C has no special
#: members whose loss would report the edit another way.
CONST_MEMBERS = {
    "scalar": ("int m;", "const int m;", "r->m = 1;"),
    "array": ("int m[2];", "const int m[2];", "r->m[0] = 1;"),
    "matrix": ("int m[2][3];", "const int m[2][3];", "r->m[1][2] = 1;"),
    "array_of_pointers": ("int *m[2];", "int *const m[2];", "r->m[0] = 0;"),
    "array_through_typedef": ("Pair m;", "const Pair m;", "r->m[0] = 1;"),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("member", CONST_MEMBERS)
def test_a_const_member_rejects_assignment_whatever_its_type(
    tmp_path: Path, member: str, frontend: str
) -> None:
    old, new, client = CONST_MEMBERS[member]
    text = "typedef int Pair[2]; typedef struct R {{ int a; {} int b; }} R;"
    accepted, verdict, kinds = _judge(
        tmp_path, text.format(old), text.format(new), client, frontend, "c"
    )
    assert not accepted
    assert verdict == "API_BREAK" and "field_became_const" in kinds


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_pointer_to_const_is_not_a_const_member(
    tmp_path: Path, frontend: str
) -> None:
    text = "typedef struct R {{ int a; {} m[2]; }} R;"
    _, _, kinds = _judge(
        tmp_path,
        text.format("int *"),
        text.format("const int *"),
        "r->m[0] = 0;",
        frontend,
        "c",
    )
    assert "field_became_const" not in kinds


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("key", ["struct", "union"])
@pytest.mark.parametrize(
    "type_", ["int", "decltype(nullptr)", "decltype(nullptr) *", "double"]
)
def test_a_renamed_member_is_a_rename_whatever_its_type(
    tmp_path: Path, type_: str, key: str, frontend: str
) -> None:
    text = f"{key} R {{{{ int a; {type_} {{}}; }}}};"
    accepted, verdict, kinds = _judge(
        tmp_path, text.format("m"), text.format("k"), "(void)r->m;", frontend
    )
    assert not accepted
    assert verdict == "API_BREAK" and "field_renamed" in kinds


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("key", ["struct", "union"])
@pytest.mark.parametrize(
    ("old", "new"),
    [("long", "long long"), ("char", "signed char"), ("char16_t", "unsigned short")],
)
def test_one_representation_is_one_layout_in_a_union_too(
    tmp_path: Path, old: str, new: str, key: str, frontend: str
) -> None:
    text = f"{key} R {{{{ int a; {{}} m; }}}};"
    accepted, verdict, kinds = _judge(
        tmp_path, text.format(old), text.format(new), f"{old} x = r->m;", frontend
    )
    assert accepted
    assert verdict == "COMPATIBLE_WITH_RISK", kinds
    assert "abi_equivalent_type_changed" in kinds


#: A class of an inline namespace that gains or loses its last function, the
#: implicit ones included, and whether the old source still compiles.
IN_INLINE_NAMESPACE = {
    "const_member": ("struct D { int a; };", "struct D { const int a; };", False),
    "definition_shown": ("struct D;", "struct D { int a; };", True),
    "function_added": (
        "struct D { const int a; };",
        "struct D { const int a; int b() const { return a; } };",
        True,
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", IN_INLINE_NAMESPACE)
def test_a_result_keeps_its_type_when_its_class_changes(
    tmp_path: Path, edit: str, frontend: str
) -> None:
    """CastXML reads ``v1`` off the mangled name of a member function. A class
    without one lost the namespace, and the result read as another class."""
    old, new, compiles = IN_INLINE_NAMESPACE[edit]
    around = "namespace ns {{ inline namespace v1 {{ {} D *g(); }} }}\nstruct R {{ int x; }};"
    client = "ns::D *d = ns::g();" + (
        "(*d).a = 1;" if edit == "const_member" else "(void)d;"
    )
    accepted, verdict, kinds = _judge(
        tmp_path, around.format(old), around.format(new), client, frontend
    )
    assert accepted is compiles
    assert "func_return_changed" not in kinds
    assert verdict == "API_BREAK" if not compiles else verdict != "BREAKING", kinds
