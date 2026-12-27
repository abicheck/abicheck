"""Compare concrete decltype and regcall in native header readers."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_deduced_types import replay
from abiforge.run.nested_callable_aliases import check_alias_replay
from tests._callable_alias_reports import (
    REFERENCE_AND_LEAN,
    assert_callable_alias_reports,
)


def _require_toolchain(cc, backend, *, regcall=False):
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in (cc, "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, {cc}, Clang, nm and {backend}")
    if regcall and platform.machine() != "x86_64":
        pytest.skip("regcall oracle requires x86-64 Linux")


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("regcall", [False, True], ids=["decltype", "regcall"])
@pytest.mark.parametrize("reduced", REFERENCE_AND_LEAN)
def test_deduced_types_and_regcall_follow_the_compiler(
    tmp_path, backend, regcall, reduced
):
    cc = "clang++" if regcall else "g++"
    _require_toolchain(cc, backend, regcall=regcall)
    report = replay(tmp_path, cc, "c++17", backend, reduced=reduced, regcall=regcall)
    full, compact = (576, 64) if regcall else (1728, 192)
    assert len(report["rows"]) == (compact if reduced else full)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_deduced_types_and_regcall_reported_types_compile(tmp_path, backend):
    cc = "clang++"
    _require_toolchain(cc, backend, regcall=True)
    (tmp_path / "owners.hpp").write_text("#pragma once\n", encoding="utf-8")
    common = [
        "using Slot = decltype(reference());",
        "using Deduced = auto (*)(short) -> Slot;",
        "using Parenthesized = void (*)(decltype((value)));",
        "using Convention = void (*)(Callee);",
        "Callee producer();",
        "using Root = decltype(producer());",
        "using Joint = auto (*)(decltype(producer())) -> Slot;",
    ]
    before = [
        "int &reference();",
        "extern int value;",
        "using Callee = int (__vectorcall *)(char) noexcept;",
        "using SameConvention = void (*)(int (__regcall *)(char));",
        "using SameDeduced = void (*)(int);",
        *common,
    ]
    after = [
        "int const &reference();",
        "extern int const value;",
        "using Callee = int (__attribute__((regcall)) *)(char) noexcept;",
        "using SameConvention = void (*)(int (__attribute__((regcall)) *)(char));",
        "using SameDeduced = void (*)(decltype(value));",
        *common,
    ]
    expected = dict.fromkeys(
        ("Deduced", "Parenthesized", "Convention", "Root", "Joint"), True
    )
    expected.update(dict.fromkeys(("SameConvention", "SameDeduced"), False))
    findings = check_alias_replay(
        tmp_path, cc, "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(tmp_path, backend, changed, expected.keys(), cc=cc)
