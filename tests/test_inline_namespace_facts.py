"""An inline namespace changes how a declaration is found, and nothing about it.

CastXML gives a member of ``n::v1`` the context ``n`` when ``v1`` is inline,
while clang and the linker keep ``v1``, so every fact joined by a scoped name
was lost there: calling conventions, callback aliases, exception
specifications, base classes. The oracle is the same header with ``v1`` as an
ordinary namespace: both must state the same facts.
"""

from __future__ import annotations

import dataclasses
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.model import AbiSnapshot
from tests.test_source_names_integration import build, compare

HEADER = """
template <class T> struct Pack { T item; };
using Alias = Pack<long double>;
namespace n { @ namespace v1 {
enum class Mode : unsigned char { on = 1 };
typedef int (*plain_cb)(Alias, int);
typedef float lanes __attribute__((vector_size(16)));
struct Base { Base() noexcept(sizeof(int) == 4); virtual ~Base(); virtual Base *get(); };
struct Rec : Base {
  explicit Rec(int) noexcept(sizeof(long) == 8);
  Rec *get() override;
  int (__attribute__((ms_abi)) *cb)(int);
  lanes wide;
  Mode mode;
  int shut() noexcept(sizeof(int) == 4);
  static int count;
};
extern int (__attribute__((ms_abi)) *hook)(int);
extern int lane[4] __attribute__((aligned(64)));
extern "C" { extern int clane[4] __attribute__((aligned(64))); }
int run(plain_cb cb, Mode m = Mode::on);
int deny(int) = delete;
template <class T, int N = 3> struct Grid { T cells[N]; };
} }
"""
SOURCE = """
namespace n { @ namespace v1 {
Base::Base() noexcept(sizeof(int) == 4) {} Base::~Base() {}
Base *Base::get() { return this; }
Rec::Rec(int) noexcept(sizeof(long) == 8) {} Rec *Rec::get() { return this; }
int Rec::shut() noexcept(sizeof(int) == 4) { return 0; } int Rec::count;
int (__attribute__((ms_abi)) *hook)(int);
int lane[4]; extern "C" { int clane[4]; }
int run(plain_cb, Mode) { return 0; }
} }
"""

#: What the two headers may state differently: where a declaration is.
_PLACE = {"entity_id", "source_location"}
#: The clang reader follows no name into an inline namespace and says so: the
#: fact is "not collected" there, never a wrong value. A default argument is
#: recorded as a hash of its tokens and their declarations.
_UNREAD = re.compile(
    r"type_identities_fact=(None|Fact\(.*?producer=\w+\))|default='expr:\w+'"
)
_CLANG_ONLY = {"cxx_direct_bases_fact"}


def _snapshot(where: Path, keyword: str, frontend: str) -> AbiSnapshot:
    from abicheck.dumper import dump

    where.mkdir()
    (where / "api.h").write_text(HEADER.replace("@", keyword))
    (where / "api.cpp").write_text('#include "api.h"\n' + SOURCE.replace("@", keyword))
    library = where / "libapi.so"
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-s", str(where / "api.cpp")]
        + ["-o", str(library)],
        check=True,
    )
    return dump(
        library,
        [where / "api.h"],
        version="1",
        compiler="c++",
        header_backend=frontend,
    )


def _facts(item: object, frontend: str) -> dict[str, str]:
    skipped = _PLACE | (_CLANG_ONLY if frontend == "clang" else set())
    facts = {
        field.name: re.sub(
            r"/(named|inline)/|n::(v1::)?", "", repr(getattr(item, field.name))
        )
        for field in dataclasses.fields(item)  # type: ignore[arg-type]
        if field.name not in skipped and "location" not in field.name
    }
    if frontend == "clang":
        return {name: _UNREAD.sub("", value) for name, value in facts.items()}
    return facts


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_an_inline_namespace_loses_no_fact(tmp_path: Path, frontend: str) -> None:
    named = _snapshot(tmp_path / "named", "", frontend).declarations
    inline = _snapshot(tmp_path / "inline", "inline", frontend).declarations
    lost = []
    for family in ("functions", "variables", "types", "enums"):
        one, other = (
            sorted(
                getattr(side, family), key=lambda d: (d.name, repr(_facts(d, frontend)))
            )
            for side in (named, inline)
        )
        assert [d.name for d in one] == [d.name for d in other]
        for left, right in zip(one, other, strict=True):
            before, after = _facts(left, frontend), _facts(right, frontend)
            lost += [
                (left.name, name, value, after[name])
                for name, value in before.items()
                if value != after[name]
            ]
    assert not lost, "\n".join(map(str, lost))


#: One edit of a template or a class, written in the namespace ``v1``.
EDITS = {
    "alias": (
        "template <class T> using Cell = T *;",
        "template <class T> using Cell = const T *;",
    ),
    "class_parameter": (
        "template <int N> struct Grid { int cells[N]; };",
        "template <class T> struct Grid { int cells[(int)sizeof(T)]; };",
    ),
    "function_pack": (
        "template <class T> int total(T v) { return (int)v; }",
        "template <class... T> int total(T... v) { return (int)sizeof...(v); }",
    ),
    "member_result": (
        "template <class T> struct Box { T get() const { return T(); } };",
        "template <class T> struct Box { long get() const { return 0; } };",
    ),
    "assignment": (
        "struct Cell { Cell(int v); int v; }; int read(Cell c);",
        "struct Cell { Cell(int v); Cell &operator=(const Cell &o); int v; };"
        " int read(Cell c);",
    ),
    "const_member_of_a_base": (
        "struct Base { int a; char m; }; struct Next : Base { int tail; };"
        " Next *make();",
        "struct Base { int a; const char m; }; struct Next : Base { int tail; };"
        " Next *make();",
    ),
    "destructor": (
        "struct Cell { Cell(int v); int v; }; Cell *make();",
        "struct Cell { Cell(int v); ~Cell(); int v; }; Cell *make();",
    ),
    "constructor_replaced": (
        "struct Cell { Cell(int v); int v; }; Cell *make();",
        "struct Cell { Cell(const char *v); int v; }; Cell *make();",
    ),
    "first_constructor": (
        "struct Cell { int v; }; Cell *make();",
        "struct Cell { Cell(int v); int v; }; Cell *make();",
    ),
    "list_constructor": (
        "struct List { List(int a, int b); }; int use(const List &l);",
        "struct List { List(int a, int b); List(long a, long b); };"
        " int use(const List &l);",
    ),
    "second_conversion": (
        "struct A { A(int v); }; struct B {}; bool operator==(A x, A y);",
        "struct A { A(int v); }; struct B { B(int v); }; bool operator==(A x, A y);"
        " bool operator==(B x, B y);",
    ),
}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", EDITS)
def test_an_edit_reads_the_same_in_an_inline_namespace(
    tmp_path: Path, edit: str, frontend: str
) -> None:
    """One edit has one set of findings, whichever way ``v1`` is declared."""
    found = []
    for keyword in ("", "inline"):
        root = tmp_path / (keyword or "named")
        for side, text in zip(("old", "new"), EDITS[edit], strict=True):
            where = root / side
            where.mkdir(parents=True)
            (where / "api.h").write_text(
                f"namespace n {{ {keyword} namespace v1 {{ {text} }} }}\nint anchor();\n"
            )
            build(where, "int anchor() { return 1; }")
        found.append(compare(root, frontend=frontend))
    # Whether an added operator is told as an overload depends on its spelling.
    plain, inline = (side.keys() - {"overload_added"} for side in found)
    assert plain
    assert plain == inline
