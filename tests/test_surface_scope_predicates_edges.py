# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Edge inputs of the ADR-096 scope predicates and the reparameterisation
matcher: every input below must leave the difference unexplained (False /
no signature), never crash, never match by accident."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.compare.surface_decl_scope import (
    is_hidden_unexported_declaration,
    is_unemitted_inline_instantiation,
)
from abicheck.compare.surface_delta import SurfaceDifference
from abicheck.compare.surface_reparam import (
    _split,
    is_reparam_successor,
    reparam_signatures,
)

_HIDDEN = {
    "visibility": "hidden",
    "binary_exported_fact": {"status": "present", "value": False},
}
_INLINE = {
    "is_inline_fact": {"status": "present", "value": True},
    "binary_exported_fact": {"status": "present", "value": False},
}
# ns::box<int>::get() const
_TEMPLATE_MEMBER = "_ZNK2ns3boxIiE3getEv"


def _diff(
    section: str, label: str, *, old: Any = None, new: Any = None, field: str = ""
) -> SurfaceDifference:
    return SurfaceDifference(("declarations", section, label), field, old, new)


@pytest.mark.parametrize(
    "diff",
    [
        _diff("functions", "f", old=_HIDDEN, new=_HIDDEN),  # both sides
        _diff("functions", "f"),  # neither side
        _diff("functions", "f", new=_HIDDEN, field="visibility"),  # a field
        _diff("functions", "f", new="not a record"),
        _diff("functions", "f", new={**_HIDDEN, "visibility": "default"}),
        _diff("types", "f", new=_HIDDEN),  # not a declaration section
        _diff(
            "variables",
            "v",
            new={
                **_HIDDEN,
                "in_public_contract_fact": {"status": "present", "value": True},
            },
        ),
        _diff("functions", "f", new={"visibility": "hidden"}),  # export unknown
    ],
)
def test_hidden_rule_needs_every_fact(diff: SurfaceDifference) -> None:
    assert not is_hidden_unexported_declaration(diff)


@pytest.mark.parametrize(
    "diff",
    [
        _diff("functions", _TEMPLATE_MEMBER, old=_INLINE, new=_INLINE),
        _diff("variables", _TEMPLATE_MEMBER, new=_INLINE),
        _diff("functions", _TEMPLATE_MEMBER, new="not a record"),
        _diff(
            "functions",
            _TEMPLATE_MEMBER,
            new={
                **_INLINE,
                "is_inline_fact": {"status": "not_collected", "value": None},
            },
        ),
        _diff(
            "functions",
            _TEMPLATE_MEMBER,
            new={
                **_INLINE,
                "binary_exported_fact": {"status": "present", "value": True},
            },
        ),
        _diff("functions", "plain_c_name", new=_INLINE),  # not mangled
        _diff("functions", "_ZN2ns3getEv", new=_INLINE),  # not a template
        _diff("functions", "", new=_INLINE),
    ],
)
def test_inline_rule_needs_a_template_instance(diff: SurfaceDifference) -> None:
    assert not is_unemitted_inline_instantiation(diff)


def test_inline_rule_positive_control() -> None:
    assert is_unemitted_inline_instantiation(
        _diff("functions", _TEMPLATE_MEMBER, new=_INLINE)
    )


@pytest.mark.parametrize("text", ["", "no_parens", "(int)", "f<(int)>"])
def test_split_without_a_top_level_parameter_list(text: str) -> None:
    assert _split(text) is None


def test_split_ignores_parentheses_inside_template_arguments() -> None:
    key, params = _split("ns::f<g(int)>(long) const")  # type: ignore[misc]
    assert params == "(long)"
    assert key[-1].startswith("f")


def test_split_unclosed_list_keeps_the_rest() -> None:
    split = _split("ns::f(int")
    assert split is not None and split[1] == "(int"


def _change(kind: str, symbol: str, new: Any) -> SimpleNamespace:
    return SimpleNamespace(kind=kind, symbol=symbol, new_value=new)


def test_reparam_signatures_skips_unusable_changes() -> None:
    changes = [
        _change("func_added", "_ZN2ns1fEi", "(long)"),  # other kind
        _change("func_params_changed", "plain", "(long)"),  # not mangled
        _change("func_params_changed", "", "(long)"),
        _change("func_params_changed", "_ZN2ns1fEi", None),  # no new list
    ]
    assert reparam_signatures(changes) == frozenset()


def test_reparam_successor_rejects_non_additions_and_short_entities() -> None:
    sigs = reparam_signatures([_change("func_params_changed", "_ZN2ns1fEi", "(long)")])
    assert sigs
    added = "_ZN2ns1fEl"
    assert is_reparam_successor(_diff("functions", added, new={}), sigs)
    assert not is_reparam_successor(_diff("functions", added, old={}, new={}), sigs)
    assert not is_reparam_successor(_diff("functions", added, new={}, field="x"), sigs)
    assert not is_reparam_successor(
        SurfaceDifference(("declarations", "functions"), "", None, {}), sigs
    )
    assert not is_reparam_successor(_diff("types", added, new={}), sigs)
    assert not is_reparam_successor(_diff("functions", "plain", new={}), sigs)
    assert not is_reparam_successor(_diff("functions", added, new={}), frozenset())
