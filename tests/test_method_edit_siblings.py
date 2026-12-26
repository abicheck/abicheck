# SPDX-License-Identifier: Apache-2.0
"""Judge the frequent member-function edits against measured clients.

One class (or namespace-scope function) per edit, in several shapes: ordinary,
``const``, ``static``, nested, inline, a member of an explicitly instantiated
class template, and a free function. The oracle is the toolchain: a client
built against the old header runs with the new library, and the same source is
compiled against the new header. Both header backends must give a verdict in
the range those two outcomes allow.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import compute_verdict
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

_TYPES = """\
#include <cstddef>
namespace ns {
typedef int Num;
typedef int (*Fp)(int);
enum E { e0, e1 };
struct R { int a; };
struct Big { long x[4]; };
template <class A, class B = int, class C = A *> struct Box { A a; B b; };
struct Both { Box<int> a; Box<int, long> b; };
"""


class Edit(NamedTuple):
    """Old and new declarations, and a call: ``@`` is the function's name and
    ``$`` the way the client reaches it. A declaration is
    ``result @(parameters) { body }``."""

    old: str
    new: str
    call: str
    #: The verdict a compatible edit may reach: a risk names other clients.
    risk: bool = False
    #: Shapes that cannot hold the edit.
    without: str = ""


_GET = "int @(int v) { return v + 1; }"
_REF = "{ static R r; return r; }"
_PTR = "{ static R r; return &r; }"
EDITS = {
    # Added and removed.
    "added": Edit(_GET, f"{_GET} int @x(int v) {{ return v; }}", "$@(3)"),
    "private added": Edit(
        _GET, f"{_GET} private: int @x(int v) {{ return v; }}", "$@(3)", without="free"
    ),
    "private removed": Edit(
        f"{_GET} private: int @x(int v) {{ return v; }}", _GET, "$@(3)", without="free"
    ),
    "removed": Edit(f"{_GET} int @x(int v) {{ return v; }}", _GET, "$@(3) + $@x(4)"),
    "overload removed": Edit(
        f"{_GET} int @(R v) {{ return v.a; }}", _GET, "$@(3) + $@(ns::R())"
    ),
    # Overloads.
    "overload added": Edit(
        _GET, f"{_GET} int @(const char *v) {{ return v != 0; }}", "$@(3)", risk=True
    ),
    "overload with default": Edit(
        _GET, f"{_GET} int @(int v, int w = 1) {{ return v + w; }}", "$@(3)"
    ),
    "overload by reference with default": Edit(
        _GET, f"{_GET} int @(const int &v, int w = 1) {{ return v + w; }}", "$@(3)"
    ),
    "all-default overload": Edit(
        "int @() { return 1; }",
        "int @() { return 1; } int @(int w = 1) { return w; }",
        "$@()",
    ),
    "default makes overloads tie": Edit(
        f"{_GET} int @(int v, int w) {{ return v + w; }}",
        f"{_GET} int @(int v, int w = 1) {{ return v + w; }}",
        "$@(3)",
    ),
    "worse overload with default": Edit(
        "int @(char *v) { return v == 0; }",
        "int @(char *v) { return v == 0; }"
        " int @(const char *v, int w = 1) { return w; }",
        "$@((char *)0)",
        risk=True,
    ),
    "other overload with default": Edit(
        _GET, f"{_GET} int @(R v, int w = 1) {{ return w; }}", "$@(3)", risk=True
    ),
    # Parameters.
    "retyped": Edit(
        "int @(int *v) { return v == 0; }",
        "int @(long *v) { return v == 0; }",
        "$@((int *)0)",
    ),
    "param added": Edit(_GET, "int @(int v, int w) { return v + w; }", "$@(3)"),
    "param removed": Edit("int @(int v, int w) { return v + w; }", _GET, "$@(3, 4)"),
    "param const": Edit(_GET, "int @(const int v) { return v + 1; }", "$@(3)"),
    "pointer param const": Edit(
        "int @(char *v) { return v == 0; }",
        "int @(char *const v) { return v == 0; }",
        "$@((char *)0)",
    ),
    "array param": Edit(
        "int @(int v[4]) { return v == 0; }",
        "int @(int *v) { return v == 0; }",
        "$@((int *)0)",
    ),
    "default changed": Edit(
        "int @(int v = 2) { return v; }", "int @(int v = 5) { return v; }", "$@()"
    ),
    "default removed": Edit(
        "int @(int v = 2) { return v; }", "int @(int v) { return v; }", "$@()"
    ),
    "default respelled": Edit(
        "int @(int v = 16) { return v; }", "int @(int v = 0x10) { return v; }", "$@()"
    ),
    # Another spelling of the same type.
    "alias": Edit(_GET, "Num @(Num v) { return v + 1; }", "$@(3)"),
    "qualified name": Edit(
        "R @(R v) { return v; }", "ns::R @(ns::R v) { return v; }", "$@(ns::R()).a"
    ),
    "elaborated name": Edit(
        "int @(R *v) { return v == 0; }",
        "int @(struct R *v) { return v == 0; }",
        "$@((ns::R *)0)",
    ),
    "function pointer alias": Edit(
        "int @(Fp v) { return v == 0; }",
        "int @(int (*v)(int)) { return v == 0; }",
        "$@((ns::Fp)0)",
    ),
    "library alias": Edit(
        "unsigned long @(unsigned long v) { return v; }",
        "size_t @(std::size_t v) { return v; }",
        "$@(3)",
    ),
    "default template arguments": Edit(
        "Box<int> @(Box<int> v) { return v; }",
        "Box<int, int> @(Box<int, int, int *> v) { return v; }",
        "$@(ns::Box<int>()).a",
    ),
    "alias as template argument": Edit(
        "Box<int> @(const Box<int> &v) { return v; }",
        "Box<Num> @(const Box<Num> &v) { return v; }",
        "$@(ns::Box<int>()).a",
    ),
    "other template argument": Edit(
        "int @(Box<int> *v) { return v == 0; }",
        "int @(Box<int, long> *v) { return v == 0; }",
        "$@((ns::Box<int> *)0)",
    ),
    # Results.
    "reference to pointer": Edit(
        f"R &@(int v) {_REF}", f"R *@(int v) {_PTR}", "$@(3).a"
    ),
    "pointer to reference": Edit(
        f"const R *@(int v) {_PTR}", f"const R &@(int v) {_REF}", "$@(3)->a"
    ),
    "larger result": Edit(
        "R @(int v) { return R(); }",
        "Big @(int v) { return Big(); }",
        "$@(3).a",
        without="inline",
    ),
    "const scalar result": Edit(_GET, "const int @(int v) { return v + 1; }", "$@(3)"),
    # A client with pick(R &&) beside pick(const R &) sees it (test_result_const).
    "const dropped from result": Edit(
        "const R @(int v) { return R(); }",
        "R @(int v) { return R(); }",
        "$@(3).a",
        risk=True,
    ),
    "const added to result": Edit(
        "R @(int v) { return R(); }",
        "const R @(int v) { return R(); }",
        "static_cast<ns::R &&>($@(3)).a",
    ),
    "const behind result pointer": Edit(
        "char *@(int v) { return 0; }",
        "const char *@(int v) { return 0; }",
        "*$@(3) = 'a', 0",
    ),
}
#: The class around the members, the qualifiers of each and the client's path.
_SHAPES = {
    "plain": ("class {c} {{ public: {m} }};", "", "", "ns::{c}()."),
    "const": ("class {c} {{ public: {m} }};", "", " const", "ns::{c}()."),
    "static": ("class {c} {{ public: {m} }};", "static ", "", "ns::{c}::"),
    "nested": (
        "struct O{c} {{ class {c} {{ public: {m} }}; }};",
        "",
        "",
        "ns::O{c}::{c}().",
    ),
    "inline": ("class {c} {{ public: {m} }};", "", "", "ns::{c}()."),
    "template": (
        "template <class T> class {c} {{ public: {m} }};\n"
        "extern template class {c}<int>;",
        "",
        "",
        "ns::{c}<int>().",
    ),
    "free": ("{m}", "", "", "ns::"),
}
_DECLARATION = re.compile(r"\s*(private: )?([^@{}]*?@x?)\((.*?)\) (\{.*?\})(?= |$)")
_ORDER = ["NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK", "BREAKING"]
#: Facts about the whole file, not about one edit.
_FILE = {"soname_bump_recommended", "exported_not_public", "typedef_added"}


def _cases(shape: str) -> list[tuple[int, str]]:
    return [
        (at, name) for at, name in enumerate(EDITS) if shape not in EDITS[name].without
    ]


def _text(shape: str, at: int, members: str) -> tuple[str, str]:
    """The declarations of one edit's side, and the library's definitions."""
    wrapper, before, after, _ = _SHAPES[shape]
    owner = {"free": "", "nested": f"Oc{at}q::c{at}q::", "template": f"c{at}q<T>::"}
    head = "template <class T> " if shape == "template" else ""
    declared, defined = [], []
    for access, name, params, body in _DECLARATION.findall(members):
        name = name.replace("@", f"f{at}q").lstrip()
        if shape == "inline":
            declared.append(f"{access}{name}({params}) {body}")
            continue
        declared.append(f"{access}{before}{name}({params}){after};")
        result, _, leaf = re.sub(r"([&*])f", r"\1 f", name).rpartition(" ")
        bare = re.sub(r" = \w+", "", params)
        scope = owner.get(shape, f"c{at}q::")
        defined.append(f"{head}{result} {scope}{leaf}({bare}){after} {body}")
    if shape == "template":
        defined.append(f"template class c{at}q<int>;")
    return wrapper.format(c=f"c{at}q", m=" ".join(declared)), "\n".join(defined)


def _client(shape: str, at: int, edit: Edit) -> str:
    path = _SHAPES[shape][3].format(c=f"c{at}q")
    return edit.call.replace("$", path).replace("@", f"f{at}q")


def _compiles(root: Path, side: str, expression: str) -> bool:
    run = subprocess.run(
        ["g++", "-w", "-fsyntax-only", f"-I{root / side}", "-xc++", "-"],
        input=f'#include "api.h"\nint main() {{ return (int)({expression}); }}\n',
        text=True,
        capture_output=True,
    )
    return run.returncode == 0


class Family(NamedTuple):
    """Every edit of one shape, measured and compared."""

    root: Path
    #: Whether an old client still gives its old answer, by edit.
    keeps: dict[str, bool]
    #: Whether its source still compiles, by edit.
    accepts: dict[str, bool]


def _build(root: Path, shape: str) -> Family:
    cases = _cases(shape)
    for side in ("old", "new"):
        (root / side).mkdir()
        parts = [_text(shape, at, getattr(EDITS[name], side)) for at, name in cases]
        header = "\n".join(part[0] for part in parts)
        (root / side / "api.h").write_text(f"#pragma once\n{_TYPES}{header}\n}}\n")
        source = "\n".join(part[1] for part in parts)
        subprocess.run(
            ["g++", "-O0", "-w", "-shared", "-fPIC", f"-I{root / side}", "-xc++", "-"]
            + ["-o", root / side / "libx.so", "-Wl,-soname,libx.so"],
            input=f'#include "api.h"\nnamespace ns {{\n{source}\n}}\n'
            "int keep() { return 0; }\n",
            text=True,
            check=True,
        )
    calls = "\n".join(
        f"case {at}: return (int)({_client(shape, at, EDITS[name])}) & 63;"
        for at, name in cases
        if name != "const behind result pointer"  # writes through a null pointer
    )
    subprocess.run(
        ["g++", "-O0", "-w", f"-I{root / 'old'}", f"-L{root / 'old'}", "-xc++", "-"]
        + ["-lx", "-Wl,-z,lazy", "-o", root / "client"],
        input='#include "api.h"\n#include <cstdlib>\n'
        "int main(int, char **argv) {\nswitch (std::atoi(argv[1])) {\n"
        f"{calls}\n}}\nreturn 0; }}\n",
        text=True,
        check=True,
    )

    def answer(at: int, side: str) -> int:
        return subprocess.run(
            [root / "client", str(at)],
            env={"LD_LIBRARY_PATH": str(root / side)},
            capture_output=True,
        ).returncode

    return Family(
        root,
        {name: answer(at, "old") == answer(at, "new") for at, name in cases},
        {
            name: _compiles(root, "new", _client(shape, at, EDITS[name]))
            for at, name in cases
        },
    )


@pytest.fixture(scope="module")
def families(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Family]]:
    if not shutil.which("g++"):
        pytest.skip("needs g++")
    yield {shape: _build(tmp_path_factory.mktemp(shape), shape) for shape in _SHAPES}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("shape", _SHAPES)
def test_every_sibling_edit_is_judged_as_its_clients_measure(
    families: dict[str, Family], shape: str, backend: str
) -> None:
    if not shutil.which(backend) or not shutil.which("clang++"):
        pytest.skip(f"needs {backend}")
    family = families[shape]
    compiler = "clang++" if backend == "clang" else "g++"
    old, new = (
        run_dump(
            family.root / side / "libx.so",
            "elf",
            [family.root / side / "api.h"],
            version=side,
            lang="c++",
            lang_explicit=True,
            frontend=backend,
            compile=CompileContext(gcc_path=compiler, frontend=backend),
            public_headers=[family.root / side / "api.h"],
        )
        for side in ("old", "new")
    )
    found: dict[int, list] = {}
    for change in compare(old, new).changes:
        if change.kind.value in _FILE:
            continue
        text = f"{change.symbol} {change.old_value} {change.new_value} {change.description}"
        owners = {int(at) for at in re.findall(r"[cf](\d+)q", text)}
        assert len(owners) == 1, (change.kind, text)
        found.setdefault(owners.pop(), []).append(change)
    wrong = {}
    for at, name in _cases(shape):
        changes = found.get(at, [])
        verdict = compute_verdict(changes).value if changes else "NO_CHANGE"
        if not family.keeps[name]:
            allowed = ["BREAKING"]
        elif not family.accepts[name]:
            allowed = ["API_BREAK"]
        elif EDITS[name].call == "$@()":
            allowed = _ORDER[1:4] if name == "default changed" else _ORDER[:2]
        else:
            allowed = _ORDER[: 3 if EDITS[name].risk else 2]
        if verdict not in allowed:
            kinds = sorted(change.kind.value for change in changes)
            wrong[name] = (family.keeps[name], family.accepts[name], verdict, kinds)
    assert not wrong
