# SPDX-License-Identifier: Apache-2.0
"""Retypes that keep the value and the call are graded, all others are not.

The expected answers are the C and C++ conversion rules written down by hand,
one row per pair, not a helper of the implementation."""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.compare.same_representation_retype import (
    qualifiers_differ_behind_pointer,
)
from abicheck.model import AbiSnapshot, Function, Param, Variable, Visibility
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("char *", "const char *"),
        ("const char *", "char *"),
        ("char **", "const char **"),
        ("char **", "char *const *"),
        ("volatile int *", "int *"),
        ("char *[2]", "const char *[2]"),
        ("T &", "const T &"),
        ("void (*)(err *)", "void (*)(const err *)"),
        ("const char *(*)(int)", "char *(*)(int)"),
        ("void (*)(void *, void *)", "void (*)(const *, const *)"),
        ("void (*const)(err *)", "void (*const)(const err *)"),
        ("int (*[4])(a *)", "int (*[4])(const a *)"),
        ("int (*)(int (*)(x *))", "int (*)(int (*)(const x *))"),
    ],
)
def test_only_qualifiers_behind_a_pointer(old: str, new: str) -> None:
    assert qualifiers_differ_behind_pointer(old, new)
    assert qualifiers_differ_behind_pointer(new, old)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("int", "const int"),  # the object moves to read-only memory
        ("int[4]", "const int[4]"),
        ("char *", "char *const"),
        ("char *", "const char *const"),
        ("const char *[2]", "const char *const[2]"),
        ("void (*)(int)", "void (*const)(int)"),
        ("int (*[4])(a *)", "int (*const[4])(a *)"),
        ("a *", "b *"),
        ("a *", "const b *"),
        ("a *", "a **"),
        ("a *", "const a **"),
        ("void (*)(a *)", "void (*)(const b *)"),
        ("void (*)(a *)", "void (*)(const a *, int)"),
        ("box<a *> *", "box<const a *> *"),  # another type, another layout
        ("box<a> *", "const box<const a> *"),
        ("a *", "a *"),
    ],
)
def test_another_type_or_another_object(old: str, new: str) -> None:
    assert not qualifiers_differ_behind_pointer(old, new)
    assert not qualifiers_differ_behind_pointer(new, old)


def _side(
    version: str,
    functions: list[Function] | None = None,
    variables: list[Variable] | None = None,
    sizes: dict[str, int] | None = None,
    typedefs: dict[str, str] | None = None,
) -> AbiSnapshot:
    names = [f.mangled for f in functions or []]
    symbols = [ElfSymbol(name=n, sym_type=SymbolType.FUNC) for n in names]
    symbols += [
        ElfSymbol(name=n, sym_type=SymbolType.OBJECT, size=size)
        for n, size in (sizes or {}).items()
    ]
    return AbiSnapshot(
        library="l.so",
        version=version,
        from_headers=True,
        functions=functions or [],
        variables=variables or [],
        typedefs=typedefs or {},
        elf=ElfMetadata(symbols=symbols),
    )


def _call(symbol: str, result: str, *params: str) -> Function:
    return Function(
        name="f",
        mangled=symbol,
        return_type=result,
        params=[
            Param(name=f"p{i}", type=t, pointer_depth=t.count("*"))
            for i, t in enumerate(params)
        ],
        return_pointer_depth=result.count("*"),
        visibility=Visibility.PUBLIC,
        is_extern_c=not symbol.startswith("_Z"),
    )


def _call_verdict(
    old: Function, new: Function, typedefs: dict[str, str] | None = None
) -> Verdict:
    result = compare(
        _side("1", [old], typedefs=typedefs), _side("2", [new], typedefs=typedefs)
    )
    kinds = {c.kind for c in result.changes}
    assert kinds & {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.FUNC_RETURN_CHANGED}
    return result.verdict


