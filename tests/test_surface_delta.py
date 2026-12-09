"""ADR-096 S1: the structural surface diff records every surface difference,
matches records by identity (never by position) and drops only declared noise."""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare.surface_delta import (
    CODE_SYMBOL_NOISE_FIELDS,
    NOISE_FIELDS,
    SurfaceDifference,
    entity_names,
    surface_differences,
)


def _doc(**sections: dict) -> dict:
    return {
        "sections": {name: {"payload": payload} for name, payload in sections.items()}
    }


def _fn(mangled: str, ret: str = "int", **extra: object) -> dict:
    return {"mangled": mangled, "name": mangled, "return_type": ret, **extra}


FUNCS = [_fn("_Z1av"), _fn("_Z1bv", "long"), _fn("_Z1cv", "void")]


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_reordering_records_is_never_a_difference(order: tuple[int, ...]) -> None:
    old = _doc(declarations={"functions": FUNCS})
    new = _doc(declarations={"functions": [FUNCS[i] for i in order]})
    assert surface_differences(old, new) == []


@pytest.mark.parametrize(
    ("new_funcs", "expected"),
    [
        # one field changed on one record
        (
            [FUNCS[0], _fn("_Z1bv", "short"), FUNCS[2]],
            [(("declarations", "functions", "_Z1bv"), "return_type", "long", "short")],
        ),
        # a record removed
        (
            [FUNCS[0], FUNCS[2]],
            [(("declarations", "functions", "_Z1bv"), "", FUNCS[1], None)],
        ),
        # a record added
        (
            [*FUNCS, _fn("_Z1dv")],
            [(("declarations", "functions", "_Z1dv"), "", None, _fn("_Z1dv"))],
        ),
        # a field added on a record
        (
            [FUNCS[0], FUNCS[1], _fn("_Z1cv", "void", noexcept=True)],
            [(("declarations", "functions", "_Z1cv"), "noexcept", None, True)],
        ),
    ],
)
def test_each_difference_is_recorded_once_with_its_entity(
    new_funcs: list, expected: list
) -> None:
    diffs = surface_differences(
        _doc(declarations={"functions": FUNCS}),
        _doc(declarations={"functions": new_funcs}),
    )
    assert [(d.entity, d.field_path, d.old, d.new) for d in diffs] == expected


def test_kind_follows_presence_on_each_side() -> None:
    assert SurfaceDifference(("s",), "f", None, 1).kind == "added"
    assert SurfaceDifference(("s",), "f", 1, None).kind == "removed"
    assert SurfaceDifference(("s",), "f", 1, 2).kind == "changed"


@pytest.mark.parametrize("noise", sorted(NOISE_FIELDS))
def test_declared_noise_fields_are_ignored_at_any_depth(noise: str) -> None:
    old = _doc(declarations={"functions": [_fn("_Z1av", **{noise: "old"})], noise: 1})
    new = _doc(declarations={"functions": [_fn("_Z1av", **{noise: "new"})], noise: 2})
    assert surface_differences(old, new) == []


def test_every_noise_field_carries_a_reason() -> None:
    for table in (NOISE_FIELDS, CODE_SYMBOL_NOISE_FIELDS):
        assert all(reason.strip() for reason in table.values())


def test_a_field_no_detector_reads_is_still_compared() -> None:
    old = _doc(declarations={"functions": [_fn("_Z1av", nodiscard=False)]})
    new = _doc(declarations={"functions": [_fn("_Z1av", nodiscard=True)]})
    [d] = surface_differences(old, new)
    assert (d.field_path, d.old, d.new) == ("nodiscard", False, True)


def test_dotted_extension_names_are_matched_against_noise() -> None:
    def ext(digest: str) -> dict:
        return {
            "sections": {
                "binary": {
                    "payload": {},
                    "extensions": {"abicheck.binary_sha256": digest},
                }
            }
        }

    assert surface_differences(ext("a"), ext("b")) == []


@pytest.mark.parametrize(
    ("sym_type", "size_counts"),
    [
        ("func", False),
        ("FUNC", False),
        ("ifunc", False),
        ("object", True),
        ("tls", True),
    ],
)
def test_symbol_size_is_noise_only_on_code(sym_type: str, size_counts: bool) -> None:
    def sym(size: int) -> dict:
        return _doc(
            binary={
                "elf": {"symbols": [{"name": "s", "sym_type": sym_type, "size": size}]}
            }
        )

    assert bool(surface_differences(sym(8), sym(16))) is size_counts


def test_unkeyed_lists_compare_as_multisets() -> None:
    old = _doc(binary={"elf": {"needed": ["libc.so.6", "libm.so.6"]}})
    same = _doc(binary={"elf": {"needed": ["libm.so.6", "libc.so.6"]}})
    grown = _doc(binary={"elf": {"needed": ["libm.so.6", "libc.so.6", "libz.so.1"]}})
    assert surface_differences(old, same) == []
    [d] = surface_differences(old, grown)
    assert (d.entity, d.field_path) == (("binary",), "elf.needed")


def test_a_section_missing_on_one_side_shows_as_added() -> None:
    new = _doc(types={"types": [{"name": "S", "size_bits": 32}]})
    [d] = surface_differences(_doc(), new)
    assert d.kind == "added" and d.entity == ("types", "types", "S")


def test_non_surface_sections_are_not_compared() -> None:
    old = _doc(provenance={"created_at": "x"}, debug={"ast_producer": "castxml"})
    new = _doc(provenance={"created_at": "y"}, debug={"ast_producer": "clang"})
    assert surface_differences(old, new) == []


def test_entity_id_records_are_labelled_by_scope_and_leaf() -> None:
    def rec(size: int) -> dict:
        return {
            "entity_id": {"kind": "record", "scope": ["ns"], "leaf_name": "S"},
            "size_bits": size,
        }

    [d] = surface_differences(
        _doc(types={"types": [rec(8)]}), _doc(types={"types": [rec(16)]})
    )
    assert d.entity == ("types", "types", "record:ns::S")
    assert {"record:ns::S", "ns::S", "S"} <= entity_names(d)


@pytest.mark.parametrize(
    ("label", "owner"),
    [
        ("__abicheck_ctor__ns::T(const T&)", "ns::T"),
        ("__abicheck_ctor__T()", "T"),
        ("~ns::inner::T", "ns::inner::T"),
    ],
)
def test_special_members_name_their_owning_record(label: str, owner: str) -> None:
    d = SurfaceDifference(("declarations", "functions", label), "", None, {})
    assert owner in entity_names(d)


def test_name_keyed_maps_expose_the_entity_from_the_field_path() -> None:
    old = _doc(declarations={"typedefs": {"handle_t": "int"}})
    new = _doc(declarations={"typedefs": {"handle_t": "long"}})
    [d] = surface_differences(old, new)
    assert "handle_t" in entity_names(d)
