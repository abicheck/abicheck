# SPDX-License-Identifier: Apache-2.0
"""A public body written in a header is compared without any source evidence.

The oracle is the compiler: the same client is compiled against both headers,
and its machine code tells whether it holds another body.
"""

from __future__ import annotations

import dataclasses
import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.buildsource.header_bodies import collect_function_bodies
from abicheck.cli import main
from abicheck.compare.header_body_change import header_body_change_findings
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.graph_facts import CONF_HIGH, GraphNode
from abicheck.model.source_graph import SourceGraphSummary
from abicheck.model.source_graph_coverage import (
    HEADER_BODY_HASH_ATTR,
    changed_header_bodies,
    joined_header_bodies,
    same_header_body,
)

_BODY = ChangeKind.INLINE_BODY_CHANGED

#: name -> (old header, new header, client expression). What stands before a form
#: feed is in a header the public one includes.
_EDITS: dict[str, tuple[str, str, str]] = {
    "literal": (
        "inline int f(int v) { return v * 2; }",
        "inline int f(int v) { return v * 4; }",
        "f(n)",
    ),
    "statement": (
        "inline int f(int v) { if (v < 0) return 0; return v; }",
        "inline int f(int v) { if (v < 1) return 0; return v + 5; }",
        "f(n)",
    ),
    "static_c_style": (
        "static inline int f(int v) { return v | 1; }",
        "static inline int f(int v) { return v | 2; }",
        "f(n)",
    ),
    "static_in_a_namespace": (
        "namespace n { static inline int f(int v) { return v | 1; } }",
        "namespace n { static inline int f(int v) { return v | 2; } }",
        "::n::f(n)",
    ),
    "member": (
        "struct S { int a; int get() const { return a + 1; } };",
        "struct S { int a; int get() const { return a + 2; } };",
        "S{n}.get()",
    ),
    "constexpr": (
        "constexpr int f(int v) { return v ^ 3; }",
        "constexpr int f(int v) { return v ^ 5; }",
        "f(n)",
    ),
    "written_initializer": (
        "struct S { int a; explicit S(int v) : a(v + 1) {} };",
        "struct S { int a; explicit S(int v) : a(v + 2) {} };",
        "S(n).a",
    ),
    "other_member": (
        "struct S { int a, b; int get() const { return a; } };",
        "struct S { int a, b; int get() const { return b; } };",
        "S{n, 7}.get()",
    ),
    "local_renamed": (
        "inline int f(int v) { int x = v * 3; return x; }",
        "inline int f(int value) { int out = value * 3; return out; }",
        "f(n)",
    ),
    "member_renamed": (
        "class S { int a = 4; public: int get(int v) const { return a * v; } };",
        "class S { int a_ = 4; public: int get(int v) const { return a_ * v; } };",
        "S{}.get(n)",
    ),
    "type_named": (
        "inline int f(int v) { long w = v; return (int)(w * w); }",
        "typedef long wide; inline int f(int v) { wide w = v; return (int)(w * w); }",
        "f(n)",
    ),
    "position_moved": (
        "int g(int, const char *);\\n"
        "inline int f(int v) { return v + (g(__LINE__, __FILE__), 1); }",
        "int g(int, const char *);\\nint h(int);\\n\\n\\n"
        "inline int f(int v) { return v + (g(__LINE__, __FILE__), 1); }",
        "n",
    ),
    "commuted": (
        "inline int f(int v) { return v + 9; }",
        "inline int f(int v) { return 9 + v; }",
        "f(n)",
    ),
    "private_helper": (
        "namespace detail { inline int h(int v) { return v + 1; } }\\finline int f(int v) { return detail::h(v); }",
        "namespace detail { inline int h(int v) { return v + 2; } }\\finline int f(int v) { return detail::h(v); }",
        "f(n)",
    ),
    "private_helper_renamed_local": (
        "namespace detail { inline int h(int v) { int a = v; return a * 3; } }\\finline int f(int v) { return detail::h(v); }",
        "namespace detail { inline int h(int v) { int b = v; return b * 3; } }\\finline int f(int v) { return detail::h(v); }",
        "f(n)",
    ),
    "private_template": (
        "namespace detail { template <class T> T h(T v) { return v + 1; } }\\finline int f(int v) { return detail::h(v); }",
        "namespace detail { template <class T> T h(T v) { return v + 2; } }\\finline int f(int v) { return detail::h(v); }",
        "f(n)",
    ),
    "private_constructor": (
        "namespace detail { struct H { int x; H(int v) : x(v + 1) {} }; }\\finline int f(int v) { detail::H h(v); return h.x; }",
        "namespace detail { struct H { int x; H(int v) : x(v + 2) {} }; }\\finline int f(int v) { detail::H h(v); return h.x; }",
        "f(n)",
    ),
    "private_destructor": (
        "int g(int); namespace detail { struct H { ~H() { g(1); } }; }\\finline int f(int v) { detail::H h; return v; }",
        "int g(int); namespace detail { struct H { ~H() { g(2); } }; }\\finline int f(int v) { detail::H h; return v; }",
        "f(n)",
    ),
    "constructor_two_calls_away": (
        "namespace detail { struct I { int x; I(int v) : x(v + 1) {} }; struct H { I i; H(int v) : i(v) {} }; inline int g(int v) { H h(v); return h.i.x; } }\\finline int f(int v) { return detail::g(v); }",
        "namespace detail { struct I { int x; I(int v) : x(v + 2) {} }; struct H { I i; H(int v) : i(v) {} }; inline int g(int v) { H h(v); return h.i.x; } }\\finline int f(int v) { return detail::g(v); }",
        "f(n)",
    ),
    "private_helper_returns_less": (
        "namespace detail { inline int h(int v) { return v; } }\\finline int f(int v) { return detail::h(v); }",
        "namespace detail { inline signed char h(int v) { return v; } }\\finline int f(int v) { return detail::h(v); }",
        "f(n)",
    ),
    "lambda_returns_less": (
        "inline int f(int v) { return [=]() -> int { return v; }(); }",
        "inline int f(int v) { return [=]() -> signed char { return v; }(); }",
        "f(n)",
    ),
    "private_variable": (
        "namespace detail { static int start = 1; }\\finline int f(int v) { return v + detail::start; }",
        "namespace detail { static int start = 2; }\\finline int f(int v) { return v + detail::start; }",
        "f(n)",
    ),
    "unused_private_helper": (
        "namespace detail { inline int u(int v) { return v + 1; } inline int h(int v) { return v + 7; } }\\finline int f(int v) { return detail::h(v); }",
        "namespace detail { inline int u(int v) { return v + 2; } inline int h(int v) { return v + 7; } }\\finline int f(int v) { return detail::h(v); }",
        "f(n)",
    ),
    "private_constant": (
        "class S { static constexpr int K = 2; public: int get(int v) const { return v * K; } };",
        "class S { static constexpr int K = 3; public: int get(int v) const { return v * K; } };",
        "S().get(n)",
    ),
    "private_enumerator": (
        "class S { enum { Z = 4, K }; public: int get(int v) const { return v * K; } };",
        "class S { enum { Z = 5, K }; public: int get(int v) const { return v * K; } };",
        "S().get(n)",
    ),
    "unread_private_constant": (
        "class S { static constexpr int K = 2, U = 1; public: int get(int v) const { return v * K; } };",
        "class S { static constexpr int K = 2, U = 9; public: int get(int v) const { return v * K; } };",
        "S().get(n)",
    ),
    "private_template_constructor": (
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v + 1) {} }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v + 2) {} }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "f(n)",
    ),
    "private_template_destructor": (
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v) {} ~H() { __builtin_trap(); } }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v) {} ~H() { __builtin_abort(); } }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "f(n)",
    ),
    "unread_private_template_constructor": (
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v) {} H(T, T b) : x(b) {} }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "namespace detail { template <class T> struct H { T x; H(T v) : x(v) {} H(T, T b) : x(b + 1) {} }; }\\f"
        "inline int f(int v) { detail::H<int> h(v); return h.x; }",
        "f(n)",
    ),
    "static_overload": (
        "static inline int f(int v) { return v + 1; } "
        "static inline int f(double) { return 9; }",
        "static inline int f(int v) { return v + 2; } "
        "static inline int f(double) { return 9; }",
        "f(n)",
    ),
    "static_overload_in_a_scope": (
        "namespace n { struct Q {}; inline namespace v { "
        "static inline int f(const Q &) { return 1; } "
        "static inline int f(unsigned long) { return 9; } } }",
        "namespace n { struct Q {}; inline namespace v { "
        "static inline int f(const Q &) { return 2; } "
        "static inline int f(unsigned long) { return 9; } } }",
        "f(n::Q())",
    ),
    "static_overload_added": (
        "namespace z {} static inline int f(int v) { return v + 1; }",
        "namespace z {} static inline int f(int v) { return v + 1; } "
        "static inline int f(double) { return 9; }",
        "f(n)",
    ),
}


