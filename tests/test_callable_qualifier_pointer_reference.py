"""Compare concrete qualifier removal and pointer and reference addition."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_qualifier_pointer_reference import replay
from abiforge.run.nested_callable_aliases import check_alias_replay
from tests._callable_alias_reports import (
    REFERENCE_AND_LEAN,
    assert_callable_alias_reports,
)


def _require_clang(backend):
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(tool) for tool in ("clang++", "nm", backend))
    ):
        pytest.skip(f"requires x86-64 ELF, Clang, nm and {backend}")


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("reduced", REFERENCE_AND_LEAN)
def test_callable_qualifier_pointer_reference_follows_the_compiler(
    tmp_path, backend, reduced
):
    _require_clang(backend)
    report = replay(tmp_path, "clang++", "c++17", backend, reduced=reduced)
    assert len(report["rows"]) == (288 if reduced else 3456)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_qualifier_pointer_reference_reported_types_compile(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Callback = int (*)(short);",
        "using KeepVolatile = __remove_const(FirstQualified);",
        "using KeepConst = __remove_volatile(SecondQualified);",
        "using FunctionPointer = __add_pointer(Function);",
        "using ArrayPointer = __add_pointer(ArrayRef);",
        "using Ref = __add_rvalue_reference(Reference);",
        "using Joint = auto (Owner::*)(Callback, KeepVolatile *, Ref) const & -> FunctionPointer;",
        "using VolatileChange = void (*)(Callback, KeepVolatile *);",
        "using ConstChange = void (*)(Callback, KeepConst *);",
        "using FunctionChange = void (*)(Callback, FunctionPointer);",
        "using ArrayChange = void (*)(Callback, ArrayPointer);",
        "using ReferenceChange = auto (*)(Callback) -> Ref;",
        "using SameVolatile = void (*)(Callback, __remove_const(ConstDropped) *);",
        "using SameConst = void (*)(Callback, __remove_volatile(VolatileDropped) *);",
        "using SamePointer = void (*)(Callback, __add_pointer(PointerSame));",
        "using SameReference = auto (*)(Callback) -> __add_rvalue_reference(ReferenceSame);",
    ]
    before = [
        "using FirstQualified = int const volatile;",
        "using SecondQualified = int const volatile;",
        "using Function = int(char) noexcept;",
        "using ArrayRef = int const (&)[2];",
        "using Reference = int &;",
        "using ConstDropped = int const volatile;",
        "using VolatileDropped = int const volatile;",
        "using PointerSame = int &;",
        "using ReferenceSame = int;",
        *common,
    ]
    after = [
        "using FirstQualified = int const;",
        "using SecondQualified = int volatile;",
        "using Function = int(char);",
        "using ArrayRef = int const (&&)[3];",
        "using Reference = int &&;",
        "using ConstDropped = int volatile;",
        "using VolatileDropped = int const;",
        "using PointerSame = int &&;",
        "using ReferenceSame = int &&;",
        *common,
    ]
    expected = dict.fromkeys(
        (
            "Joint",
            "VolatileChange",
            "ConstChange",
            "FunctionChange",
            "ArrayChange",
            "ReferenceChange",
        ),
        True,
    )
    expected.update(
        dict.fromkeys(
            ("SameVolatile", "SameConst", "SamePointer", "SameReference"), False
        )
    )
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )
