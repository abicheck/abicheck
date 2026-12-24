# SPDX-License-Identifier: Apache-2.0
"""A record is removed even when another of the same last name stays."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, RecordType, Visibility
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.identity import Namespace, entity_id_for_type

_RECORDS = ("S", "a::S", "b::S", "a::T")


def _snap(names: tuple[str, ...]) -> AbiSnapshot:
    """Each record with one exported member function, named as CastXML does."""
    functions = [Function(name="f", mangled="f", return_type="void")]
    for name in names:
        parts = name.split("::")
        scope = "".join(f"{len(p)}{p}" for p in parts)
        functions.append(
            Function(
                name="get",
                mangled=f"_ZN{scope}3getEv",
                return_type="int",
                visibility=Visibility.PUBLIC,
            )
        )
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        functions=functions,
        types=[
            RecordType(
                name=name.rsplit("::", 1)[-1],
                kind="struct",
                size_bits=32,
                qualified_name=name if "::" in name else None,
                entity_id=entity_id_for_type(
                    tuple(Namespace(n) for n in name.split("::")[:-1]),
                    name.rsplit("::", 1)[-1],
                ),
            )
            for name in names
        ],
    )


def _subsets(names: tuple[str, ...]) -> list[tuple[str, ...]]:
    return [c for n in range(len(names) + 1) for c in itertools.combinations(names, n)]


@pytest.mark.parametrize("old", _subsets(_RECORDS)[1:], ids="+".join)
def test_every_removal_is_reported(old: tuple[str, ...]) -> None:
    before = _snap(old)
    for new in _subsets(old):
        gone = [
            c for c in compare(before, _snap(new)).changes
            if c.kind is ChangeKind.TYPE_REMOVED
        ]  # fmt: skip
        removed = {
            r.entity_id for r in _snap(tuple(set(old) - set(new))).declarations.types
        }
        assert len(gone) == len(removed), (old, new)
        assert {c.entity_id for c in gone} == removed, (old, new)


def test_a_record_whose_members_are_still_defined_is_not_removed() -> None:
    """The class kept its functions, so only its description went missing."""
    old = replace(_snap(("a::S", "a::T")), from_headers=False)
    new = replace(old, types=_snap(("a::T",)).declarations.types)
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.TYPE_REMOVED not in kinds


@pytest.mark.parametrize(
    "proof",
    [
        {},
        {"is_const": True},
        {"is_volatile": True},
        {"is_virtual": True},
        {"ref_qualifier": "&"},
        {"name": "operator="},
        {"name": "~S", "mangled": "_ZN1a1SD1Ev"},
    ],
    ids=str,
)
def test_a_namespace_that_takes_the_name_of_a_record_removes_it(proof) -> None:
    """``a::S::get`` has one symbol whether ``S`` is a record or a namespace."""
    old = _snap(("a::S", "a::T"))
    new = replace(old, types=_snap(("a::T",)).declarations.types)
    new = replace(
        new,
        functions=[
            replace(f, **proof) if "1S" in f.mangled else f
            for f in new.declarations.functions
        ],
    )
    kinds = {c.kind for c in compare(old, new).changes}
    assert (ChangeKind.TYPE_REMOVED in kinds) == (not proof)
