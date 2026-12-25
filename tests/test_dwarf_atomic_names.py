# SPDX-License-Identifier: Apache-2.0
"""GCC names a base type after a typedef of an atomic type in C type units."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.extract import dwarf_atomic
from abicheck.extract.dwarf_atomic import atomic_name


def _die(tag: str, cu: object, name: str = "", target: object = None) -> object:
    attributes = {"DW_AT_name": SimpleNamespace(value=name.encode())} if name else {}
    return SimpleNamespace(tag=tag, attributes=attributes, cu=cu, target=target)


def _unit(producer: str) -> SimpleNamespace:
    known = {"DW_AT_producer": SimpleNamespace(value=producer.encode())}
    top = SimpleNamespace(tag="", attributes=known if producer else {})
    return SimpleNamespace(get_top_DIE=lambda: top)


@pytest.fixture(autouse=True)
def _follow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dwarf_atomic, "resolve_type_die", lambda die, cu: die.target)


def _spelled(name: str, tag: str, producer: str, *qualifiers: str) -> str:
    cu = _unit(producer)
    die = _die(tag, cu, name)
    for qualifier in reversed(qualifiers):
        die = _die(f"DW_TAG_{qualifier}_type", cu, target=die)
    atomic = _die("DW_TAG_atomic_type", cu, target=die)
    return atomic_name(atomic, cu, " ".join((*qualifiers, name)))


@pytest.mark.parametrize("qualifiers", [(), ("const",), ("const", "volatile")])
@pytest.mark.parametrize("producer", ["GNU C11 13.3.0", ""])
@pytest.mark.parametrize("name", ["counter_t", "T", "_flag"])
def test_a_lost_typedef_is_atomic_once(
    name: str, producer: str, qualifiers: tuple[str, ...]
) -> None:
    spelled = _spelled(name, "DW_TAG_base_type", producer, *qualifiers)
    assert spelled == " ".join((*qualifiers, name))


@pytest.mark.parametrize(
    "name",
    ["int", "short int", "_Bool", "complex double", "_Decimal64", "__int128", "__bf16"],
)
def test_a_type_of_the_language_keeps_its_atomic(name: str) -> None:
    spelled = _spelled(name, "DW_TAG_base_type", "GNU C11 13.3.0", "const")
    assert spelled == f"_Atomic const {name}"


@pytest.mark.parametrize("tag", ["DW_TAG_typedef", "DW_TAG_structure_type"])
def test_atomic_of_a_plain_typedef_is_kept(tag: str) -> None:
    assert _spelled("word", tag, "GNU C11 13.3.0") == "_Atomic word"


def test_another_producer_names_base_types_as_it_likes() -> None:
    clang = "clang version 18.1.3"
    assert _spelled("complex", "DW_TAG_base_type", clang) == "_Atomic complex"


@pytest.mark.parametrize("length", [1, 2])
def test_qualifiers_that_refer_to_each_other_end(length: int) -> None:
    cu = _unit("GNU C11 13.3.0")
    ring = [_die("DW_TAG_const_type", cu) for _ in range(length)]
    for at, die in enumerate(ring):
        die.target = ring[at - 1]  # type: ignore[attr-defined]
    atomic = _die("DW_TAG_atomic_type", cu, target=ring[0])
    assert atomic_name(atomic, cu, "const ...") == "_Atomic const ..."
