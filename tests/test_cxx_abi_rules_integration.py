"""C++ ABI rules a stripped library and its headers must answer for.

Each rule is run on several class shapes, and the compiler is the oracle: it
builds the probe against the old and the new header and prints the property
the rule is about. The checker is asked through the CLI, with both backends.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.checker_policy import API_BREAK_KINDS, BREAKING_KINDS
from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(
        not (shutil.which("g++") and shutil.which("clang++")),
        reason="needs g++/clang++",
    ),
]

FRONTENDS = ("castxml", "clang")


def _tree(root: Path, header: str, source: str = "") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "api.h").write_text(
        f"#pragma once\n#include <cstddef>\nint anchor();\n{header}\n"
    )
    (root / "lib.cpp").write_text(
        f'#include "api.h"\nint anchor() {{ return 1; }}\n{source}\n'
    )
    library = root / "liba.so"
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-s"]
        + [str(root / "lib.cpp"), "-o", str(library)],
        check=True,
        capture_output=True,
    )
    return library


def _probe(root: Path, program: str) -> str:
    """What *program* prints when built against the header in *root*."""
    source = root / "probe.cpp"
    source.write_text(program)
    subprocess.run(
        ["g++", "-std=c++17", "-w", str(source), str(root / "liba.so")]
        + [f"-Wl,-rpath,{root}", "-o", str(root / "probe")],
        check=True,
        capture_output=True,
    )
    return subprocess.run(
        [str(root / "probe")], check=True, capture_output=True, text=True
    ).stdout


def _compare(root: Path, frontend: str) -> tuple[str, dict[str, set[str]]]:
    config = root / "abicheck.yml"
    config.write_text(f"compile:\n  std: c++17\n  frontend: {frontend}\n")
    done = subprocess.run(
        abicheck_command("compare")
        + [str(root / side / "liba.so") for side in ("old", "new")]
        + [f"-Hold={root / 'old/api.h'}", f"-Hnew={root / 'new/api.h'}"]
        + ["--config", str(config), "-o", "json=-"],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert done.stdout.startswith("{"), done.stderr
    report = json.loads(done.stdout)
    found: dict[str, set[str]] = {}
    for change in report["changes"]:
        found.setdefault(change["kind"], set()).add(change["symbol"])
    return report["verdict"], found


# -- array cookies (Itanium C++ ABI 2.7) ------------------------------------

_PLAIN = "static void operator delete[](void *p) { ::operator delete[](p); }"
_SIZED = (
    "static void operator delete[](void *p, std::size_t) { ::operator delete[](p); }"
)
_COOKIE_PROBE = """#include "api.h"
#include <cstdio>
#include <cstdlib>
static std::size_t asked;
void *operator new[](std::size_t n) { asked = n; return std::malloc(n); }
int main() { new S[4]; std::printf("%d", asked != 4 * sizeof(S)); }
"""


class Cookie(NamedTuple):
    old: str
    new: str


_COOKIES = {
    "plain_to_sized": Cookie(_PLAIN, _SIZED),
    "sized_to_plain": Cookie(_SIZED, _PLAIN),
    "none_to_sized": Cookie("", _SIZED),
    "sized_to_none": Cookie(_SIZED, ""),
    "with_a_base": Cookie(": B @" + _PLAIN, ": B @" + _SIZED),
    "none_to_plain": Cookie("", _PLAIN),
    "sized_body_only": Cookie(_SIZED, _SIZED.replace("(p); }", "(p); (void)0; }")),
    "cookie_already_there": Cookie(f"~S() {{}} {_PLAIN}", f"~S() {{}} {_SIZED}"),
}


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("name", _COOKIES)
def test_array_cookie_follows_the_allocation_size(
    tmp_path: Path, name: str, frontend: str
) -> None:
    sides = {}
    for side, members in zip(("old", "new"), _COOKIES[name], strict=True):
        base, _, own = members.rpartition("@")
        header = f"struct B {{ int b; }};\nstruct S {base} {{ int v; {own} }};"
        _tree(tmp_path / side, header + "\nS *make(int);")
        sides[side] = _probe(tmp_path / side, _COOKIE_PROBE)

    verdict, found = _compare(tmp_path, frontend)

    if sides["old"] != sides["new"]:
        assert found.get("array_cookie_changed") == {"S"}
        assert verdict == "BREAKING"
    else:
        assert "array_cookie_changed" not in found


# -- destructor exception specifications ([except.spec]/8) ------------------

_THROWS_PROBE = """#include "api.h"
#include <cstdio>
#include <type_traits>
int main() { std::printf("%d", std::is_nothrow_destructible<S>::value); }
"""

_DESTRUCTORS = {
    "throwing": ("~S();", "~S() noexcept(false);"),
    "no_longer_throwing": ("~S() noexcept(false);", "~S();"),
    "spelled_out": ("~S();", "~S() noexcept;"),
    "spelled_true": ("~S() noexcept(true);", "~S();"),
    "virtual_throwing": ("virtual ~S();", "virtual ~S() noexcept(false);"),
}


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("name", _DESTRUCTORS)
def test_destructor_noexcept_follows_the_trait(
    tmp_path: Path, name: str, frontend: str
) -> None:
    traits = []
    for side, declared in zip(("old", "new"), _DESTRUCTORS[name], strict=True):
        body = "S::~S() noexcept(false) {}" if "false" in declared else "S::~S() {}"
        _tree(tmp_path / side, f"struct S {{ int v; {declared} }};", body)
        traits.append(_probe(tmp_path / side, _THROWS_PROBE))

    _, found = _compare(tmp_path, frontend)

    assert ("func_noexcept_removed" in found) is (traits == ["1", "0"])
    assert ("func_noexcept_added" in found) is (traits == ["0", "1"])


# -- variables only the headers define --------------------------------------

_VARIABLES = {
    "inline": "inline int limit = 3;",
    "constexpr": "constexpr int limit = 3;",
    "static_const": "static const int limit = 3;",
    "template": "template <class T> constexpr int limit = 1;",
}


@pytest.mark.parametrize("name", [*_VARIABLES, "exported"])
def test_removed_variable_breaks_binaries_only_if_it_was_exported(
    tmp_path: Path, name: str
) -> None:
    old = _VARIABLES.get(name, "extern int limit;")
    library = _tree(
        tmp_path / "old", old, "" if name in _VARIABLES else "int limit = 3;"
    )
    _tree(tmp_path / "new", "")
    exported = "limit" in subprocess.run(
        ["nm", "-D", "--defined-only", str(library)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.replace("_", " ")

    verdict, found = _compare(tmp_path, "castxml")

    assert "var_removed" in found
    assert exported is (name == "exported")
    assert verdict == ("BREAKING" if exported else "API_BREAK")


# -- special members and virtual destructors --------------------------------

_PART = "struct Part { Part(); Part(const Part &); Part(Part &&); ~Part(); };\n"
_ONLY = "struct Part { Part(); Part(Part &&); ~Part(); };\n"
_BASE = "struct Base { virtual ~Base(); virtual int f(); };\n"
_BASE_BODY = "Base::~Base() {}\nint Base::f() { return 1; }\n"

_COPY = "void c() { S a; S b(a); }"
_MOVE = "void c() { S a; S b(static_cast<S &&>(a)); }"
_PART_BODY = "Part::Part() {}\nPart::Part(Part &&) {}\nPart::~Part() {}\n"
_COPY_BODY = "Part::Part(const Part &) {}\n"


class Members(NamedTuple):
    old: str
    new: str
    client: str
    source: str = ""


#: The client compiles against ``old``; it must keep compiling against ``new``
#: exactly when the checker sees no source break.
_MEMBERS = {
    "move_served_by_copy": Members(
        _PART + "struct S { Part p; };",
        _PART + "struct S { ~S() {} Part p; };",
        _MOVE,
        _PART_BODY + _COPY_BODY,
    ),
    "move_only_member": Members(
        _ONLY + "struct S { Part p; };",
        _ONLY + "struct S { ~S() {} Part p; };",
        _MOVE,
        _PART_BODY,
    ),
    "copy_became_private": Members(
        "class S { int v; public: S() {} };",
        "class S { int v; S(const S &); public: S() {} };",
        _COPY,
    ),
    "copy_deleted_by_member": Members(
        _PART + "struct S { Part p; };",
        _PART.replace("Part(const Part &);", "Part(const Part &) = delete;")
        + "struct S { Part p; };",
        _COPY,
        _PART_BODY,
    ),
    "copy_declared": Members(
        # No aggregate on either side: only the copy changes.
        _PART + "struct S { Part p; S() {} };",
        _PART + "struct S { Part p; S() {} S(const S &o) : p(o.p) {} };",
        _COPY,
        _PART_BODY + _COPY_BODY,
    ),
    "destructor_declared": Members(
        _PART + "struct S { Part p; };",
        _PART + "struct S { Part p; ~S() {} };",
        "void c(S *s) { s->~S(); }",
        _PART_BODY + _COPY_BODY,
    ),
    "template_destructor_declared": Members(
        _PART + "template <class T> struct V { Part p; T a; }; struct S { V<int> v; };",
        _PART
        + "template <class T> struct V { Part p; T a; ~V() {} };"
        + " struct S { V<int> v; };",
        "void c(S *s) { s->v.~V(); }",
        _PART_BODY + _COPY_BODY,
    ),
    "default_suppressed": Members(
        "struct S { int v; };", "struct S { int v; S(int); };", "void c() { S a; }"
    ),
    # ``= 0`` because ``S a = {};`` gave zero before.
    "default_still_declared": Members(
        "struct S { int v; };", "struct S { int v; S(int = 0); };", "void c() { S a; }"
    ),
    "default_was_never_there": Members(
        "struct S { int &v; };",
        "struct S { int &v; S(int &); };",
        "int c(S &s) { return s.v; }",
    ),
    "assignment_lost_to_const_member": Members(
        "struct S { int v; };",
        "struct S { const int v = 1; };",
        "void c(S &a, S &b) { a = b; }",
    ),
    "destructor_deleted_by_member": Members(
        "struct Q { int v; };\nstruct S { Q q; };",
        "struct Q { int v; ~Q() = delete; };\nstruct S { Q q; };",
        "void c(S *s) { s->~S(); }",
    ),
    # A spelled member goes and the implicit one takes its place.
    "spelled_destructor_dropped": Members(
        "struct S { int v; ~S() {} };", "struct S { int v; };", "void c() { S a; }"
    ),
    "spelled_members_dropped": Members(
        _PART + "struct S { Part p; S() {} S(const S &o) : p(o.p) {} ~S() {} };",
        _PART + "struct S { Part p; };",
        "void c() { S a; S b(a); }",
        _PART_BODY + _COPY_BODY,
    ),
    "defaulted_constructor_dropped": Members(
        _PART + "struct S { Part p; S() = default; };",
        _PART + "struct S { Part p; };",
        "void c() { S a; }",
        _PART_BODY + _COPY_BODY,
    ),
    "spelled_constructor_dropped_from_reference_holder": Members(
        "int g(); struct S { static int z; int &v; S() : v(z) {} };",
        "int g(); struct S { static int z; int &v; };",
        "void c() { S a; }",
        "int S::z = 0;",
    ),
    "spelled_copy_dropped_beside_unique_part": Members(
        _PART.replace("Part(const Part &);", "Part(const Part &) = delete;")
        + "struct S { Part p; S(); S(const S &) : p() {} };",
        _PART.replace("Part(const Part &);", "Part(const Part &) = delete;")
        + "struct S { Part p; S(); };",
        _COPY,
        _PART_BODY + "S::S() {}\n",
    ),
    # The header starts to use what it always had.
    "constructor_used_by_the_header": Members(
        "struct S { int v; };",
        "struct S { int v; };\ninline int first() { S s = S(); return s.v; }",
        "void c() { S a; }",
    ),
    "destructor_used_by_the_header": Members(
        _PART + "struct S { Part p; };\ninline void drop(S *s) { delete s; }",
        _PART + "struct S { Part p; };\ninline void drop(S *) {}",
        "void c(S *s) { s->~S(); }",
        _PART_BODY + _COPY_BODY,
    ),
    "move_restored": Members(
        _PART + "struct S { ~S() {} Part p; };",
        _PART + "struct S { Part p; };",
        _MOVE,
        _PART_BODY + _COPY_BODY,
    ),
    "class_entered_inline_namespace": Members(
        "namespace m { struct S { int v; }; }",
        "namespace m { inline namespace v1 { struct S { int v; }; } }",
        "void c(m::S &a, m::S &b) { m::S x(a); a = b; }",
    ),
}


def _gating(found: dict[str, set[str]]) -> set[str]:
    """The kinds of *found* that are a break wherever they are reported."""
    breaking = {kind.value for kind in BREAKING_KINDS | API_BREAK_KINDS}
    return breaking & found.keys()


@pytest.mark.parametrize("frontend", [*FRONTENDS, "hybrid"])
@pytest.mark.parametrize("name", _MEMBERS)
def test_lost_special_member_is_a_break_only_if_the_client_fails(
    tmp_path: Path, name: str, frontend: str
) -> None:
    case = _MEMBERS[name]
    compiles = []
    for side, header in (("old", case.old), ("new", case.new)):
        _tree(tmp_path / side, header, case.source if side == "old" else "")
        client = tmp_path / side / "client.cpp"
        client.write_text(f'#include "api.h"\n{case.client}\n')
        compiles.append(
            subprocess.run(
                ["g++", "-std=c++17", "-fsyntax-only", str(client)],
                check=False,
                capture_output=True,
            ).returncode
            == 0
        )
    # A constructor also ends member-wise initialization, with a finding of its own.
    aggregate = [
        subprocess.run(
            ["g++", "-std=c++17", "-fsyntax-only", "-x", "c++", "-"],
            input=f'#include "{tmp_path / side / "api.h"}"\n#include <type_traits>\n'
            "static_assert(std::is_aggregate_v<S>);\n",
            check=False,
            capture_output=True,
            text=True,
        ).returncode
        == 0
        for side in ("old", "new")
    ]
    # The library is the same on both sides; only what the header offers moves.
    shutil.copy(tmp_path / "old/liba.so", tmp_path / "new/liba.so")

    verdict, found = _compare(tmp_path, frontend)

    assert compiles[0]
    loses_members = aggregate == [True, False] and compiles[1]
    if loses_members:
        assert found.pop("aggregate_initialization_lost") == {"S"}
        assert verdict == "API_BREAK"
        assert not _gating(found), found
    else:
        assert (verdict in {"API_BREAK", "BREAKING"}) is not compiles[1]


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_declared_override_of_a_virtual_destructor_adds_no_slot(
    tmp_path: Path, frontend: str
) -> None:
    derived = "struct S : Base {{ {} int f() override; }};"
    body = _BASE_BODY + "int S::f() { return 2; }\n"
    _tree(tmp_path / "old", _BASE + derived.format(""), body)
    _tree(
        tmp_path / "new", _BASE + derived.format("~S() override;"), body + "S::~S() {}"
    )

    verdict, found = _compare(tmp_path, frontend)

    assert "virtual_method_added" not in found
    assert "type_vtable_changed" not in found
    assert verdict == "COMPATIBLE"


# -- classes whose copies are all deleted (Itanium C++ ABI 1.1) --------------

_COPIES = {
    "all_deleted": "V(const V &) = delete;",
    "move_kept": "V(const V &) = delete; V(V &&) = default;",
    "still_defaulted": "V(const V &) = default; V(V &&) = default;",
}


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("name", _COPIES)
def test_deleting_every_copy_changes_how_a_class_is_returned(
    tmp_path: Path, name: str, frontend: str
) -> None:
    """An old client runs against the new library: does it still read 7?"""
    body = "V g() { return V(); }"
    for side, copies in (("old", "V(const V &) = default;"), ("new", _COPIES[name])):
        header = f"struct V {{ V() = default; {copies} int a = 7; }};\nV g();"
        _tree(tmp_path / side, header, body)
    client = '#include "api.h"\nint main() { return g().a == 7 ? 0 : 1; }\n'
    assert _probe(tmp_path / "old", client) == ""
    shutil.copy(tmp_path / "new/liba.so", tmp_path / "old/liba.so.new")
    saved = tmp_path / "old/liba.so.old"
    (tmp_path / "old/liba.so").rename(saved)
    (tmp_path / "old/liba.so.new").rename(tmp_path / "old/liba.so")
    status = subprocess.run([str(tmp_path / "old/probe")], check=False).returncode
    saved.replace(tmp_path / "old/liba.so")

    verdict, _ = _compare(tmp_path, frontend)

    assert (status != 0) is (name == "all_deleted")
    assert (verdict == "BREAKING") is (status != 0)
