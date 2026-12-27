# SPDX-License-Identifier: Apache-2.0
"""A concept, and a template it constrains, that moved behind its old name."""

from __future__ import annotations

import json

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, source_name_table as keys

_ID = '[["type-param-0", ["type-param-0"], ""]]'
_HEAD = '[[["type-param-0", ["type-param-0"], ""], [{"kind": "type", "named": true}], null]]'


def _side(
    space: str, body: str, concept: str, offered: tuple[str, ...] = ()
) -> AbiSnapshot:
    """``concept I`` and ``template <concept T> T id(T)`` in *space*, with
    *offered* named from ``a`` by using-declarations."""
    rows = {
        keys.SCOPE_NAMES_MODELLED: "",
        keys.EVALUATION_MODELLED: "",
        keys.TEMPLATES_MODELLED: keys.HEADS_MODELLED,
        f"{keys.TEMPLATE_FUNCTION}{space}::id": _ID,
        f"{keys.TYPED_HEAD}function {space}::id": _HEAD,
    }
    for leaf in offered:
        rows[f"{keys.SCOPE_NAME}a::{leaf}"] = json.dumps([f"{space}::{leaf}"])
    signature = "(type-param-0 (type-param-0))"
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        cxx_source_names=rows,
        cxx_concept_constraints={
            f"concept {space}::I": body,
            f"template {space}::id{signature}": f"conj:ref:{space}::{concept}@args",
        },
    )


@pytest.mark.parametrize("body", ["conj:one", "conj:one,two", "opaque text"])
@pytest.mark.parametrize(
    ("new_body", "concept", "offered", "gone"),
    [
        (None, "I", ("I", "id"), set()),
        (None, "I", ("id",), {"a::I"}),
        ("conj:other", "I", ("I", "id"), {"a::I", "a::id"}),
        ("other text", "I", ("I", "id"), {"a::I", "a::id"}),
        (None, "Other", ("I", "id"), {"a::id"}),
    ],
    ids=["same", "concept_gone", "other_atoms", "other_text", "other_concept"],
)
def test_a_moved_concept_is_kept_by_its_definition(
    body: str,
    new_body: str | None,
    concept: str,
    offered: tuple[str, ...],
    gone: set[str],
) -> None:
    old = _side("a", body, "I")
    new = _side("b", new_body or body, concept, offered)
    result = compare(old, new)
    kinds = {"concept_removed", "inline_function_removed"}
    found = [c for c in result.changes if c.kind.value in kinds]
    assert {c.symbol for c in found if c.effective_verdict is None} == gone
