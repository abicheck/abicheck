"""A declaration removed from the headers while its export stays is an API break.

Bug class: removing a function's declaration from the public header while the
library keeps exporting it read as ``func_removed`` BREAKING, though every
built consumer still binds the export. Oracle, on the inputs: the removal is
always reported, and graded API_BREAK iff NEW's export table was read and
lists every symbol of the function; an unread table, or an export that really
went away, keeps BREAKING. Other removal kinds are never touched. A second set
of cases asks a compiled client: it runs, or does not, on the new library.
"""

from __future__ import annotations

import itertools
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare import (
    declaration_removed_export_kept as mod,
    variable_removed_export_kept as data_mod,
)
from abicheck.compare.same_representation_retype import (
    grade_same_representation_retypes,
)
from abicheck.compare.variable_removed_export_kept import (
    grade_variable_removed_export_kept,
)
from abicheck.model import AbiSnapshot, Function
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType
from tests._integration_platform import LINUX_ONLY


def _new(exported: bool) -> AbiSnapshot:
    syms = [ElfSymbol(name="kept_fn")] + ([ElfSymbol(name="wget")] if exported else [])
    return AbiSnapshot(library="l.so", version="2", elf=ElfMetadata(symbols=syms))


@pytest.mark.parametrize(
    ("kind", "exported", "table_read"),
    list(
        itertools.product(
            (
                ChangeKind.FUNC_REMOVED,
                ChangeKind.FUNC_REMOVED_ELF_ONLY,
                ChangeKind.VAR_REMOVED,
            ),
            (False, True),
            (False, True),
        )
    ),
)
def test_grade_follows_the_new_export_table(
    monkeypatch: pytest.MonkeyPatch, kind: ChangeKind, exported: bool, table_read: bool
) -> None:
    monkeypatch.setattr(mod, "export_table_covered", lambda _snap, _p: table_read)
    change = Change(kind=kind, symbol="wget", description="removed")
    out = mod.grade_declaration_removed_export_kept(
        [change], _new(True), _new(exported)
    )
    assert out == [change]  # still reported, never dropped
    lowered = kind is ChangeKind.FUNC_REMOVED and exported and table_read
    assert change.effective_verdict == (Verdict.API_BREAK if lowered else None)


def _data(sym_type: SymbolType, size: int, *, name: str = "v") -> AbiSnapshot:
    symbol = ElfSymbol(name=name, sym_type=sym_type, size=size)
    return AbiSnapshot(library="l.so", version="1", elf=ElfMetadata(symbols=[symbol]))


@pytest.mark.parametrize("table_read", [True, False])
@pytest.mark.parametrize(
    ("old", "new", "readable"),
    [
        # A built client reads or copies the object it was linked with.
        ((SymbolType.OBJECT, 4), (SymbolType.OBJECT, 4), True),
        ((SymbolType.TLS, 8), (SymbolType.TLS, 8), True),
        ((SymbolType.OBJECT, 4), (SymbolType.OBJECT, 8), False),
        ((SymbolType.OBJECT, 8), (SymbolType.OBJECT, 4), False),
        ((SymbolType.OBJECT, 4), (SymbolType.TLS, 4), False),
        ((SymbolType.OBJECT, 4), (SymbolType.FUNC, 4), False),
        ((SymbolType.OBJECT, 0), (SymbolType.OBJECT, 0), False),  # size unknown
        ((SymbolType.OBJECT, 4), None, False),
    ],
)
def test_a_variable_is_graded_by_the_object_that_stays(
    monkeypatch: pytest.MonkeyPatch, old, new, readable: bool, table_read: bool
) -> None:
    monkeypatch.setattr(data_mod, "export_table_covered", lambda _snap, _p: table_read)
    after = _data(*new) if new else _data(*old, name="other")
    change = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    out = grade_variable_removed_export_kept([change], _data(*old), after)
    assert out == [change]
    lowered = readable and table_read
    assert change.effective_verdict == (Verdict.API_BREAK if lowered else None)


