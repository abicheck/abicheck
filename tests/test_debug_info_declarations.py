"""Rules over debug-info rows that need no compiler."""

from __future__ import annotations

import pytest

from abicheck.compare.debug_declarations import diff_debug_declarations
from abicheck.extract.toolchain_headers import is_toolchain_header
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.resolved_type import (
    INLINE_NAMESPACE_SLOT,
    MEMBER_CONSTANT_SLOT,
    MEMBER_RESULT_SLOT,
    MEMBER_VALUE_SLOT,
    USING_SLOT,
    slot_key,
)

RESULT = slot_key(MEMBER_RESULT_SLOT, "S", "_ZN1S1gEv")
TYPE = slot_key(MEMBER_CONSTANT_SLOT, "S", "_ZN1S1kE")
VALUE = slot_key(MEMBER_VALUE_SLOT, "S", "_ZN1S1kE")


def _function(name: str, symbol: str) -> Function:
    return Function(
        name=name,
        mangled=symbol,
        return_type="int",
        visibility=Visibility.PUBLIC,
        is_extern_c=not symbol.startswith("_Z"),
    )


def _side(
    rows: dict[str, str], *functions: Function, from_headers: bool = False
) -> AbiSnapshot:
    return AbiSnapshot(
        library="l.so",
        version="1",
        functions=list(functions),
        resolved_slot_types=rows,
        from_headers=from_headers,
    )


def _kinds(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    return [change.kind.value for change in diff_debug_declarations(old, new)]


@pytest.mark.parametrize(
    ("before", "after", "kinds"),
    [
        ({RESULT: "int"}, {RESULT: "long"}, ["func_return_changed"]),
        ({TYPE: "int"}, {TYPE: "long"}, ["var_type_changed"]),
        ({VALUE: "1"}, {VALUE: "2"}, ["var_value_changed"]),
        # One declaration, one finding.
        (
            {TYPE: "int", VALUE: "1"},
            {TYPE: "long", VALUE: "2"},
            ["var_type_changed"],
        ),
        ({RESULT: "int"}, {RESULT: "int"}, []),
        # Clang leaves out a member its unit does not use: that is no removal.
        ({RESULT: "int", TYPE: "int"}, {TYPE: "int"}, []),
        ({TYPE: "int"}, {RESULT: "int", TYPE: "int"}, []),
    ],
)
def test_only_a_member_both_sides_state_is_compared(before, after, kinds):
    changes = diff_debug_declarations(_side(before), _side(after))
    assert [change.kind.value for change in changes] == kinds
    assert all(c.effective_verdict is Verdict.COMPATIBLE_WITH_RISK for c in changes)


def test_headers_and_exports_are_judged_by_their_own_detectors():
    old, new = {RESULT: "int"}, {RESULT: "long"}
    assert _kinds(_side(old, from_headers=True), _side(new)) == []
    assert _kinds(_side(old), _side(new, from_headers=True)) == []
    exported = _function("S::g", "_ZN1S1gEv")
    assert _kinds(_side(old, exported), _side(new, exported)) == []


USING = slot_key(USING_SLOT, "n::f")


@pytest.mark.parametrize(
    ("before", "after", "rows", "moved"),
    [
        ("n::f", "f", {}, True),
        ("f", "n::f", {}, True),
        ("n::f", "m::f", {}, True),
        ("n::f", "n::f", {}, False),
        ("n::f", "f", {USING: "f"}, False),
        ("n::f", "f", {USING: "g"}, True),
        ("n::f", "n::v1::f", {slot_key(INLINE_NAMESPACE_SLOT, "n::v1"): ""}, False),
        ("n::f", "n::v1::f", {}, True),
        (
            "n::f",
            "f",
            {
                slot_key(INLINE_NAMESPACE_SLOT, "n::v1"): "",
                slot_key(USING_SLOT, "n::v1::f"): "f",
            },
            False,
        ),
    ],
)
def test_c_function_is_found_by_the_name_callers_write(before, after, rows, moved):
    marker = {"unrelated": ""}
    old = _side(marker, _function(before, "f"))
    new = _side(marker | rows, _function(after, "f"))
    assert _kinds(old, new) == (["declaration_renamed"] if moved else [])


@pytest.mark.parametrize(
    "path",
    [
        "/usr/include/stdint.h",
        "/usr/include/x86_64-linux-gnu/bits/types.h",
        "/usr/lib/gcc/x86_64-linux-gnu/13/include/stddef.h",
        "/usr/lib/llvm-18/lib/clang/18/include/stddef.h",
    ],
)
def test_toolchain_headers_are_recognised(path):
    assert is_toolchain_header(path)


@pytest.mark.parametrize(
    "path",
    ["/usr/include/zlib.h", "/src/include/api.h", "/usr/include/foo/types.h", "api.h"],
)
def test_other_headers_belong_to_a_library(path):
    assert not is_toolchain_header(path)
