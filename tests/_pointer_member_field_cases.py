# SPDX-License-Identifier: Apache-2.0
"""Compiler cases shared by schedule and live/saved member-pointer tests."""

import pytest

from abiforge.run.pointer_valued_member_fields import CallbackLookup, Variation

QUALIFIED_REPLAYS = [
    pytest.param(Variation.OWNER, "", id="owner-value"),
    pytest.param(Variation.OWNER, "&", id="owner-lvalue"),
    pytest.param(Variation.DEPTH, "", id="depth-value"),
    pytest.param(Variation.DEPTH, "&", id="depth-lvalue"),
    pytest.param(Variation.QUALIFICATION, "", id="qualification-value"),
    pytest.param(Variation.QUALIFICATION, "&", id="qualification-lvalue"),
    pytest.param(Variation.QUALIFICATION, "const &", id="qualification-const-lvalue"),
    pytest.param(Variation.CALLBACK, "", id="callback-value"),
    pytest.param(Variation.CALLBACK, "&", id="callback-lvalue"),
    pytest.param(Variation.NAMESPACED_CALLBACK, "", id="namespaced-callback-value"),
    pytest.param(Variation.NAMESPACED_CALLBACK, "&", id="namespaced-callback-lvalue"),
]
REPLAYS = [
    pytest.param(*case.values, CallbackLookup.QUALIFIED, id=case.id)
    for case in QUALIFIED_REPLAYS
] + [
    pytest.param(
        Variation.NAMESPACED_CALLBACK,
        indirection,
        lookup,
        id=f"{lookup.value}-{transport}",
    )
    for lookup in CallbackLookup
    if lookup is not CallbackLookup.QUALIFIED
    for transport, indirection in (("value", ""), ("lvalue", "&"))
]
