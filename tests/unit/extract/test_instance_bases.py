"""The base record a concrete Clang specialization derives from."""

from __future__ import annotations

from typing import Any

import pytest

from abicheck.extract.headers.clang.instantiated_bases import _attach_instance_bases
from abicheck.model import RecordType


def _instance(ident: str, *bases: str, alias: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "kind": "ClassTemplateSpecializationDecl",
        "id": ident,
        "completeDefinition": True,
        "bases": [{"type": {"desugaredQualType": b, "qualType": b}} for b in bases],
    }
    if alias is not None:
        written = {"desugaredQualType": bases[0], "qualType": "base"}
        target = {"kind": "RecordType", "decl": {"id": alias}}
        node["inner"] = [
            {"kind": "TypeAliasDecl", "type": written, "inner": [target]},
        ]
    return node


@pytest.mark.parametrize(
    ("index", "expected"),
    [
        # The default argument is not written.
        ({"n::B<int, 2>": _instance("1")}, ("n::B<int, 2>",)),
        # Another specialization's argument only starts like the written one.
        ({"n::B<int *, 2>": _instance("1")}, None),
        ({"m::B<int, 2>": _instance("1")}, None),
        # Two could be meant, and nothing says which.
        ({"n::B<int, 2>": _instance("1"), "n::B<int, 3>": _instance("2")}, None),
    ],
)
def test_the_written_arguments_select_the_base(
    index: dict[str, Any], expected: tuple[str, ...] | None
) -> None:
    records = {name: RecordType(name=name, kind="class") for name in index}
    records["D<int>"] = RecordType(name="D<int>", kind="class", bases=["B<int>"])
    _attach_instance_bases({**index, "D<int>": _instance("9", "n::B<int>")}, records)
    assert records["D<int>"].instantiated_base_patterns == expected


def test_a_member_alias_settles_an_ambiguous_base() -> None:
    index = {
        "n::B<int, 2>": _instance("1"),
        "n::B<int, 3>": _instance("2"),
        "D<int>": _instance("9", "n::B<int>", alias="2"),
    }
    records = {name: RecordType(name=name, kind="class") for name in index}
    _attach_instance_bases(index, records)
    assert records["D<int>"].instantiated_base_patterns == ("n::B<int, 3>",)


def test_a_base_written_in_full_needs_no_link() -> None:
    index = {"B<int>": _instance("1"), "D<int>": _instance("9", "B<int>")}
    records = {
        "B<int>": RecordType(name="B<int>", kind="class"),
        "D<int>": RecordType(name="D<int>", kind="class", bases=["B<int>"]),
    }
    _attach_instance_bases(index, records)
    assert records["D<int>"].instantiated_base_patterns is None
