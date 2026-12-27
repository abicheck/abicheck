"""Compare concrete pointer, array extent, and lvalue reference transforms."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_indirection_transforms import replay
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
def test_callable_indirection_transforms_follow_the_compiler(
    tmp_path, backend, reduced
):
    _require_clang(backend)
    report = replay(tmp_path, "clang++", "c++17", backend, reduced=reduced)
    assert len(report["rows"]) == (288 if reduced else 3456)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_indirection_transform_reported_types_compile(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Callback = int (*)(short);",
        "using Pointee = __remove_pointer(Pointer);",
        "using Inner = __remove_extent(Array);",
        "using Element = __remove_all_extents(Elements);",
        "using LRef = __add_lvalue_reference(Reference);",
        "using Joint = auto (Owner::*)(Callback, Pointee, LRef) const & -> Inner *;",
        "using PointerChange = void (*)(Callback, Pointee);",
        "using InnerChange = void (*)(Callback, Inner *);",
        "using ElementChange = void (*)(Callback, Element *);",
        "using ReferentChange = auto (*)(Callback) -> LRef;",
        "using SamePointee = void (*)(Callback, __remove_pointer(QualifiedPointer));",
        "using OuterResult = __remove_extent(Outer);",
        "using SameOuter = void (*)(Callback, OuterResult *);",
        "using SameShape = void (*)(Callback, __remove_all_extents(Shape));",
        "using SameReference = auto (*)(Callback) -> __add_lvalue_reference(Collapsed);",
    ]
    before = [
        "using Pointer = int const ** volatile;",
        "using Array = int const[2][3];",
        "using Elements = int const[2][3];",
        "using Reference = int const &&;",
        "using QualifiedPointer = int const ** volatile;",
        "using Outer = int const[2][3];",
        "using Shape = int const[2][3];",
        "using Collapsed = int &;",
        *common,
    ]
    after = [
        "using Pointer = int ** const;",
        "using Array = int const[4][5];",
        "using Elements = int[2][3];",
        "using Reference = int volatile &&;",
        "using QualifiedPointer = int const ** const;",
        "using Outer = int const[4][3];",
        "using Shape = int const[5];",
        "using Collapsed = int &&;",
        *common,
    ]
    expected = dict.fromkeys(
        ("Joint", "PointerChange", "InnerChange", "ElementChange", "ReferentChange"),
        True,
    )
    expected.update(
        dict.fromkeys(("SamePointee", "SameOuter", "SameShape", "SameReference"), False)
    )
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )
