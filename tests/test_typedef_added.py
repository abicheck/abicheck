"""``TYPEDEF_ADDED``: every alias only the new side declares, and no other.

The oracle is plain set arithmetic over the alias names written in each test,
never the detector's own helpers. Bug class: an observed surface change with
no ``ChangeKind`` vanished from the report (ADR-096's S1 measurement).
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker_policy import COMPATIBLE_KINDS, ChangeKind
from abicheck.compare.typedefs import diff_typedefs
from abicheck.model import AbiSnapshot
from abicheck.model.semantic_ir_index import SemanticIRIndex
from abicheck.model.semantic_ir_legacy_adapter import legacy_typedef_ir

ALIASES = ("A", "ns::B", "ns::inner::C", "std::size_type")


def _index(typedefs: dict[str, str]) -> SemanticIRIndex:
    snap = AbiSnapshot(library="libfoo.so.1", version="1.0.0")
    return SemanticIRIndex(legacy_typedef_ir(snap, typedefs))


def _stdlib(name: str, *, exclude_stdlib_namespaces: bool) -> bool:
    return exclude_stdlib_namespaces and name.startswith("std::")


def _added(old: dict[str, str], new: dict[str, str], *, excl: bool = False) -> list:
    changes = diff_typedefs(
        _index(old),
        _index(new),
        exclude_stdlib_namespaces=excl,
        suppress_removed=False,
        is_non_abi_surface_type=_stdlib,
    )
    return [c for c in changes if c.kind is ChangeKind.TYPEDEF_ADDED]


_SUBSETS = [
    frozenset(combo)
    for r in range(len(ALIASES) + 1)
    for combo in itertools.combinations(ALIASES, r)
]


@pytest.mark.parametrize("excl", [False, True])
@pytest.mark.parametrize("old", _SUBSETS)
@pytest.mark.parametrize("new", _SUBSETS)
def test_exactly_the_new_only_aliases_are_reported(
    old: frozenset[str], new: frozenset[str], excl: bool
) -> None:
    expected = sorted(a for a in new - old if not (excl and a.startswith("std::")))
    found = _added(dict.fromkeys(old, "int"), dict.fromkeys(new, "int"), excl=excl)
    assert [
        c.description.split(": ", 1)[1].split(" (")[-1].rstrip(")") for c in found
    ] == expected
    assert [c.symbol for c in found] == [a.rsplit("::", 1)[-1] for a in expected]


def test_the_finding_carries_the_target_and_is_compatible() -> None:
    (change,) = _added({}, {"ns::handle_t": "struct impl *"})
    assert change.symbol == "handle_t"
    assert change.new_value == "struct impl *"
    assert change.description == "Typedef added: handle_t (ns::handle_t)"
    assert ChangeKind.TYPEDEF_ADDED in COMPATIBLE_KINDS


def test_a_retargeted_alias_is_not_an_addition() -> None:
    assert _added({"A": "int"}, {"A": "long"}) == []


def test_order_does_not_depend_on_map_order() -> None:
    names = ["z_t", "a_t", "m::k_t"]
    forward = _added({}, dict.fromkeys(names, "int"))
    backward = _added({}, dict.fromkeys(reversed(names), "int"))
    assert (
        [c.symbol for c in forward]
        == [c.symbol for c in backward]
        == ["a_t", "k_t", "z_t"]
    )


@pytest.mark.parametrize(
    ("old", "new", "added"),
    [
        # a rotation: the successor is the sentinel's other half
        ({"png_libpng_version_1_6_46"}, {"png_libpng_version_1_6_47"}, []),
        # a first sentinel with no predecessor is new API
        (set(), {"png_libpng_version_1_6_47"}, ["png_libpng_version_1_6_47"]),
        # another family's predecessor does not count
        (
            {"zlib_version_1_2_3"},
            {"png_libpng_version_1_6_47"},
            ["png_libpng_version_1_6_47"],
        ),
    ],
)
def test_version_sentinel_successor(
    old: set[str], new: set[str], added: list[str]
) -> None:
    found = _added(dict.fromkeys(old, "char *"), dict.fromkeys(new, "char *"))
    assert [c.symbol for c in found] == added
