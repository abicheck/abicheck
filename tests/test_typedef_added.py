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


def _added(
    old: dict[str, str],
    new: dict[str, str],
    *,
    excl: bool = False,
    suppress: bool = False,
) -> list:
    changes = diff_typedefs(
        _index(old),
        _index(new),
        exclude_stdlib_namespaces=excl,
        suppress_removed=False,
        suppress_added=suppress,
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
        # the old stamp is kept: no rotation, so the new stamp is an addition
        (
            {"png_libpng_version_1_6_46"},
            {"png_libpng_version_1_6_46", "png_libpng_version_1_6_47"},
            ["png_libpng_version_1_6_47"],
        ),
        # a same-prefix old alias that is not itself a stamp is no rotation
        (
            {"png_libpng_version_helper"},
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


@pytest.mark.parametrize("new", _SUBSETS)
def test_an_unconfirmable_old_side_reports_no_addition(new: frozenset[str]) -> None:
    assert _added({}, dict.fromkeys(new, "int"), suppress=True) == []


def test_the_caller_suppresses_additions_against_a_stripped_old_side() -> None:
    """Through the real entry point: a symbols-only old build that still
    exports the new build's functions has no type evidence, so its missing
    typedefs prove nothing -- the mirror of RD2-5 for removals."""
    from abicheck.diff_types import _diff_typedefs
    from abicheck.model import Function

    funcs = [Function(name="f", mangled="f", return_type="int")]
    stripped = AbiSnapshot(
        library="libfoo.so.1", version="1", functions=funcs, elf_only_mode=True
    )
    rich = AbiSnapshot(
        library="libfoo.so.1",
        version="2",
        functions=funcs,
        typedefs={"handle_t": "int"},
    )
    kinds = [c.kind for c in _diff_typedefs(stripped, rich)]
    assert ChangeKind.TYPEDEF_ADDED not in kinds
    # The same pair with a real old typedef surface reports the addition.
    with_types = AbiSnapshot(
        library="libfoo.so.1", version="1", functions=funcs, typedefs={"other_t": "int"}
    )
    rich2 = AbiSnapshot(
        library="libfoo.so.1",
        version="2",
        functions=funcs,
        typedefs={"other_t": "int", "handle_t": "int"},
    )
    assert [
        c.symbol
        for c in _diff_typedefs(with_types, rich2)
        if c.kind is ChangeKind.TYPEDEF_ADDED
    ] == ["handle_t"]


def test_odr_duplicate_occurrences_stay_distinct_through_dedup() -> None:
    """Two occurrences of one new alias (same entity, same target, different
    TU) are two findings, and exact dedup keeps both."""
    from abicheck.compare.finding_dedup import _dedup_exact
    from abicheck.model.fact import Fact
    from abicheck.model.identity import Namespace, entity_id_for_typedef
    from abicheck.model.occurrence import OccurrenceId
    from abicheck.model.semantic_ir import CanonicalEntity, SemanticIR

    eid = entity_id_for_typedef((Namespace("ns"),), "Alias")
    new = SemanticIRIndex(
        SemanticIR(
            occurrences={
                OccurrenceId(eid, tu): CanonicalEntity(
                    canonical_spelling=Fact.present("int")
                )
                for tu in ("tu-a", "tu-b")
            }
        )
    )
    changes = diff_typedefs(
        _index({}),
        new,
        exclude_stdlib_namespaces=False,
        suppress_removed=False,
        is_non_abi_surface_type=_stdlib,
    )
    added = [c for c in changes if c.kind is ChangeKind.TYPEDEF_ADDED]
    assert sorted(c.disambiguator for c in added) == ["tu-a", "tu-b"]
    assert len(_dedup_exact(added)) == 2


_STAMPS = (
    "foo_version_1_2_3",
    "foo_version_2_version_1_2_3",
    "png_libpng_version_1_6_46",
    "png_libpng_version_1_6_47",
    "zlib_version_1_2_3",
)


@pytest.mark.parametrize(
    ("gone", "came"),
    [(g, c) for g in _STAMPS for c in _STAMPS if g != c],
)
def test_a_successor_is_hidden_exactly_when_the_rotation_is_reported(
    gone: str, came: str
) -> None:
    """Every stamped (removed, added) pair: the addition is suppressed iff the
    removal side reports TYPEDEF_VERSION_SENTINEL for the removed alias -- a
    rotation is never shown twice nor half-hidden."""
    changes = diff_typedefs(
        _index({gone: "char *"}),
        _index({came: "char *"}),
        exclude_stdlib_namespaces=False,
        suppress_removed=False,
        is_non_abi_surface_type=_stdlib,
    )
    kinds = {c.kind for c in changes}
    sentinel = ChangeKind.TYPEDEF_VERSION_SENTINEL in kinds
    assert (ChangeKind.TYPEDEF_ADDED in kinds) is not sentinel
    assert (ChangeKind.TYPEDEF_REMOVED in kinds) is not sentinel


def test_a_colliding_new_group_gets_the_removal_paths_disambiguators() -> None:
    """Two anonymous-scoped typedefs collide on one rendered alias with the
    same target and no source disambiguator: the added findings are
    disambiguated exactly as the mirror removal's, so their report ids differ."""
    from abicheck.compare.finding_identity import report_finding_id
    from abicheck.model.fact import Fact
    from abicheck.model.identity import Anonymous, entity_id_for_typedef
    from abicheck.model.occurrence import OccurrenceId
    from abicheck.model.semantic_ir import CanonicalEntity, SemanticIR

    ids = [
        OccurrenceId(entity_id_for_typedef((Anonymous("namespace", n),), "Alias"))
        for n in (0, 1)
    ]
    group = SemanticIRIndex(
        SemanticIR(
            occurrences={
                oid: CanonicalEntity(canonical_spelling=Fact.present("int"))
                for oid in ids
            }
        )
    )

    def run(old: SemanticIRIndex, new: SemanticIRIndex, kind: ChangeKind) -> list:
        changes = diff_typedefs(
            old,
            new,
            exclude_stdlib_namespaces=False,
            suppress_removed=False,
            is_non_abi_surface_type=_stdlib,
        )
        return [c for c in changes if c.kind is kind]

    added = run(_index({}), group, ChangeKind.TYPEDEF_ADDED)
    removed = run(group, _index({}), ChangeKind.TYPEDEF_REMOVED)
    assert len(added) == len(ids)
    assert sorted(c.disambiguator for c in added) == sorted(
        c.disambiguator for c in removed
    )
    assert len({report_finding_id(c) for c in added}) == len(ids)


def _exports(n: int) -> list:
    from abicheck.model import Function

    return [
        Function(name=f"f{i}", mangled=f"f{i}", return_type="int") for i in range(n)
    ]


@pytest.mark.parametrize(
    ("old_n", "kept", "extra", "suppressed"),
    [
        (100, 100, 0, True),
        (100, 100, 20, True),  # growth must not dilute retention
        (11, 11, 9, True),
        (100, 50, 0, False),  # most old exports gone: not a mere strip
        (100, 50, 200, False),
    ],
)
def test_addition_suppression_measures_retention_against_the_old_exports(
    old_n: int, kept: int, extra: int, suppressed: bool
) -> None:
    from abicheck.diff_types import _diff_typedefs
    from abicheck.model import Function

    old_funcs = _exports(old_n)
    new_funcs = old_funcs[:kept] + [
        Function(name=f"g{i}", mangled=f"g{i}", return_type="int") for i in range(extra)
    ]
    stripped = AbiSnapshot(
        library="libfoo.so.1", version="1", functions=old_funcs, elf_only_mode=True
    )
    rich = AbiSnapshot(
        library="libfoo.so.1", version="2", functions=new_funcs, typedefs={"h_t": "int"}
    )
    added = [
        c for c in _diff_typedefs(stripped, rich) if c.kind is ChangeKind.TYPEDEF_ADDED
    ]
    assert (added == []) is suppressed
