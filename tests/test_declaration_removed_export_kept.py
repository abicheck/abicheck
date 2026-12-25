"""A declaration removed from the headers while its export stays is an API break.

Bug class: removing a function's declaration from the public header while the
library keeps exporting it read as ``func_removed`` BREAKING, though every
built consumer still binds the export. Oracle, on the inputs: the removal is
always reported, and graded API_BREAK iff NEW's export table was read and
lists the symbol; an unread table, or an export that really went away, keeps
BREAKING. Other removal kinds are never touched.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare import declaration_removed_export_kept as mod
from abicheck.compare.same_representation_retype import (
    grade_same_representation_retypes,
)
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType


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
    out = mod.grade_declaration_removed_export_kept([change], _new(exported))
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
    monkeypatch.setattr(mod, "export_table_covered", lambda _snap, _p: table_read)
    after = _data(*new) if new else _data(*old, name="other")
    change = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    out = mod.grade_variable_removed_export_kept([change], _data(*old), after)
    assert out == [change]
    lowered = readable and table_read
    assert change.effective_verdict == (Verdict.API_BREAK if lowered else None)


def test_a_variable_grade_made_elsewhere_or_another_kind_is_kept() -> None:
    side = _data(SymbolType.OBJECT, 4)
    graded = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    graded.effective_verdict = Verdict.COMPATIBLE
    retyped = Change(kind=ChangeKind.VAR_TYPE_CHANGED, symbol="v", description="t")
    mod.grade_variable_removed_export_kept([graded, retyped], side, side)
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

    monkeypatch.setattr(mod, "export_table_covered", lambda _snap, _p: True)
    old, new = side(old_sizes, (0, 1)), side(new_sizes, order)
    change = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="removed")
    mod.grade_variable_removed_export_kept([change], old, new)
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
