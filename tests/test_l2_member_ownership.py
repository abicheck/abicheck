# SPDX-License-Identifier: Apache-2.0
"""A public record's private fields and the scope of its inline accessors."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    Function,
    RecordType,
    ScopeOrigin,
    TypeField,
    Visibility,
)
from abicheck.surface import REASON_PRIVATE_INTERNAL_UNREACHABLE
from abicheck.workflows.dump.native import run_dump


def _record(owner: str, name: str, access: AccessLevel) -> RecordType:
    return RecordType(
        name="Row",
        qualified_name=owner,
        kind="class",
        size_bits=32,
        alignment_bits=32,
        origin=ScopeOrigin.PUBLIC_HEADER,
        source_header="api.hpp",
        fields=[TypeField(name=name, type="int", offset_bits=0, access=access)],
    )


def _side(*records: RecordType) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        types=list(records),
        functions=[
            Function(
                name="get",
                mangled="get",
                return_type="Row*",
                visibility=Visibility.PUBLIC,
                origin=ScopeOrigin.PUBLIC_HEADER,
            )
        ],
    )


@pytest.mark.parametrize("left", list(AccessLevel))
@pytest.mark.parametrize("right", list(AccessLevel))
def test_only_two_private_names_can_leave_the_default_contract(left, right):
    a = _side(_record("demo::Row", "count", left))
    b = _side(_record("demo::Row", "n", right))
    result = compare(a, b)
    private = left == right == AccessLevel.PRIVATE
    assert any(c.kind == ChangeKind.FIELD_RENAMED for c in result.changes) == (
        not private
    )
    if private:
        assert result.verdict == Verdict.NO_CHANGE
        (excluded,) = result.out_of_surface_changes
        assert excluded.kind == ChangeKind.FIELD_RENAMED
        assert excluded.surface_exclusion_reason == REASON_PRIVATE_INTERNAL_UNREACHABLE
        assert (
            compare(a, b, contract_evaluation=True, contract_mode="all").verdict
            == Verdict.API_BREAK
        )


@pytest.mark.parametrize("damage", ["origin", "offset", "ambiguous", "type"])
def test_incomplete_or_ambiguous_ownership_retains_rename(damage: str) -> None:
    from abicheck.policy.public_surface_closure import resolve_public_surface

    a = _side(_record("demo::Row", "count", AccessLevel.PRIVATE))
    rec = _record("demo::Row", "n", AccessLevel.PRIVATE)
    b = _side(rec)
    (change,) = compare(a, b, contract_evaluation=True, contract_mode="all").changes
    if damage == "origin":
        rec.origin = ScopeOrigin.UNKNOWN
    elif damage == "offset":
        rec.fields[0].offset_bits = None
    elif damage == "ambiguous":
        b.declarations.types.append(_record("other::Row", "n", AccessLevel.PUBLIC))
    else:
        rec.fields[0].type = "float"
    assert not resolve_public_surface(a).private_name_changed(
        resolve_public_surface(b), change
    )


_HEADER = """namespace detail { struct Impl { int COUNT; }; struct ImplProbe { int value; }; }
class A { detail::Impl* p; public: A(); int get() const { return p->COUNT; } };
class B { detail::Impl* p; public: B(); int get() const; };
class C { detail::ImplProbe* p; public: C(); int get() const { return p->value; } };
class D { detail::ImplProbe* HANDLE; public: D(); int get() const { return HANDLE->value; } };
"""
_SOURCE = """#include "api.hpp"
A::A() : p(new detail::Impl{3}) {}
B::B() : p(new detail::Impl{5}) {}
int B::get() const {return p->COUNT;}
C::C() : p(new detail::ImplProbe{9}) {}
D::D() : HANDLE(new detail::ImplProbe{11}) {}
"""


def _dump(root: Path, backend: str, field: str, handle: str) -> AbiSnapshot:
    root.mkdir()
    header = root / "api.hpp"
    lib = root / "lib.so"
    header.write_text(_HEADER.replace("COUNT", field).replace("HANDLE", handle))
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            "-s",
            "-g0",
            "-shared",
            "-fPIC",
            "-x",
            "c++",
            "-",
            "-o",
            lib,
        ],
        input=_SOURCE.replace("COUNT", field).replace("HANDLE", handle),
        cwd=root,
        text=True,
        check=True,
        timeout=30,
    )
    assert b".debug_info" not in lib.read_bytes()
    return run_dump(
        lib,
        "elf",
        [header],
        public_headers=[header],
        version=root.name,
        lang="c++",
        lang_explicit=True,
        frontend=backend,
    )


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or not shutil.which("g++"), reason="Linux g++"
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_stripped_member_changes_are_local_to_the_owner(
    tmp_path: Path, backend: str
) -> None:
    if not shutil.which(backend):
        pytest.skip(f"missing {backend}")
    old = _dump(tmp_path / "old", backend, "count", "p")
    new = _dump(tmp_path / "new", backend, "renamed", "p")
    control = _dump(tmp_path / "control", backend, "count", "impl_")
    assert (tmp_path / "old/lib.so").read_bytes() == (
        tmp_path / "control/lib.so"
    ).read_bytes()
    for first, second in ((old, new), (new, old)):
        result = compare(first, second)
        assert result.verdict == Verdict.BREAKING
        assert [
            c.symbol
            for c in result.changes
            if c.kind == ChangeKind.INLINE_BODY_REFERENCES_RENAMED_MEMBER
        ] == ["A"]
    for first, second in ((old, control), (control, old)):
        result = compare(first, second)
        assert result.verdict == Verdict.NO_CHANGE
        assert (
            compare(first, second, contract_evaluation=True).verdict
            == Verdict.NO_CHANGE
        )
        assert (
            compare(
                first, second, contract_evaluation=True, contract_mode="all"
            ).verdict
            == Verdict.API_BREAK
        )
        assert [(c.kind, c.symbol) for c in result.out_of_surface_changes] == [
            (ChangeKind.FIELD_RENAMED, "D")
        ]
