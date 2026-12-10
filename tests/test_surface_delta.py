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


def test_name_keyed_maps_expose_the_entity_from_the_field_path() -> None:
    old = _doc(declarations={"typedefs": {"handle_t": "int"}})
    new = _doc(declarations={"typedefs": {"handle_t": "long"}})
    [d] = surface_differences(old, new)
    assert "handle_t" in entity_names(d)


def _stored_type(scope: tuple, leaf: str, size: int) -> dict:
    from abicheck.model.identity import entity_id_for_type
    from abicheck.storage.entity_ids import domain_entity_id_to_dto

    return {
        "entity_id": domain_entity_id_to_dto(entity_id_for_type(scope, leaf)),
        "size_bits": size,
    }


def test_stored_entity_id_scopes_are_labelled_as_cxx_spells_them() -> None:
    """The real stored scope shape (one tagged dict per segment) renders as
    ``ns::(anonymous namespace #0)::S`` -- never the dicts' ``repr`` -- so a
    finding naming the qualified type matches the difference."""
    from abicheck.model.identity import Anonymous, InlineNamespace, Namespace, Record

    cases = [
        ((Namespace("ns"),), "type:ns::S"),
        ((Namespace("ns"), Record("Outer")), "type:ns::Outer::S"),
        ((InlineNamespace("v1", "x"),), "type:v1::S"),
        (
            (Namespace("ns"), Anonymous("namespace", 0)),
            "type:ns::(anonymous namespace #0)::S",
        ),
        ((), "type:S"),
    ]
    for scope, label in cases:
        [d] = surface_differences(
            _doc(types={"types": [_stored_type(scope, "S", 8)]}),
            _doc(types={"types": [_stored_type(scope, "S", 16)]}),
        )
        assert d.entity == ("types", "types", label)
        assert {label.split(":", 1)[1], "S"} <= entity_names(d)
        assert "{" not in d.entity[2]


def test_two_anonymous_scopes_keep_distinct_labels() -> None:
    from abicheck.model.identity import Anonymous

    old = [_stored_type((Anonymous("namespace", i),), "S", 8) for i in (0, 1)]
    new = [_stored_type((Anonymous("namespace", i),), "S", 16) for i in (0, 1)]
    diffs = surface_differences(_doc(types={"types": old}), _doc(types={"types": new}))
    assert len({d.entity for d in diffs}) == 2


def _ext_doc(section: str, **extensions: object) -> dict:
    return {"sections": {section: {"payload": {}, "extensions": extensions}}}


@pytest.mark.parametrize(
    ("value", "expected_paths"),
    [
        # an entity-keyed map present on one side opens into one entry each
        (
            {"mylib::A": True, "mylib::B": False},
            [
                "extensions.abicheck.record_call_traits.mylib::A",
                "extensions.abicheck.record_call_traits.mylib::B",
            ],
        ),
        # nested entity-keyed maps open at any depth
        (
            {"functions": {"_Z1fv": True}, "records": {"R": True}},
            [
                "extensions.abicheck.record_call_traits.functions._Z1fv",
                "extensions.abicheck.record_call_traits.records.R",
            ],
        ),
        # present-but-empty is evidence ("observed: none"), absent is "not
        # collected": the evidence state differs, so each empty table shows
        (
            {"final": [], "unobserved": []},
            [
                "extensions.abicheck.record_call_traits.final",
                "extensions.abicheck.record_call_traits.unobserved",
            ],
        ),
        ({}, ["extensions.abicheck.record_call_traits"]),
    ],
)
@pytest.mark.parametrize("side", ["old", "new"])
def test_an_extension_on_one_side_opens_into_its_entries(
    value: dict, expected_paths: list[str], side: str
) -> None:
    present = _ext_doc("declarations", **{"abicheck.record_call_traits": value})
    absent = _ext_doc("declarations")
    old, new = (present, absent) if side == "old" else (absent, present)
    diffs = surface_differences(old, new)
    assert sorted(d.field_path for d in diffs) == expected_paths
    assert all(d.entity == ("declarations",) for d in diffs)


@pytest.mark.parametrize(
    ("label", "present", "absent"),
    [
        # a qualified name in a field path keeps its scope and gives its leaf
        ("mylib::task_group", {"mylib::task_group", "task_group"}, {":task_group"}),
        ("a::b::C", {"a::b::C", "C"}, {":b::C"}),
        # a kind-prefixed entity-id label strips the prefix only
        ("type:ns::S", {"type:ns::S", "ns::S", "S"}, {":S"}),
        # a destructor placeholder names the destructor, never the record
        ("~ns::T", {"~T"}, {"T", "ns::T"}),
    ],
)
def test_entity_names_split_only_a_kind_prefix(
    label: str, present: set[str], absent: set[str]
) -> None:
    names = entity_names(
        SurfaceDifference(("declarations", "functions", label), "", None, {})
    )
    assert present <= names
    assert not (absent & names)


@pytest.mark.parametrize("empty", [{}, []])
def test_an_empty_payload_table_and_an_absent_one_are_the_same(empty: object) -> None:
    # Outside extensions producers omit an empty table: no difference.
    present = {"sections": {"declarations": {"payload": {"typedefs": empty}}}}
    absent = {"sections": {"declarations": {"payload": {}}}}
    assert list(surface_differences(present, absent)) == []
    assert list(surface_differences(absent, present)) == []