def test_a_variable_grade_made_elsewhere_or_another_kind_is_kept() -> None:
    side = _data(SymbolType.OBJECT, 4)
    graded = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    graded.effective_verdict = Verdict.COMPATIBLE
    retyped = Change(kind=ChangeKind.VAR_TYPE_CHANGED, symbol="v", description="t")
    grade_variable_removed_export_kept([graded, retyped], side, side)
    assert graded.effective_verdict is Verdict.COMPATIBLE
    assert retyped.effective_verdict is None


_SIZES = (4, 8)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("new_sizes", list(itertools.product(_SIZES, _SIZES)))
@pytest.mark.parametrize("old_sizes", list(itertools.product(_SIZES, _SIZES)))
def test_every_version_of_a_variable_must_stay(
    monkeypatch: pytest.MonkeyPatch,
    old_sizes: tuple[int, int],
    new_sizes: tuple[int, int],
    order: tuple[int, int],
) -> None:
    """A client may be bound to ``v@V0`` or to ``v@@V1``, whatever the order of
    the symbol table."""

    def side(sizes: tuple[int, int], order: tuple[int, int]) -> AbiSnapshot:
        symbols = [
            ElfSymbol(
                name="v",
                sym_type=SymbolType.OBJECT,
                size=sizes[i],
                version=f"V{i}",
                is_default=i == 1,
            )
            for i in order
        ]
        return AbiSnapshot(
            library="l.so", version="1", elf=ElfMetadata(symbols=symbols)
        )

    monkeypatch.setattr(data_mod, "export_table_covered", lambda _snap, _p: True)
    old, new = side(old_sizes, (0, 1)), side(new_sizes, order)
    change = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    grade_variable_removed_export_kept([change], old, new)
    expected = Verdict.API_BREAK if old_sizes == new_sizes else None
    assert change.effective_verdict == expected

    bound = Change(
        kind=ChangeKind.VAR_TYPE_CHANGED,
        symbol="v",
        description="bound",
        old_value="int []",
        new_value="int [2]",
    )
    grade_same_representation_retypes([bound], old, new)
    known = len({*old_sizes, *new_sizes}) == 1
    assert (bound.effective_verdict is Verdict.COMPATIBLE) == known


_CLASS = "struct T {{ {}; int v; }};"
#: ``name: (old declaration, new declaration, the old symbols, the use)``. The
#: new library defines the first *n* old symbols beside its own function.
_REPLACED = {
    "constructor": (
        _CLASS.format("T(int)"),
        _CLASS.format("T(long)"),
        ("_ZN1TC1Ei", "_ZN1TC2Ei"),
        "struct D : T { D() : T(3) {} }; T t(4); return t.v + D().v;",
    ),
    "scoped_constructor": (
        "namespace n { typedef int Ms; struct T { T(Ms); int v; }; } using n::T;",
        "namespace n { typedef int Ms; struct T { T(Ms, Ms); int v; }; } using n::T;",
        ("_ZN1n1TC1Ei", "_ZN1n1TC2Ei"),
        "struct D : T { D() : T(3) {} }; T t(4); return t.v + D().v;",
    ),
    "one_of_two_constructors": (
        _CLASS.format("T(int); T(char *)"),
        _CLASS.format("T(char *)"),
        ("_ZN1TC1Ei", "_ZN1TC2Ei"),
        "struct D : T { D() : T(3) {} }; T t(4); return t.v + D().v;",
    ),
    "function": (
        "int f(int);",
        "int f(long);",
        ("_Z1fi",),
        "return f(7);",
    ),
}
_DEFINITIONS = {
    "T(int)": "T::T(int a) : v(a) {}",
    "T(long)": "T::T(long a) : v(a) {}",
    "T(Ms)": "T::T(Ms a) : v(a) {}",
    "T(Ms, Ms)": "T::T(Ms a, Ms) : v(a) {}",
    "T(char *)": "T::T(char *) : v(0) {}",
    "int f(int)": "int f(int a) { return a; }",
    "int f(long)": "int f(long a) { return a; }",
}