RISK, SOURCE, BREAK = (
    Verdict.COMPATIBLE_WITH_RISK,
    Verdict.API_BREAK,
    Verdict.BREAKING,
)


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("H *", "void *", RISK),
        ("H *", "const void *", RISK),
        ("const H *", "const void *", RISK),
        ("const H *", "void *", BREAK),  # drops const
        ("void *", "H *", BREAK),  # a client may pass anything
        ("void *", "H **", BREAK),
        ("H *", "G *", BREAK),
        ("struct __va_list_tag *", "void *", BREAK),
        ("__va_list_tag *", "const void *", BREAK),
        ("void *", "__va_list_tag *", BREAK),
        ("H **", "void **", BREAK),
        ("H *", "void **", BREAK),
        ("void (*)(H *)", "void *", BREAK),  # no object pointer
        ("fn *", "void *", BREAK),  # a pointer to a function through a typedef
        ("H *", "long", BREAK),
        # The same pointer and the same call; only a rebuild sees the ``const``.
        ("int (H::*)(int)", "int (H::*)(int) const", SOURCE),
        ("int (H::**)(int)", "int (H::**)(int) const", SOURCE),
        ("void (*)(H *)", "void (*)(const H *)", SOURCE),
        ("void (*)(H *)", "void (*)(const G *)", BREAK),
    ],
)
def test_a_parameter_of_a_c_function(old: str, new: str, expected: Verdict) -> None:
    before, after = _call("f", "int", old), _call("f", "int", new)
    assert _call_verdict(before, after, {"fn": "void (int)"}) is expected


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (_call("f", "int", "H *", "int"), _call("f", "int", "void *", "long")),
        (_call("f", "int", "H *"), _call("f", "int", "void *", "int")),
        (_call("f", "H *"), _call("f", "G *")),
        (_call("f", "H *"), _call("f", "H **")),
    ],
)
def test_one_unproven_slot_keeps_the_break(before: Function, after: Function) -> None:
    assert _call_verdict(before, after) is BREAK


def test_the_worst_slot_grades_the_signature() -> None:
    callback, stricter = "void (*)(a *)", "void (*)(const a *)"
    before = _call("f", "int", "H *", callback)
    assert _call_verdict(before, _call("f", "int", "void *", callback)) is RISK
    assert _call_verdict(before, _call("f", "int", "void *", stricter)) is SOURCE


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("void *", "H *", RISK),  # the client still gets a void *
        ("const void *", "H *", RISK),
        ("void *", "const H *", BREAK),
        ("H *", "void *", BREAK),  # the client reads it as an H
        ("void *", "H **", BREAK),
    ],
)
def test_a_result_converts_the_other_way(old: str, new: str, expected: Verdict) -> None:
    assert _call_verdict(_call("f", old), _call("f", new)) is expected


def _variable(kind: str) -> Variable:
    return Variable(name="tab", mangled="tab", type=kind, visibility=Visibility.PUBLIC)


@pytest.mark.parametrize(
    ("old", "new", "sizes", "expected"),
    [
        ("int[]", "int[4]", (16, 16), Verdict.COMPATIBLE),
        ("int[4]", "int[]", (16, 16), SOURCE),
        ("int[][2]", "int[3][2]", (24, 24), Verdict.COMPATIBLE),
        ("int[]", "int[8]", (16, 32), BREAK),
        ("int[]", "long[2]", (16, 16), BREAK),
        ("int[4]", "int[2]", (16, 16), BREAK),
        ("int[][2]", "int[2][3]", (24, 24), BREAK),
        ("int[]", "int[4]", (0, 0), BREAK),  # no size, no proof
        ("int[]", "const int[4]", (16, 16), BREAK),
        ("int *", "int[4]", (16, 16), BREAK),
    ],
)
def test_the_bound_of_an_exported_array(
    old: str, new: str, sizes: tuple[int, int], expected: Verdict
) -> None:
    result = compare(
        _side("1", variables=[_variable(old)], sizes={"tab": sizes[0]}),
        _side("2", variables=[_variable(new)], sizes={"tab": sizes[1]}),
    )
    assert ChangeKind.VAR_TYPE_CHANGED in {c.kind for c in result.changes}
    assert result.verdict is expected


def test_a_bound_without_a_binary_keeps_the_finding() -> None:
    old = _side("1", variables=[_variable("int[]")])
    new = _side("2", variables=[_variable("int[4]")])
    old.elf = new.elf = None
    assert compare(old, new).verdict is BREAK
