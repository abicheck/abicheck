"""A header that hides or shows a definition changes no built client.

Hiding a record's or an enum's definition stops new source from compiling;
showing one breaks nobody yet. The library's own types stay as they were. The
unit cases state that rule for siblings of the shapes it was found on. The
integration case takes its answer from compiled programs: a client built
against the old header runs on the new library, and is then compiled again.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)


def _enum(name: str, members: dict[str, int], underlying: str, scoped: bool | None):
    return EnumType(
        name=name,
        members=[EnumMember(n, v) for n, v in members.items()],
        underlying_type=underlying,
        is_scoped=scoped,
    )


def _snap(*, types=(), enums=(), functions=(), from_headers=True) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        types=list(types),
        enums=list(enums),
        functions=list(functions),
        from_headers=from_headers,
    )


@pytest.mark.parametrize("underlying", ["int", "unsigned char", "long"])
@pytest.mark.parametrize("scoped", [True, False, None])
@pytest.mark.parametrize("members", [{"A": 0}, {"A": 1, "B": 1}, {"A": -1, "MAX": 7}])
def test_hidden_enumerators_are_one_source_break(underlying, scoped, members) -> None:
    old = _snap(enums=[_enum("ns::Mode", members, underlying, scoped)])
    new = _snap(enums=[_enum("ns::Mode", {}, underlying, scoped)])
    result = compare(old, new)
    kinds = [c.kind for c in result.changes]
    assert kinds.count(ChangeKind.TYPE_BECAME_OPAQUE) == 1
    assert ChangeKind.ENUM_MEMBER_REMOVED not in kinds
    assert result.verdict == Verdict.API_BREAK


def test_one_enumerator_left_is_still_a_removal() -> None:
    old = _snap(enums=[_enum("Mode", {"A": 0, "B": 1}, "int", True)])
    new = _snap(enums=[_enum("Mode", {"A": 0}, "int", True)])
    result = compare(old, new)
    kinds = {c.kind for c in result.changes}
    assert ChangeKind.ENUM_MEMBER_REMOVED in kinds
    assert ChangeKind.TYPE_BECAME_OPAQUE not in kinds
    assert result.verdict == Verdict.BREAKING


def test_an_empty_enum_from_debug_information_lost_its_enumerators() -> None:
    old = _snap(enums=[_enum("Mode", {"A": 0}, "int", True)], from_headers=False)
    new = _snap(enums=[_enum("Mode", {}, "int", True)], from_headers=False)
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.ENUM_MEMBER_REMOVED in kinds
    assert ChangeKind.TYPE_BECAME_OPAQUE not in kinds


def test_a_hidden_enum_whose_type_changed_is_still_a_break() -> None:
    old = _snap(enums=[_enum("Mode", {"A": 0}, "int", True)])
    new = _snap(enums=[_enum("Mode", {}, "short", True)])
    assert compare(old, new).verdict == Verdict.BREAKING


def _record(kind: str, size: int | None) -> RecordType:
    return RecordType(
        name="Ctx",
        kind=kind,
        size_bits=size,
        fields=[] if size is None else [TypeField("a", "int", 0)],
        is_opaque=size is None,
        is_union=kind == "union",
    )


def _taking(param: str, depth: int) -> Function:
    return Function(
        name="ctx_use",
        mangled="ctx_use",
        return_type="void",
        params=[Param(name="c", type=param, pointer_depth=depth)],
        visibility=Visibility.PUBLIC,
    )


@pytest.mark.parametrize("kind", ["struct", "class", "union"])
@pytest.mark.parametrize("size", [32, 64, 4096])
def test_hiding_or_showing_a_record_is_not_a_binary_break(kind, size) -> None:
    use = [_taking("Ctx *", 1)]
    full = _snap(types=[_record(kind, size)], functions=use)
    hidden = _snap(types=[_record(kind, None)], functions=use)
    assert compare(full, hidden).verdict == Verdict.API_BREAK
    shown = compare(hidden, full, pattern_verdicts=True)
    assert ChangeKind.OPAQUE_INVARIANT_BROKEN in {c.kind for c in shown.changes}
    assert shown.verdict == Verdict.COMPATIBLE_WITH_RISK


def test_a_signature_that_starts_passing_the_record_by_value_still_breaks() -> None:
    old = _snap(types=[_record("struct", None)], functions=[_taking("Ctx *", 1)])
    new = _snap(types=[_record("struct", 64)], functions=[_taking("Ctx", 0)])
    assert compare(old, new, pattern_verdicts=True).verdict == Verdict.BREAKING


_USE = "int use(T *p);\nT *make();\n"
_DEFINITIONS = {
    "struct": ("struct T { int a; int b; };", "struct T;", "p->b", "sizeof(T)"),
    "union": ("union T { int a; float b; };", "union T;", "p->a", "sizeof(T)"),
    "polymorphic class": (
        "struct Base { virtual int id() { return 0; } };\n"
        "class T : public Base { public: int id() override { return 1; } int n = 0; };",
        "class T;",
        "p->n",
        "sizeof(T)",
    ),
    "scoped": (
        "enum class T : int { Off, On };",
        "enum class T : int;",
        "*p == T::On",
        "(int)T::On",
    ),
    "fixed": (
        "enum T : unsigned char { Off, On };",
        "enum T : unsigned char;",
        "*p == On",
        "(int)On",
    ),
}


def _run(cmd: list[str], cwd: Path) -> bool:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=60).returncode == 0


@pytest.mark.integration
@pytest.mark.parametrize("shape", sorted(_DEFINITIONS))
def test_verdict_follows_the_compiled_client(shape: str, tmp_path: Path) -> None:
    from abicheck.dumper import dump

    full, hidden, read, needs_definition = _DEFINITIONS[shape]
    snaps = {}
    for side, declaration in (("full", full), ("hidden", hidden)):
        d = tmp_path / side
        d.mkdir()
        (d / "lib.h").write_text(f"{declaration}\n{_USE}")
        (d / "lib.cpp").write_text(
            f"{full}\n{_USE}static T value;\nT *make() {{ return &value; }}\n"
            f"int use(T *p) {{ return {read}; }}\n"
        )
        (d / "app.cpp").write_text(
            '#include "lib.h"\n'
            f"int main() {{ int n = {needs_definition}; return use(make()) + n * 0; }}\n"
        )
        (d / "holder.cpp").write_text(
            '#include "lib.h"\nint main() { return use(make()); }\n'
        )
        assert _run(
            ["g++", "-std=c++17", "-shared", "-fPIC", "lib.cpp", "-o", "lib.so"], d
        )
        snaps[side] = dump(d / "lib.so", headers=[d / "lib.h"], lang="c++")

    def outcome(old: str, new: str, source: str) -> tuple[bool, bool]:
        a, b = tmp_path / old, tmp_path / new
        assert _run(["g++", "-std=c++17", source, "./lib.so", "-o", "app"], a)
        # The client names ./lib.so, so the directory it runs in picks the library.
        keeps = _run([str(a / "app")], b)
        rebuilds = _run(["g++", "-std=c++17", source, "./lib.so", "-o", "again"], b)
        return keeps, rebuilds

    assert outcome("full", "hidden", "app.cpp") == (True, False)
    hiding = compare(snaps["full"], snaps["hidden"])
    assert ChangeKind.TYPE_BECAME_OPAQUE in {c.kind for c in hiding.changes}
    assert hiding.verdict == Verdict.API_BREAK

    assert outcome("hidden", "full", "holder.cpp") == (True, True)
    showing = compare(snaps["hidden"], snaps["full"], pattern_verdicts=True)
    assert showing.verdict not in (Verdict.BREAKING, Verdict.API_BREAK)