def _library(root: Path, header: str, kept: tuple[str, ...]) -> tuple[Path, Path]:
    root.mkdir()
    (root / "api.h").write_text(header + "\n")
    bodies = [body for text, body in _DEFINITIONS.items() if f"{text};" in header]
    for i, symbol in enumerate(kept):
        constructs = "C" in symbol
        returned = "void" if constructs else "int"
        params = "(void *self, int v)" if constructs else "(int v)"
        work = "*(int *)self = v;" if constructs else "return v;"
        bodies += [
            f'extern "C" {returned} kept{i}{params} asm("{symbol}");',
            f'extern "C" {returned} kept{i}{params} {{ {work} }}',
        ]
    (root / "api.cpp").write_text("\n".join(['#include "api.h"', *bodies]) + "\n")
    command = ["g++", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
    subprocess.run(command, cwd=root, check=True)
    return root / "liba.so", root / "api.h"


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("kept", [0, 1, 2])
@pytest.mark.parametrize("case", sorted(_REPLACED))
def test_the_built_client_decides_whether_a_removal_is_binary(
    tmp_path: Path, case: str, kept: int, backend: str
) -> None:
    from abicheck.checker import compare
    from abicheck.dumper import dump

    before, after, symbols, use = _REPLACED[case]
    if kept > len(symbols):
        pytest.skip("the function has one symbol")
    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    built = [
        _library(tmp_path / "old", before, ()),
        _library(tmp_path / "new", after, symbols[:kept]),
    ]
    old = built[0][0].parent
    (old / "app.cpp").write_text(f'#include "api.h"\nint main() {{ {use} }}\n')
    command = ["g++", "-o", "app", "app.cpp", "-L.", "-la"]
    subprocess.run(command, cwd=old, check=True)
    results = [
        subprocess.run(
            [str(old / "app")],
            env={"LD_LIBRARY_PATH": str(so.parent), "LD_BIND_NOW": "1"},
            capture_output=True,
        ).returncode
        for so, _ in built
    ]
    assert results[0] == 7
    keeps = results[1] == 7
    assert keeps is (kept == len(symbols))

    result = compare(
        *(
            dump(
                so, headers=[h], public_headers=[h], version="1", header_backend=backend
            )
            for so, h in built
        )
    )
    assert result.verdict is (Verdict.API_BREAK if keeps else Verdict.BREAKING)


def _structor(exports: list[str], *names: str) -> AbiSnapshot:
    return AbiSnapshot(
        library="l.so",
        version="1",
        elf=ElfMetadata(symbols=[ElfSymbol(name=n) for n in exports]),
        functions=[Function(name="T", mangled=n, return_type="void") for n in names],
    )


@pytest.mark.parametrize("variants", [("C1", "C2"), ("D0", "D1", "D2")])
def test_every_exported_variant_has_to_stay(variants: tuple[str, ...]) -> None:
    symbols = [f"_ZN1T{v}Ev" for v in variants]
    canonical = symbols[1] if variants[0] == "D0" else symbols[0]
    placeholder = "~T" if variants[0] == "D0" else "__abicheck_ctor__T()"
    for name in (canonical, placeholder):
        for size in range(len(symbols) + 1):
            for exported in itertools.combinations(symbols, size):
                change = Change(
                    kind=ChangeKind.FUNC_REMOVED, symbol=name, description=""
                )
                mod.grade_declaration_removed_export_kept(
                    [change],
                    _structor(symbols, name),
                    _structor(["other", *exported]),
                )
                kept = size == len(symbols)
                assert (change.effective_verdict is Verdict.API_BREAK) is kept