def _write(root: Path, text: str) -> None:
    detail, _, body = text.rpartition("\f")
    root.mkdir()
    (root / "detail.h").write_text(f"#pragma once\n{detail}\n")
    include = '#include "detail.h"\n' if detail else ""
    (root / "api.h").write_text(f"#pragma once\n{include}{body}\nint api(void);\n")


def _assembly(root: Path, use: str) -> str:
    text = subprocess.run(
        ["g++", "-std=c++17", "-O2", "-g0", "-S", "-xc++", "-", "-o", "-"],
        cwd=root,
        input=f'#include "api.h"\nint client(int n) {{ return {use}; }}\n',
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    # The number of a label counts the functions before it.
    return re.sub(r"\.LF([BE])\d+", r".LF\1", text)


def _report(tmp_path: Path, backend: str, old: str, new: str) -> tuple[str, set[str]]:
    """The verdict and the kinds `abicheck compare` reports for two headers."""
    if not shutil.which(backend) or not shutil.which("clang"):
        pytest.skip("missing native frontend")
    operands: list[object] = []
    headers: list[object] = []
    for side, body in (("old", old), ("new", new)):
        root = tmp_path / side
        _write(root, body)
        subprocess.run(
            ["g++", "-g0", "-s", "-shared", "-fPIC", "-xc++", "-"]
            + ["-o", root / "libapi.so"],
            input="int api(void) { return 1; }",
            text=True,
            check=True,
        )
        operands.append(root / "libapi.so")
        headers += ["-H", f"{side}={root / 'api.h'}"]
    out = tmp_path / "report.json"
    args = ["compare", *operands, *headers, "--set", f"compile.frontend={backend}"]
    result = CliRunner().invoke(main, [str(a) for a in [*args, "-o", f"json={out}"]])
    assert out.exists(), result.output
    report = json.loads(out.read_text())
    return report["verdict"], {c["kind"] for c in report["changes"]}


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("name", sorted(_EDITS))
def test_a_finding_needs_another_compiled_body(
    tmp_path: Path, backend: str, name: str
) -> None:
    old, new, use = (
        part.replace("\\n", "\n").replace("\\f", "\f") for part in _EDITS[name]
    )
    verdict, kinds = _report(tmp_path, backend, old, new)
    changed = _assembly(tmp_path / "old", use) != _assembly(tmp_path / "new", use)
    assert (_BODY.value in kinds) is changed, kinds
    if changed:
        assert verdict == "COMPATIBLE_WITH_RISK"


_CLASS = "struct B { int b; }; struct D : B { int d; D(int = 0); D(const D &); }; "

#: What stands before the function, its body, and the return types it compiles with.
_RETURNS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "value": ("", "return v;", ("int", "long", "short", "bool", "double", "unsigned")),
    "literal": ("", "return 0;", ("int", "char", "int *", "float")),
    "braced": ("", "return {v};", ("int", "long", "const int")),
    "each_branch": ("", "if (v) return 1; return v;", ("int", "long")),
    "conditional": ("", "return v ? 1 : 2;", ("int", "long")),
    "function": ("int g(int);", "return g;", ("int (*)(int)", "int (&)(int)", "bool")),
    "array": ("extern int a[3];", "return a;", ("int *", "int (&)[3]", "const int *")),
    "variable": ("extern int a;", "return a;", ("int", "int &", "const int &")),
    "object": (_CLASS + "extern D d;", "return d;", ("D", "D &", "const D &", "B")),
    "converting": (_CLASS, "return v;", ("int", "D")),
    "own_pointer": (_CLASS + "extern D *d;", "return d;", ("D *", "B *", "void *")),
}


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("clang++"), reason="requires Clang")
@pytest.mark.parametrize("name", sorted(_RETURNS))
def test_a_changed_return_type_does_not_change_the_body(
    tmp_path: Path, name: str
) -> None:
    """The oracle is the text: one body has one fingerprint for every return type,
    and another body has another."""
    before, body, types = _RETURNS[name]

    def fingerprint(type_: str, body: str) -> str:
        source = tmp_path / "api.h"
        source.write_text(
            f"{before}\nusing R = {type_};\ninline R f(int v) {{ {body} }}\n"
        )
        dump = subprocess.run(
            [
                "clang++",
                "--target=x86_64-linux-gnu",
                "-std=c++17",
                "-fsyntax-only",
                "-xc++",
                "-Xclang",
            ]
            + ["-ast-dump=json", source],
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        return collect_function_bodies(json.loads(dump))["_Z1fi"]

    prints = [fingerprint(type_, body) for type_ in types]
    assert all(same_header_body(prints[0], other) for other in prints[1:]), prints
    for type_, same in zip(types, prints, strict=True):
        assert not same_header_body(same, fingerprint(type_, f"++v; {body}"))


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
@pytest.mark.parametrize("edited", [False, True])
def test_a_changed_return_type_is_reported_apart_from_the_body(
    tmp_path: Path, edited: bool
) -> None:
    new = "return v + 1;" if edited else "return v;"
    _, kinds = _report(
        tmp_path,
        "clang",
        "inline int f(int v) { return v; }",
        f"inline long f(int v) {{ {new} }}",
    )
    assert "func_return_changed" in kinds
    assert (_BODY.value in kinds) is edited


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF")
def test_an_assert_that_moved_is_no_change(tmp_path: Path) -> None:
    body = "inline int f(int v) { assert(v > 0); return v; }"
    report = _report(
        tmp_path,
        "clang",
        f"#include <cassert>\n{body}",
        f"#include <cassert>\n\n\n{body}",
    )
    assert report == ("NO_CHANGE", set())


def _function(name: str, value: str, **extra: object) -> dict[str, object]:
    literal = {"kind": "IntegerLiteral", "type": {"qualType": "int"}, "value": value}
    body = {
        "kind": "CompoundStmt",
        "inner": [{"kind": "ReturnStmt", "inner": [literal]}],
    }
    return {
        "kind": "FunctionDecl",
        "name": name,
        "mangledName": f"_Z1{name}v",
        "type": {"qualType": "int ()"},
        "loc": {"file": "/w/api.h"},
        "inner": [body],
        **extra,
    }


def _unit(*nodes: dict[str, object]) -> dict[str, object]:
    return {"kind": "TranslationUnitDecl", "inner": list(nodes)}


@pytest.mark.parametrize(
    "node",
    [
        _function("f", "1", loc={"file": "/usr/include/c++/13/vector"}),
        _function("f", "1", isImplicit=True),
        _function("f", "1", explicitlyDefaulted="default"),
    ],
)
def test_a_body_nobody_wrote_here_is_seen_and_not_compared(
    node: dict[str, object],
) -> None:
    assert collect_function_bodies(_unit(node)) == {"_Z1fv": ""}


def test_a_template_body_is_marked_as_a_helper() -> None:
    template = {"kind": "FunctionTemplateDecl", "inner": [_function("f", "1")]}
    plain = collect_function_bodies(_unit(_function("f", "1")))
    assert collect_function_bodies(_unit(template)) == {"_Z1fv": f"~{plain['_Z1fv']}"}


def test_a_body_written_twice_keeps_its_fingerprint() -> None:
    written = _function("f", "1")
    found = collect_function_bodies(
        _unit(written, _function("f", "2", isImplicit=True))
    )
    assert found == collect_function_bodies(_unit(written))
    assert found["_Z1fv"]


def test_two_fingerprints_match_on_either_part() -> None:
    assert same_header_body("a:b", "a:c") and same_header_body("a:b", "d:b")
    assert not same_header_body("a:b", "b:a")


def test_of_several_functions_the_shared_ones_are_compared() -> None:
    before = joined_header_bodies({"_ZL1fi": "a:b", "_ZL1fd": "c:d"})
    after = joined_header_bodies({"_ZL1fi": "x:y", "_ZL1fc": "e:f", "_ZL1fd": "c:z"})
    assert changed_header_bodies(before, after) == ["_ZL1fi"]
    assert same_header_body(before, joined_header_bodies({"_ZL1fc": "e:f"}))


def _graph(print_: str, visibility: str = "public_header") -> SourceGraphSummary:
    graph = SourceGraphSummary()
    graph.add_node(
        GraphNode(
            id="decl://_Z1fv",
            kind="source_decl",
            label="_Z1fv",
            provenance="test",
            confidence=CONF_HIGH,
            attrs={"visibility": visibility, HEADER_BODY_HASH_ATTR: print_},
        )
    )
    return graph


def test_only_a_public_body_with_no_other_finding_is_reported() -> None:
    old, new = _graph("a:b"), _graph("c:d")
    (change,) = header_body_change_findings(old, new)
    assert (change.kind, change.symbol) == (_BODY, "_Z1fv")
    assert (change.old_value, change.new_value) == ("a:b", "c:d")
    assert not header_body_change_findings(old, new, {"_Z1fv"})
    assert not header_body_change_findings(old, _graph(""))
    private = _graph("a:b", "private_header"), _graph("c:d", "private_header")
    assert not header_body_change_findings(*private)


@pytest.mark.parametrize("scope", ["", "n::", "n::m::", "n::S::"])
def test_a_finding_names_the_scope_of_its_body(scope: str) -> None:
    """A label can be the last part of the name, which other scopes have too."""
    parts = "".join(f"{len(p)}{p}" for p in f"{scope}f".split("::"))
    symbol = f"_ZN{parts}Ei" if scope else f"_Z{parts}i"

    def graph(print_: str) -> SourceGraphSummary:
        made = _graph(print_)
        (node,) = made.nodes
        return SourceGraphSummary(
            nodes=[dataclasses.replace(node, id=f"decl://{symbol}")]
        )

    (found,) = header_body_change_findings(graph("1"), graph("2"))
    assert found.qualified_name == f"{scope}f"
