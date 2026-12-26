# SPDX-License-Identifier: Apache-2.0
"""A resolved type is shown as the declaration that means it, judged by a
compiler: the shown text is the type that was built, whatever its nesting."""

from __future__ import annotations

import itertools
import shutil
import subprocess

import pytest

from abicheck.model import resolved_type as rt
from abicheck.model.resolved_declarator import declared_spelling

_BOX = "ns::Box<{(int)->void}*, char>"
_INT = rt.leaf("int")
#: Each wrapper: the resolved type, and the same type by way of a named alias.
_WRAPPERS = {
    "pointer": (rt.pointer, "using {n} = {t} *;"),
    "const pointer": (
        lambda t: rt.qualify(rt.pointer(t), "const"),
        "using {n} = {t} *const;",
    ),
    "array": (lambda t: rt.array(t, "3"), "using {n} = {t}[3];"),
    "function": (
        lambda t: rt.function(t, [_INT, rt.leaf(_BOX)], False, " noexcept"),
        "using {n} = {t}(int, ns::Box<void (*)(int), char>) noexcept;",
    ),
    "argument": (
        lambda t: rt.function(rt.leaf("void"), [t], True),
        "using {n} = void({t}, ...);",
    ),
    "member": (
        lambda t: rt.member_pointer(_BOX, t),
        "using {n} = {t} ns::Box<void (*)(int), char>::*;",
    ),
    "reference": (lambda t: rt.pointer(t, "&"), "using {n} = {t} &;"),
}


def _valid(chain: tuple[str, ...]) -> bool:
    """[dcl.array], [dcl.fct], [dcl.ref], [dcl.mptr]: what may hold what."""
    return not any(
        (outer == "array" and inner in ("function", "argument"))
        or (outer == "function" and inner in ("array", "function", "argument"))
        or (inner == "reference" and outer not in ("function", "argument"))
        for inner, outer in itertools.pairwise(chain)
    )


@pytest.mark.integration
def test_the_shown_text_is_the_type_a_compiler_builds() -> None:
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        pytest.skip("requires a C++ compiler")
    lines = [
        "namespace ns { template <class T, class U> struct Box {}; }",
        "template <class T, class U> constexpr bool same = false;",
        "template <class T> constexpr bool same<T, T> = true;",
    ]
    chains = [
        c for size in (1, 2, 3) for c in itertools.product(_WRAPPERS, repeat=size)
    ]
    for number, chain in enumerate(filter(_valid, chains)):
        rtype, name = _INT, "int"
        for step, wrapper in enumerate(chain):
            build, alias = _WRAPPERS[wrapper]
            rtype, before, name = build(rtype), name, f"T{number}_{step}"
            lines.append(alias.format(n=name, t=before))
        shown = declared_spelling(rt.render(rtype))
        assert "->" not in shown and "{" not in shown, (chain, shown)
        lines.append(f"static_assert(same<{name}, {shown}>);")
    done = subprocess.run(
        [compiler, "-std=c++17", "-fsyntax-only", "-x", "c++", "-"],
        input="\n".join(lines),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr[:2000]


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("int const*", "int const*"),
        (
            "{(char) noexcept __attribute__((regcall))->int}*",
            "int (__attribute__((regcall)) *)(char) noexcept",
        ),
        ("struct{a::int;}*", "struct{a::int;}*"),
        ("{(int)->void", "{(int)->void"),
        ("enum[4]", "enum[4]"),
    ],
)
def test_a_text_beyond_the_grammar_stays(text: str, shown: str) -> None:
    assert declared_spelling(text) == shown
