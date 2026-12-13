# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""``FIELD_POINTEE_QUALIFIER_CHANGED``: a struct/union field keeps its
indirection but gains or loses const/volatile behind it (libuv 1.51 -> 1.52,
``uv_cpu_info_s::model``: ``char *`` -> ``const char *``).

The oracle is a hand-written table of each spelling's indirection shape and
pointee qualifiers, not the implementation's spelling parser.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compare.finding_identity import report_canonical_finding_id
from abicheck.model import AbiSnapshot, RecordType, TypeField
from abicheck.model.fact import Fact

# spelling -> (indirection shape, {(qualifier, pointee level)}); level 0 is the
# innermost pointee. Top-level qualifiers of the field itself are excluded.
_DOMAIN: dict[str, tuple[str, frozenset[tuple[str, int]]]] = {
    "char *": ("*", frozenset()),
    "const char *": ("*", frozenset({("const", 0)})),
    "volatile char *": ("*", frozenset({("volatile", 0)})),
    "const volatile char *": ("*", frozenset({("const", 0), ("volatile", 0)})),
    "char &": ("&", frozenset()),
    "const char &": ("&", frozenset({("const", 0)})),
    "char **": ("**", frozenset()),
    "const char **": ("**", frozenset({("const", 0)})),
    "char * const *": ("**", frozenset({("const", 1)})),
    # Grouped declarators: a pointer/reference to an array, as clang spells
    # it. The array bound and element base type belong to the shape.
    "char (*)[2]": ("(*)[2]", frozenset()),
    "const char (*)[2]": ("(*)[2]", frozenset({("const", 0)})),
    "volatile char (*)[2]": ("(*)[2]", frozenset({("volatile", 0)})),
    "char (* const)[2]": ("(*)[2]", frozenset()),  # top-level const only
    "const char (*)[3]": ("(*)[3]", frozenset({("const", 0)})),
    "int (*)[2]": ("int (*)[2]", frozenset()),
    "char (&)[2]": ("(&)[2]", frozenset()),
    "const char (&)[2]": ("(&)[2]", frozenset({("const", 0)})),
}

_PAIRS = [(a, b) for a, b in itertools.permutations(_DOMAIN, 2)]


def _snap(
    version: str, field_type: str, *, union: bool = False, header: bool = False, **kw
) -> AbiSnapshot:
    if header:
        kw.setdefault("from_headers", True)
    rec = RecordType(
        name="uv_cpu_info_s",
        kind="union" if union else "struct",
        size_bits=64,
        fields=[TypeField("model", field_type, 0)],
        is_union=union,
        **({"source_header_fact": Fact.present("uv.h")} if header else {}),
    )
    return AbiSnapshot(library="libuv.so", version=version, types=[rec], **kw)


def _changes(old: str, new: str, **kw):
    return compare(_snap("1", old, **kw), _snap("2", new, **kw)).changes


@pytest.mark.parametrize(("old", "new"), _PAIRS)
def test_pointee_qualifier_matrix(old: str, new: str) -> None:
    (shape_o, q_o), (shape_n, q_n) = _DOMAIN[old], _DOMAIN[new]
    changes = _changes(old, new)
    kinds = {c.kind for c in changes}
    expected = shape_o == shape_n and q_o != q_n
    assert (ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED in kinds) is expected
    if expected:
        # Layout is unchanged: never a field *type* change.
        assert ChangeKind.TYPE_FIELD_TYPE_CHANGED not in kinds
        (hit,) = [
            c for c in changes if c.kind == ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED
        ]
        assert (hit.old_value, hit.new_value) == (old, new)
        assert "model" in hit.description


@pytest.mark.parametrize(
    ("old", "new"), [("char *", "const char *"), ("const char *", "char *")]
)
def test_both_directions_are_api_break(old: str, new: str) -> None:
    result = compare(_snap("1", old, header=True), _snap("2", new, header=True))
    assert result.verdict == Verdict.API_BREAK


@pytest.mark.parametrize(
    ("old", "new"), [("char *", "const char *"), ("const char *", "char *")]
)
def test_binary_only_evidence_is_capped_at_risk(old: str, new: str) -> None:
    """ADR-084: debug info alone cannot back a source-contract claim."""
    result = compare(_snap("1", old), _snap("2", new))
    kinds = {c.kind for c in result.changes}
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED in kinds
    assert result.verdict == Verdict.COMPATIBLE_WITH_RISK


