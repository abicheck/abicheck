"""A header that hides or shows a definition changes no built client by itself.

Hiding a record's or an enum's definition stops new source from compiling;
showing one breaks nobody yet. The library may also change the type it hides,
and unless debug information compares the two, the report must say so. The
unit cases state that rule for siblings of the shapes it was found on. The
integration case takes its answer from compiled programs: a client built
against the old header runs on the new library, and is then compiled again.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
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
        source_header="api.h",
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
        source_header="api.h",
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


def test_debug_information_alone_does_not_show_what_the_header_declares() -> None:
    use = [_taking("Ctx *", 1)]
    full, hidden = (
        _snap(types=[_record("struct", size)], functions=use, from_headers=False)
        for size in (64, None)
    )
    result = compare(full, hidden)
    assert ChangeKind.TYPE_BECAME_OPAQUE in {c.kind for c in result.changes}
    assert result.verdict == Verdict.COMPATIBLE_WITH_RISK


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


def _compare_library(directory: Path, *flags: str) -> Path:
    # The executable uses the native DSO. The layout oracle specifically
    # checks ELF and DWARF, including when the host loader reads PE.
    if sys.platform != "win32":
        return directory / "lib.so"
    from tests._elf_capability import freestanding_dso_driver

    library = directory / "lib-elf.so"
    subprocess.run(
        [
            *freestanding_dso_driver(),
            *flags,
            "-std=c++17",
            "-shared",
            "-fPIC",
            "lib.cpp",
            "-o",
            str(library),
        ],
        cwd=directory,
        check=True,
    )
    return library


def _client_in(old: Path, replacement: Path) -> Path:
    if sys.platform != "win32":
        return old / "app"
    # Windows searches the executable's directory before the working directory.
    if old != replacement:
        shutil.copyfile(old / "app.exe", replacement / "app.exe")
    return replacement / "app.exe"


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
        snaps[side] = dump(_compare_library(d), headers=[d / "lib.h"], lang="c++")

    def outcome(old: str, new: str, source: str) -> tuple[bool, bool]:
        a, b = tmp_path / old, tmp_path / new
        assert _run(["g++", "-std=c++17", source, "./lib.so", "-o", "app"], a)
        # The client names ./lib.so, so the directory it runs in picks the library.
        keeps = _run([str(_client_in(a, b))], b)
        rebuilds = _run(["g++", "-std=c++17", source, "./lib.so", "-o", "again"], b)
        return keeps, rebuilds

    assert outcome("full", "hidden", "app.cpp") == (True, False)
    hiding = compare(snaps["full"], snaps["hidden"])
    assert ChangeKind.TYPE_BECAME_OPAQUE in {c.kind for c in hiding.changes}
    assert hiding.verdict == Verdict.API_BREAK

    assert outcome("hidden", "full", "holder.cpp") == (True, True)
    showing = compare(snaps["hidden"], snaps["full"], pattern_verdicts=True)
    assert showing.verdict not in (Verdict.BREAKING, Verdict.API_BREAK)


#: ``name: (old definition, declaration, changed definition, what the client
#: does with the type, how the library uses it)``
_HIDDEN = {
    "struct": (
        "struct T { int a; int b; };",
        "struct T;",
        "struct T { int more; int a; int b; };",
        "T t[2] = {{1, 5}, {9, 9}}; return use(t);",
        "return p->b;",
    ),
    "union": (
        "union T { int a; unsigned char c[4]; };",
        "union T;",
        "union T { float a; unsigned char c[4]; };",
        "T t; t.a = 5; return use(&t);",
        "return (int)p->a;",
    ),
    "scoped": (
        "enum class T : int { Off = 4, On };",
        "enum class T : int;",
        "enum class T : int { On, Off };",
        "T t = T::On; return use(&t);",
        "return *p == T::On ? 5 : 0;",
    ),
    "fixed": (
        "enum T : short { Off = 4, On };",
        "enum T : short;",
        "enum T : short { On, Off };",
        "T t = On; return use(&t);",
        "return *p == On ? 5 : 0;",
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("shape", sorted(_HIDDEN))
def test_a_type_changed_while_it_was_hidden_is_never_called_safe(
    shape: str, changed: bool, debug: bool, backend: str, tmp_path: Path
) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    old, declared, new, client, body = _HIDDEN[shape]
    use = "int use(T *p);\n"
    snaps = []
    for side, header, definition in (
        ("old", old, ""),
        ("new", declared, new if changed else old),
    ):
        d = tmp_path / side
        d.mkdir()
        (d / "lib.h").write_text(f"{header}\n{use}")
        (d / "lib.cpp").write_text(
            f'#include "lib.h"\n{definition}\nint use(T *p) {{ {body} }}\n'
        )
        flags = ["-g"] if debug else []
        assert _run(["g++", *flags, "-shared", "-fPIC", "lib.cpp", "-o", "lib.so"], d)
        snaps.append(
            dump(
                _compare_library(d, *flags),
                headers=[d / "lib.h"],
                public_headers=[d / "lib.h"],
                header_backend=backend,
            )
        )
    a, b = tmp_path / "old", tmp_path / "new"
    (a / "app.cpp").write_text(f'#include "lib.h"\nint main() {{ {client} }}\n')
    assert _run(["g++", "app.cpp", "./lib.so", "-o", "app"], a)
    answers = [
        subprocess.run([str(_client_in(a, d))], cwd=d).returncode for d in (a, b)
    ]
    assert answers[0] == 5
    assert (answers[1] == 5) is not changed

    result = compare(*snaps)
    kinds = {c.kind for c in result.changes}
    assert ChangeKind.TYPE_BECAME_OPAQUE in kinds
    # Debug information decides; without it the report names what it cannot say.
    assert (ChangeKind.LAYOUT_UNVERIFIABLE in kinds) is not debug
    breaks = debug and changed
    assert result.verdict is (Verdict.BREAKING if breaks else Verdict.API_BREAK)
