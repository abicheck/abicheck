# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Contract of the root-type matching primitives in ``diff_filtering``.

``_root_pattern`` (one type name as a whole-identifier regex),
``match_root_type`` (which root type a derived finding names) and
``root_type_name`` (the type a finding is about). The oracle for the
pattern is an independent token scan, never the regex under test.
"""

from __future__ import annotations

import re

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.compare.finding_redundancy import (
    _compile_root_patterns,
    _root_pattern,
    match_root_type,
    root_type_name,
    split_redundant,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.identity import EntityId, EntityKind, Namespace, Record

_IDENT_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _whole_token_occurs(name: str, text: str) -> bool:
    """Independent oracle: *name* occurs with no identifier character on
    either side (``:`` is not an identifier character here)."""
    start = text.find(name)
    while start != -1:
        before = text[start - 1] if start else ""
        after = text[start + len(name)] if start + len(name) < len(text) else ""
        if before not in _IDENT_CHARS and after not in _IDENT_CHARS:
            return True
        start = text.find(name, start + 1)
    return False


_names = st.sampled_from(["Foo", "a.b", "Ctx", "ns::Ctx", "T1", "_x", "op+"])
_neighbours = st.sampled_from(
    ["", " ", "*", "&", "<", ">", ",", ":", "a", "Z", "0", "9", "_", ".", "+"]
)


@given(name=_names, left=_neighbours, right=_neighbours, pad=_neighbours)
@settings(max_examples=150, deadline=None)
def test_root_pattern_matches_exactly_whole_tokens(name, left, right, pad) -> None:
    text = f"{pad}{left}{name}{right}{pad}"
    assert bool(_root_pattern(name).search(text)) == _whole_token_occurs(name, text)


@pytest.mark.parametrize("edge", ["a", "z", "A", "Z", "0", "9", "_"])
def test_every_identifier_class_blocks_a_boundary(edge) -> None:
    pat = _root_pattern("Foo")
    assert not pat.search(f"{edge}Foo")
    assert not pat.search(f"Foo{edge}")
    assert pat.search("Foo")


def test_regex_metacharacters_in_a_name_are_literal() -> None:
    assert _root_pattern("a.b").search("a.b")
    assert not _root_pattern("a.b").search("axb")
    assert _root_pattern("op+").search("op+ ")
    assert not _root_pattern("op+").search("opp ")


def _change(**kw) -> Change:
    base = dict(
        kind=ChangeKind.FUNC_PARAMS_CHANGED,
        symbol="f",
        description="",
        old_value=None,
        new_value=None,
    )
    base.update(kw)
    return Change(**base)


_ROOTS = {"Config": _change(), "Data": _change()}


@pytest.mark.parametrize("precompiled", [True, False])
@pytest.mark.parametrize(
    ("kw", "expected"),
    [
        (dict(old_value="Config*", new_value="Config&"), "Config"),
        # the first root fails the both-sides check; the scan goes on to the next
        (dict(old_value="Data*", new_value="Data&"), "Data"),
        # both sides known: both must name the root
        (dict(old_value="Config*", new_value="Other*", description="Config"), None),
        (dict(old_value="Config*"), "Config"),
        (dict(new_value="Data*"), "Data"),
        (dict(description="field of Data changed"), "Data"),
        (dict(old_value="Config2*", new_value="Config2&"), None),
        (dict(description="nothing here"), None),
    ],
)
def test_match_root_type(kw, expected, precompiled) -> None:
    patterns = _compile_root_patterns(_ROOTS) if precompiled else None
    assert match_root_type(_change(**kw), _ROOTS, patterns) == expected


def test_match_root_type_falls_back_for_a_root_missing_from_the_patterns() -> None:
    partial = {"Config": re.compile("Config")}
    assert match_root_type(_change(new_value="Data*"), _ROOTS, partial) == "Data"


def test_match_root_type_uses_the_given_patterns() -> None:
    # A caller's precompiled pattern is authoritative for its name.
    never = {"Config": re.compile(r"(?!x)x"), "Data": re.compile(r"(?!x)x")}
    assert match_root_type(_change(new_value="Config*"), _ROOTS, never) is None


@pytest.mark.parametrize(
    ("symbol", "qualified", "kind", "expected"),
    [
        # qualified identity: the type itself, or the type plus a member
        ("ns::Type", "ns::Type", ChangeKind.TYPE_FIELD_ADDED, "ns::Type"),
        ("ns::Type::field", "ns::Type", ChangeKind.TYPE_FIELD_ADDED, "ns::Type"),
        ("ns::Type::field", "ns::Type", ChangeKind.TYPE_SIZE_CHANGED, "ns::Type"),
        # a mere string prefix is not the same type
        ("ns::TypeX::field", "ns::Type", ChangeKind.TYPE_FIELD_ADDED, "ns::TypeX"),
        # a qualified_name the symbol does not start with is ignored
        ("Other::field", "ns::Type", ChangeKind.TYPE_FIELD_ADDED, "Other"),
        ("Other", "ns::Type", ChangeKind.TYPE_SIZE_CHANGED, "Other"),
        # no qualified_name: the legacy rule
        ("Box::flags", None, ChangeKind.TYPE_FIELD_ADDED, "Box"),
        ("ns::Box", None, ChangeKind.TYPE_SIZE_CHANGED, "ns::Box"),
        ("Box", None, ChangeKind.TYPE_FIELD_ADDED, "Box"),
        ("Box", "", ChangeKind.TYPE_FIELD_ADDED, "Box"),
    ],
)
def test_root_type_name(symbol, qualified, kind, expected) -> None:
    c = _change(kind=kind, symbol=symbol, qualified_name=qualified)
    assert root_type_name(c) == expected


@pytest.mark.parametrize(
    ("old_type", "new_type", "depends_on_alias"),
    [
        ("first::Item", "published::first::Item", False),
        ("published::Other::Item", "published::Other::Item *", False),
        ("published::Selected::Item *", "::published::Selected::Item *", True),
        ("published::Selected::Item", "published::Selected::Item *", False),
    ],
)
def test_scoped_typedef_root_matches_its_own_spelling(
    old_type: str, new_type: str, depends_on_alias: bool
) -> None:
    alias = _change(
        kind=ChangeKind.TYPEDEF_BASE_CHANGED,
        symbol="Item",
        entity_id=EntityId(
            scope=(Namespace(name="published"), Record(name="Selected")),
            kind=EntityKind.TYPEDEF,
            leaf_name="Item",
        ),
    )
    parameter = _change(old_value=old_type, new_value=new_type)
    kept, redundant = split_redundant([alias, parameter])
    if depends_on_alias:
        assert kept == [alias]
        assert redundant == [parameter]
        assert parameter.caused_by_type == "published::Selected::Item"
    else:
        assert kept == [alias, parameter]
        assert redundant == []


_KIND = st.sampled_from(
    [
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ]
)
_ITEM = st.tuples(
    st.sampled_from(["", "const "]),
    st.sampled_from(["R", "ns::S", "int", "double"]),
    st.sampled_from(["", "*", "**", "&", "[3]"]),
)


def _spell(items, elaborated: bool = False) -> str:
    keyword = "struct " if elaborated else ""
    return ", ".join(
        cv + (keyword if name in ("R", "ns::S") else "") + name + suffix
        for cv, name, suffix in items
    )


@given(
    kind=_KIND,
    old=st.lists(_ITEM, min_size=1, max_size=3),
    new=st.lists(_ITEM, min_size=1, max_size=3),
    repeat=st.booleans(),
)
@settings(max_examples=300, deadline=None)
def test_a_root_only_absorbs_transitions_its_own_edit_explains(
    kind, old, new, repeat
) -> None:
    """Oracle: the structured parameter lists, never the spelling rule itself.

    A finding whose old and new lists differ in arity, indirection, cv or a
    neighbouring type is an edit of the function or variable, so it stays
    visible even when both sides name a type that changed as well.
    """
    if repeat:
        new = old
    root = _change(kind=ChangeKind.TYPE_SIZE_CHANGED, symbol="R")
    derived = _change(
        kind=kind, old_value=_spell(old), new_value=_spell(new, elaborated=True)
    )
    kept, redundant = split_redundant([root, derived])
    explained = old == new and any(name == "R" for _, name, _ in old)
    assert (redundant == [derived]) is explained
    assert kept == ([root] if explained else [root, derived])
