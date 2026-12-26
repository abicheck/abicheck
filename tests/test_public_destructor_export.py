# SPDX-License-Identifier: Apache-2.0
"""A public class's exported destructor is in the public contract on every platform.

A header parser that gives a destructor no linker name records it as ``~Owner``.
Only the ELF export table was asked for the matching symbol, so a DLL that
dropped the export read as a risk under ``--contract public``, not as a break.

Oracle: the names are the Itanium ABI's own, written out by hand.
"""

from __future__ import annotations

import pytest

from abicheck.model import AbiSnapshot, Function
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolType
from abicheck.model.macho_facts import MachoExport, MachoMetadata
from abicheck.model.pe_facts import PeExport, PeMetadata, PeSymbolType
from abicheck.model.vocabulary import AccessLevel, ScopeOrigin
from abicheck.policy.public_surface_closure import resolve_public_surface

_OWNERS = {"Value": "_ZN5ValueD1Ev", "lib::Value": "_ZN3lib5ValueD1Ev"}


def _binary(platform: str, name: str, *, data: bool = False) -> dict[str, object]:
    if platform == "elf":
        kind = SymbolType.OBJECT if data else SymbolType.FUNC
        return {"elf": ElfMetadata(symbols=[ElfSymbol(name=name, sym_type=kind)])}
    if platform == "pe":
        pe_kind = PeSymbolType.DATA if data else PeSymbolType.EXPORTED
        return {"pe": PeMetadata(exports=[PeExport(name=name, sym_type=pe_kind)])}
    return {"macho": MachoMetadata(exports=[MachoExport(name=name, is_data=data)])}


def _snapshot(
    owner: str, binary: dict[str, object], access: AccessLevel = AccessLevel.PUBLIC
) -> AbiSnapshot:
    leaf = owner.rpartition("::")[2]
    destructor = Function(
        name=f"~{leaf}", mangled=f"~{owner}", return_type="void", access=access
    )
    destructor.origin = ScopeOrigin.PUBLIC_HEADER
    return AbiSnapshot(
        library="l", version="1", functions=[destructor], from_headers=True, **binary
    )


@pytest.mark.parametrize("platform", ["elf", "pe", "macho"])
@pytest.mark.parametrize(("owner", "symbol"), _OWNERS.items())
def test_the_exported_destructor_is_public(
    platform: str, owner: str, symbol: str
) -> None:
    def public(binary: dict[str, object], access: AccessLevel) -> set[str]:
        surface = resolve_public_surface(_snapshot(owner, binary, access))
        return {s for s in surface.public_symbols if s.startswith("_Z")}

    assert public(_binary(platform, symbol), AccessLevel.PUBLIC) == {symbol}
    assert public(_binary(platform, symbol), AccessLevel.PRIVATE) == set()
    assert public(_binary(platform, symbol, data=True), AccessLevel.PUBLIC) == set()
    base_only = _binary(platform, symbol.replace("D1", "D2"))
    assert public(base_only, AccessLevel.PUBLIC) == set()


def test_no_binary_exports_nothing() -> None:
    surface = resolve_public_surface(_snapshot("Value", {}))
    assert not {s for s in surface.public_symbols if s.startswith("_Z")}
