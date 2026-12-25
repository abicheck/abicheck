"""Compare concrete signedness transforms inside callable aliases."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_signedness import replay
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
def test_callable_signedness_follows_the_compiler(tmp_path, backend, reduced):
    _require_clang(backend)
    report = replay(tmp_path, "clang++", "c++17", backend, reduced=reduced)
    assert len(report["rows"]) == (288 if reduced else 3456)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_callable_signedness_reported_types_compile(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Callback = int (*)(short);",
        "using Signed = __make_signed(SignedSource);",
        "using Unsigned = __make_unsigned(UnsignedSource);",
        "using ConvertedEnum = __make_signed(Enum const);",
        "using Joint = auto (Owner::*)(Callback, Signed *, Unsigned *) const & -> ConvertedEnum *;",
        "using SignedChange = void (*)(Callback, Signed *);",
        "using UnsignedChange = void (*)(Callback, Unsigned *);",
        "using EnumChange = auto (*)(Callback) -> ConvertedEnum *;",
        "using SameSigned = void (*)(Callback, __make_signed(SignedSame) *);",
        "using SameUnsigned = auto (*)(Callback) -> __make_unsigned(UnsignedSame) *;",
        "using SameEnum = void (*)(Callback, __make_unsigned(EnumSame volatile) *);",
    ]
    before = [
        "enum class Enum : unsigned short { item };",
        "enum class EnumSame : short { a };",
        "using SignedSource = unsigned int const;",
        "using UnsignedSource = int const;",
        "using SignedSame = int const;",
        "using UnsignedSame = short volatile;",
        *common,
    ]
    after = [
        "enum class Enum : unsigned int { item };",
        "enum class EnumSame : unsigned short { b };",
        "using SignedSource = unsigned long const;",
        "using UnsignedSource = int volatile;",
        "using SignedSame = unsigned int const;",
        "using UnsignedSame = unsigned short volatile;",
        *common,
    ]
    expected = dict.fromkeys(
        ("Joint", "SignedChange", "UnsignedChange", "EnumChange"), True
    )
    expected.update(dict.fromkeys(("SameSigned", "SameUnsigned", "SameEnum"), False))
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )
