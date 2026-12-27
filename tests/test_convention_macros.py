"""A calling-convention macro stands for the one attribute its body names.

The expected conventions are GCC's documented attribute grammar, written out
per row; anything the row does not define exactly once stays unknown.
"""

from __future__ import annotations

import json

import pytest

from abicheck.extract.headers.castxml.macro_function_types import (
    function_under_declarator,
)
from abicheck.extract.headers.convention_macros import (
    CONVENTION_MACROS,
    convention_macros,
    stored_convention_macros,
)

_X86 = "#define __x86_64__ 1\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("#define CB __attribute__((ms_abi))", "ms_abi"),
        ("#define CB __attribute__ (( __ms_abi__ ))", "ms_abi"),
        ("#define CB __attribute((vectorcall))", "vectorcall"),
        ("#define CB [[gnu::ms_abi]]", "ms_abi"),
        ("#define X __attribute__((ms_abi))\n#define CB X", "ms_abi"),
        ("#define CB __attribute__((sysv_abi))", ""),
        ("#define _WIN32 1\n#define CB __attribute__((ms_abi))", ""),
        ("#define _WIN32 1\n#define CB __attribute__((sysv_abi))", "sysv_abi"),
        # The same body twice is one meaning; two bodies are none.
        ("#define CB __attribute__((ms_abi))\n" * 2, "ms_abi"),
        ("#define CB __attribute__((ms_abi))\n#define CB", None),
        ("#define CB __attribute__((ms_abi, noreturn))", None),
        ("#define CB __attribute__((aligned))", None),
        ("#define CB(x) __attribute__((ms_abi))", None),
        ("#define CB CB", None),
        ("#define CB OTHER", None),
        ("#define CB", None),
    ],
)
def test_the_convention_a_macro_names(text: str, expected: str | None) -> None:
    stored = convention_macros(_X86 + text)
    table = stored_convention_macros({CONVENTION_MACROS: stored})
    assert table.get("CB") == expected


@pytest.mark.parametrize("stored", [None, 3, "", "[]", "{", json.dumps({"CB": 1})])
def test_a_damaged_record_defines_nothing(stored: object) -> None:
    assert stored_convention_macros({CONVENTION_MACROS: stored}) == {}


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ({"CB": "ms_abi"}, "int (int) __attribute__((ms_abi))"),
        ({"CB": ""}, "int (int)"),
        ({"OTHER": "ms_abi"}, "CB int (int)"),
    ],
)
def test_a_known_macro_gives_way_to_its_attribute(
    table: dict[str, str], expected: str
) -> None:
    assert function_under_declarator("CB int (*)(int)", table) == expected
