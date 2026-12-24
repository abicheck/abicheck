# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Change kinds about a Python extension module, from compiled modules.

The Python API comes from the ``.pyi`` stub beside the module and the ABI
promise from its file name, so most pairs here share the same machine code.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from tests._real_builds import Pair, Tree, case, check, compare_pair

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF modules"),
]

_MODULE = (
    "void *PyModule_Create2(void *, int);\n"
    "void *PyInit_m(void) { return PyModule_Create2(0, 1013); }\n"
)
_PRIVATE_CALL = (
    "void *_PyObject_GetState(void *);\n"
    "void *g(void *o) { return _PyObject_GetState(o); }\n"
)
_NAME = "m.cpython-311-x86_64-linux-gnu.so"


def _module(name: str, stub: str | None = None, source: str = _MODULE) -> Tree:
    files = {"m.c": source}
    if stub is not None:
        files["m.pyi"] = stub
    return Tree(files, (f"gcc -shared -fPIC m.c -o {name}",))


def _stubs(kind: str, old: str, new: str) -> Any:
    return case(
        kind,
        old=_module(_NAME, old),
        new=_module(_NAME, new),
        artifact=_NAME,
        needs=("gcc",),
    )


_A = "def a(): ...\n"
_METHOD_A = "class C:\n    def a(self): ...\n"
_METHODS_AB = _METHOD_A + "    def b(self): ...\n"
_OVERLOAD = (
    "from typing import overload\n@overload\ndef a(x: int) -> int: ...\n"
    "@overload\ndef a(x: bytes) -> bytes: ...\n"
)

API = [
    _stubs("python_api_function_added", _A, _A + "def b(): ...\n"),
    _stubs("python_api_function_removed", _A + "def b(): ...\n", _A),
    _stubs("python_api_class_added", _A, _A + "class C: ...\n"),
    _stubs("python_api_class_removed", _A + "class C: ...\n", _A),
    _stubs("python_api_method_added", _METHOD_A, _METHODS_AB),
    _stubs("python_api_method_removed", _METHODS_AB, _METHOD_A),
    _stubs("python_api_parameter_added", "def a(x): ...\n", "def a(x, y): ...\n"),
    _stubs("python_api_parameter_removed", "def a(x, y): ...\n", "def a(x): ...\n"),
    _stubs(
        "python_api_parameter_kind_changed", "def a(x): ...\n", "def a(*, x): ...\n"
    ),
    _stubs(
        "python_api_parameter_type_changed",
        "def a(x: int): ...\n",
        "def a(x: str): ...\n",
    ),
    _stubs("python_api_default_removed", "def a(x=1): ...\n", "def a(x): ...\n"),
    _stubs(
        "python_api_return_type_changed",
        "def a() -> int: ...\n",
        "def a() -> str: ...\n",
    ),
    _stubs(
        "python_api_callable_kind_changed",
        _METHOD_A,
        "class C:\n    @property\n    def a(self): ...\n",
    ),
    _stubs(
        "python_api_overload_removed",
        _OVERLOAD + "@overload\ndef a(x: str) -> str: ...\n",
        _OVERLOAD,
    ),
    _stubs("python_api_stub_invalid", _A, "def a(:\n"),
]

_ABI3 = "m.abi3.so"
_FREE_THREADED = "m.cpython-313t-x86_64-linux-gnu.so"
_WITH_GIL = "m.cpython-313-x86_64-linux-gnu.so"

ABI = [
    case(
        "python_stable_abi_violation",
        old=_module(_ABI3),
        new=_module(_ABI3, source=_MODULE + _PRIVATE_CALL),
        artifact=_ABI3,
        needs=("gcc",),
    ),
    case(
        "python_abi3_dropped",
        old=_module(_ABI3),
        new=_module(_NAME),
        artifact=_ABI3,
        new_artifact=_NAME,
        needs=("gcc",),
    ),
    case(
        "python_abi3_floor_raised",
        old=_module("m.cp39-abi3-win_amd64.so"),
        new=_module("m.cp311-abi3-win_amd64.so"),
        artifact="m.cp39-abi3-win_amd64.so",
        new_artifact="m.cp311-abi3-win_amd64.so",
        needs=("gcc",),
    ),
    case(
        "python_gil_abi_changed",
        old=_module(_WITH_GIL),
        new=_module(_FREE_THREADED),
        artifact=_WITH_GIL,
        new_artifact=_FREE_THREADED,
        needs=("gcc",),
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), [*API, *ABI])
def test_a_built_module_produces_and_explains_the_kind(
    kinds: tuple[str, ...], pair: Pair, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)
