"""Compare concrete cv removal and decay through native header extraction."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_cv_and_decay import replay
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
def test_callable_cv_removal_and_decay_follow_the_compiler(tmp_path, backend, reduced):
    _require_clang(backend)
    report = replay(tmp_path, "clang++", "c++17", backend, reduced=reduced)
    assert len(report["rows"]) == (288 if reduced else 3456)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_cv_removal_and_decay_reported_types_compile(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\n#include <type_traits>\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Callback = int (*)(short);",
        "using Pointee = __remove_cv(Top);",
        "using Inner = __decay(Array);",
        "using Func = __decay(Raw);",
        "using Extent = __remove_cvref(Reference);",
        "using Joint = auto (Owner::*)(Pointee, Func) const & -> Inner;",
        "using Tail = void (*)(Callback, Extent *);",
        "using Callable = void (*)(Func);",
        "using SameCV = void (*)(Callback, __remove_cv(OtherCV));",
        "using SameCVRef = auto (*)(Callback) -> __remove_cvref(OtherRef);",
        "using SameDecay = void (*)(Callback, __decay(OtherArray));",
    ]
    before = [
        "using Top = int const * volatile;",
        "using Array = int const[2][3];",
        "using Raw = int(char) noexcept;",
        "using Reference = int const (&)[2];",
        "using OtherCV = int const * volatile;",
        "using OtherRef = int const &;",
        "using OtherArray = int const[2][3];",
        *common,
    ]
    after = [
        "using Top = int * const;",
        "using Array = int const[4][5];",
        "using Raw = int(char);",
        "using Reference = int volatile (&&)[3];",
        "using OtherCV = int const * const;",
        "using OtherRef = int volatile &&;",
        "using OtherArray = int const[4][3];",
        *common,
    ]
    expected = dict.fromkeys(("Joint", "Tail", "Callable"), True)
    expected.update(dict.fromkeys(("SameCV", "SameCVRef", "SameDecay"), False))
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )
