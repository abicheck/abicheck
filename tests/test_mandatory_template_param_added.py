# SPDX-License-Identifier: Apache-2.0
"""``MANDATORY_TEMPLATE_PARAM_ADDED``: what the argument counts of uses can prove."""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker_policy import ChangeKind
from abicheck.compare.template_pattern_arity import (
    detect_mandatory_template_param_added,
)
from abicheck.model import AbiSnapshot
from tests.test_diff_templates import _fn, _rec, _rec_public, _snap


class TestMandatoryTemplateParamAdded:
    def test_arity_grew(self) -> None:
        old = _header_snap(funcs=[_fn("Foo<int>")])
        new = _header_snap(funcs=[_fn("Foo<int, char>")])
        changes = detect_mandatory_template_param_added(old, new)
        assert len(changes) == 1
        assert changes[0].kind == ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED
        assert changes[0].symbol == "Foo"

    def test_arity_stable_no_finding(self) -> None:
        # Library kept a Foo<int> instantiation alive, so the heuristic
        # cannot tell a new defaulted param from a mandatory one.
        old = _header_snap(funcs=[_fn("Foo<int>")])
        new = _header_snap(funcs=[_fn("Foo<int>"), _fn("Foo<int, char>")])
        assert detect_mandatory_template_param_added(old, new) == []

    def test_works_for_types(self) -> None:
        old = _header_snap(types=[_rec("Bar<int>")])
        new = _header_snap(types=[_rec("Bar<int, float>")])
        changes = detect_mandatory_template_param_added(old, new)
        assert len(changes) == 1
        # RecordType carries no visibility field, and this type's origin
        # defaults to ScopeOrigin.UNKNOWN (no -H/--header scoping used)
        # — no reliable signal in that (common) case.
        assert changes[0].public_reachable is False
        assert changes[0].reachability_kind is None

    def test_public_header_type_is_reachable(self) -> None:
        """Codex review: RecordType.origin == ScopeOrigin.PUBLIC_HEADER (set
        only under ADR-024's opt-in -H/--header scoping) IS a reliable
        public-reachability signal, unlike the default ScopeOrigin.UNKNOWN
        case above."""
        old = _header_snap(types=[_rec_public("Bar<int>")])
        new = _header_snap(types=[_rec_public("Bar<int, float>")])
        changes = detect_mandatory_template_param_added(old, new)
        assert len(changes) == 1
        assert changes[0].public_reachable is True
        assert changes[0].reachability_kind == "direct_public_symbol"


def _header_snap(**kw: object) -> AbiSnapshot:
    snap = _snap(**kw)
    snap.from_headers = True
    return snap


@pytest.mark.parametrize("made", ["function", "type"])
@pytest.mark.parametrize("headers", list(itertools.product([False, True], repeat=2)))
@pytest.mark.parametrize(
    ("before", "after"), [("int", "int, char"), ("int, char", "int, char, long")]
)
def test_instantiations_alone_never_prove_a_mandatory_parameter(
    made: str, headers: tuple[bool, bool], before: str, after: str
) -> None:
    """``f<int>`` that became ``f<int, char>`` fits a parameter with a default
    as well, and nothing but a header tells the two apart."""
    sides = []
    for args, from_headers in zip((before, after), headers, strict=True):
        name = f"api::Foo<{args}>"
        side = (
            _snap(funcs=[_fn(name)])
            if made == "function"
            else _snap(types=[_rec(name)])
        )
        side.from_headers = from_headers
        sides.append(side)
    found = detect_mandatory_template_param_added(*sides)
    assert bool(found) is all(headers)
