"""Compare enum underlying operands and preservation conventions on headers."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_underlying_and_preservation import replay
from abiforge.run.nested_callable_aliases import check_alias_replay
from tests._callable_alias_reports import (
    REFERENCE_AND_LEAN,
    assert_callable_alias_reports,
)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "preservation", [False, True], ids=["underlying", "preservation"]
)
@pytest.mark.parametrize("reduced", REFERENCE_AND_LEAN)
def test_underlying_and_preservation_follow_the_compiler(
    tmp_path, backend, preservation, reduced
):
    cc = "clang++" if preservation else "g++"
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in (cc, "clang++", "nm", backend)
    ):
        pytest.skip(f"requires ELF, {cc}, Clang, nm and {backend}")
    if preservation and platform.machine() != "x86_64":
        pytest.skip("preservation convention oracle requires x86-64 Linux")
    report = replay(
        tmp_path, cc, "c++17", backend, reduced=reduced, preservation=preservation
    )
    full, compact = (1600, 144) if preservation else (1152, 128)
    assert len(report["rows"]) == (compact if reduced else full)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_underlying_and_preservation_reported_types_compile(tmp_path, backend):
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(tool) for tool in ("clang++", "nm", backend))
    ):
        pytest.skip(f"requires x86-64 ELF, Clang, nm and {backend}")
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\n#include <type_traits>\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Element = std::underlying_type_t<Tag>;",
        "using Underlying = void (*)(int (*)(char), Element);",
        "using Convention = void (*)(Callback);",
        "using Joint = auto (Owner::*)(Callback) const & -> Element;",
    ]
    before = [
        "enum class Tag : unsigned int { Item };",
        "using Callback = int (__attribute__((preserve_most)) Owner::*)(char) const & noexcept;",
        "using SameMost = void (*)(int (__attribute__((preserve_most)) *)(char));",
        "using SameAll = void (*)(int (__attribute__((preserve_all)) *)(char));",
        "using SameElement = void (*)(int (*)(char), unsigned long);",
        *common,
    ]
    after = [
        "enum class Tag : unsigned long { Item };",
        "using Callback = int (__attribute__((preserve_all)) Owner::*)(char) const & noexcept;",
        "using SameMost = void (*)(int (__attribute__((__preserve_most__)) *)(char));",
        "using SameAll = void (*)(int (__attribute__((__preserve_all__)) *)(char));",
        "using SameElement = void (*)(int (*)(char), __underlying_type(Tag));",
        *common,
    ]
    expected = dict.fromkeys(("Underlying", "Convention", "Joint"), True)
    expected.update(dict.fromkeys(("SameMost", "SameAll", "SameElement"), False))
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )
