"""Compare concrete reference removal and calling conventions on Clang headers."""

import platform
import shutil
import sys

import pytest

from abiforge.run.callable_aliases import _build
from abiforge.run.callable_reference_transform_and_conventions import replay
from abiforge.run.nested_callable_aliases import check_alias_replay
from abiforge.run.single_factors import inspect
from tests._callable_alias_reports import (
    REFERENCE_AND_LEAN,
    assert_callable_alias_reports,
    require_modern_clang,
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
@pytest.mark.parametrize("conventions", [False, True], ids=["reference", "conventions"])
@pytest.mark.parametrize("reduced", REFERENCE_AND_LEAN)
def test_reference_transform_and_conventions_follow_compiler(
    tmp_path, backend, conventions, reduced, monkeypatch
):
    if conventions:
        require_modern_clang(tmp_path, monkeypatch)
    _require_clang(backend)
    report = replay(
        tmp_path, "clang++", "c++17", backend, reduced=reduced, conventions=conventions
    )
    full, compact = (3136, 256) if conventions else (1152, 128)
    assert len(report["rows"]) == (compact if reduced else full)
    assert not [row for row in report["rows"] if row["found"] != row["expected"]]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_reference_transform_and_conventions_reported_types_compile(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text(
        "#pragma once\n#include <type_traits>\nstruct Owner {};\n", encoding="utf-8"
    )
    common = [
        "using Value = __remove_reference_t(Reference);",
        "using Transform = auto (*)(int (*)(char)) -> Value;",
        "using Convention = void (*)(Callback);",
        "using Joint = auto (Owner::*)(Callback) const & -> Value;",
        "using Preservation = void (*)(Preserved);",
        "using SameReference = auto (*)(CallbackDefault) -> __remove_reference_t(Equivalent);",
        "using SameTrait = auto (*)(CallbackDefault) -> std::remove_reference_t<Equivalent>;",
    ]
    before = [
        "using Reference = int const &;",
        "using Equivalent = int const &;",
        "using Callback = int (__attribute__((swiftcall)) Owner::*)(char) const & noexcept;",
        "using CallbackDefault = int (*)(short);",
        "using Preserved = int (__attribute__((preserve_all)) *)(char);",
        "using SameConvention = void (*)(int (__attribute__((swiftasynccall)) *)(char));",
        *common,
    ]
    after = [
        "using Reference = long const &&;",
        "using Equivalent = int const &&;",
        "using Callback = int (__attribute__((swiftasynccall)) Owner::*)(char) const & noexcept;",
        "using CallbackDefault = int (*)(short);",
        "using Preserved = int (__attribute__((preserve_none)) *)(char);",
        "using SameConvention = void (*)(int (__attribute__((__swiftasynccall__)) *)(char));",
        *common,
    ]
    expected = dict.fromkeys(("Transform", "Convention", "Joint", "Preservation"), True)
    expected.update(
        dict.fromkeys(("SameReference", "SameTrait", "SameConvention"), False)
    )
    findings = check_alias_replay(
        tmp_path, "clang++", "-std=c++17", backend, before, after, expected
    )
    changed = {alias for alias, differs in expected.items() if differs}
    assert findings & expected.keys() == changed
    assert_callable_alias_reports(
        tmp_path, backend, changed, expected.keys(), cc="clang++"
    )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_swift_parameter_roles_require_structural_evidence(tmp_path, backend):
    _require_clang(backend)
    (tmp_path / "owners.hpp").write_text("#pragma once\n", encoding="utf-8")
    library, header = _build(
        tmp_path / "release",
        "clang++",
        "-std=c++17",
        [
            "__attribute__((swiftcall)) void with_context(void *ctx __attribute__((swift_context)));",
            "__attribute__((swiftcall)) void without_context(void *ctx);",
            "using Role = void (*)(decltype(&with_context));",
            "using Ordinary = void (*)(decltype(&without_context));",
            'static_assert(!__is_same(Role, Ordinary), "Swift context changes the type");',
        ],
    )
    snapshot = inspect(library, header, backend, ["-std=c++17"])
    assert snapshot.from_headers and snapshot.ast_producer == backend
    assert snapshot.semantic_ir is not None
    signatures = {
        occurrence.entity_id.leaf_name: entity.nested_callable_alias_signature
        for occurrence, entity in snapshot.semantic_ir.occurrences.items()
        if occurrence.entity_id.leaf_name in {"Role", "Ordinary"}
    }
    assert signatures["Ordinary"].is_present
    assert not signatures["Role"].is_present