@pytest.mark.parametrize(
    ("old", "new"), [("char *", "const char *"), ("const char **", "char **")]
)
def test_union_fields_are_covered(old: str, new: str) -> None:
    kinds = {c.kind for c in _changes(old, new, union=True)}
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED in kinds
    assert ChangeKind.UNION_FIELD_TYPE_CHANGED not in kinds


def test_stale_cv_facts_stand_down() -> None:
    stale = frozenset({"header_cv"})
    old = _snap("1", "char *", stale_fact_families=stale)
    new = _snap("2", "const char *")
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED not in {
        c.kind for c in compare(old, new).changes
    }


def test_by_value_const_is_field_became_const_only() -> None:
    old = AbiSnapshot(
        library="l.so",
        version="1",
        types=[
            RecordType(
                name="S",
                kind="struct",
                size_bits=32,
                fields=[TypeField("v", "int", 0, is_const=False)],
            )
        ],
    )
    new = AbiSnapshot(
        library="l.so",
        version="2",
        types=[
            RecordType(
                name="S",
                kind="struct",
                size_bits=32,
                fields=[TypeField("v", "int", 0, is_const=True)],
            )
        ],
    )
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.FIELD_BECAME_CONST in kinds
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED not in kinds


def test_top_level_pointer_const_is_not_a_pointee_change() -> None:
    kinds = {c.kind for c in _changes("char *", "char * const")}
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED not in kinds


@pytest.mark.parametrize(
    ("old", "new"), [("char *", "int *"), ("const char *", "const int *")]
)
def test_different_pointee_type_is_a_type_change(old: str, new: str) -> None:
    kinds = {c.kind for c in _changes(old, new)}
    assert ChangeKind.TYPE_FIELD_TYPE_CHANGED in kinds
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED not in kinds


def test_identical_reports_nothing() -> None:
    assert not _changes("const char *", "const char *")


def test_surface_coverage_credits_the_field_type_difference() -> None:
    """ADR-096's coverage map: the finding explains the field-type delta, so
    the opt-in residual pass leaves no unclassified surface change behind."""
    old, new = _snap("1", "char *"), _snap("2", "const char *")
    kinds = {c.kind for c in compare(old, new, surface_residual=True).changes}
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED in kinds
    assert ChangeKind.UNCLASSIFIED_SURFACE_CHANGE not in kinds


@pytest.mark.parametrize(
    ("old", "new"),
    [("char (*)[2]", "int (*)[2]"), ("char (*)[2]", "const char (*)[3]")],
)
def test_grouped_array_type_change_is_not_a_pointee_change(old: str, new: str) -> None:
    """A different element type or bound behind the grouped declarator is a
    genuine field type change, never hidden as a qualifier change."""
    kinds = {c.kind for c in _changes(old, new)}
    assert ChangeKind.TYPE_FIELD_TYPE_CHANGED in kinds
    assert ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED not in kinds


def _finding_ids(old: str, new: str, field: str = "model") -> list[str]:
    def snap(v: str, t: str) -> AbiSnapshot:
        rec = RecordType(
            name="uv_cpu_info_s",
            kind="struct",
            size_bits=64,
            fields=[TypeField(field, t, 0)],
        )
        return AbiSnapshot(library="libuv.so", version=v, types=[rec])

    return [
        report_canonical_finding_id(c)
        for c in compare(snap("1", old), snap("2", new)).changes
        if c.kind == ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED
    ]


def test_finding_id_is_stable_across_backend_spellings() -> None:
    """CastXML spells ``char const*``, clang ``const char *``: one finding."""
    castxml = _finding_ids("char*", "char const*")
    clang = _finding_ids("char *", "const char *")
    assert len(castxml) == 1
    assert castxml == clang


@pytest.mark.parametrize("new", ["volatile const char *", "const volatile char *"])
def test_finding_id_ignores_overlapping_spellings(new: str) -> None:
    """The new canonical form can contain the old side's raw spelling
    (``const char *`` inside ``volatile const char *``); the description is
    rewritten in one pass, so the id does not depend on the old spelling."""
    ids = {tuple(_finding_ids(old, new)) for old in ("const char *", "char const *")}
    assert len(ids) == 1


def test_finding_id_keeps_field_and_direction_distinct() -> None:
    gained = _finding_ids("char *", "const char *")
    assert gained != _finding_ids("const char *", "char *")
    assert gained != _finding_ids("char *", "const char *", field="name")
