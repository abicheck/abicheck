"""The hot per-entity wire producers emit their keys in canonical (sorted)
order, so the write path's `canonical_form_shared` reuses each dict instead
of rebuilding it -- on a 22k-occurrence snapshot those rebuilds were most of
the walk. Oracle: `canonical_form_shared(x) is x`, i.e. the canonicalizer
itself finds nothing to change, independent of the producers' code."""

from __future__ import annotations

import pytest

from abicheck.model.fact import Fact
from abicheck.model.identity import (
    Anonymous,
    InlineNamespace,
    LocalToFunction,
    Namespace,
    Record,
    entity_id_for_type,
)
from abicheck.storage.canonical import canonical_form_shared
from abicheck.storage.entity_ids import domain_entity_id_to_dto
from abicheck.storage.semantic_ir_codec import _fact_to_dict


def _assert_self_canonical(doc: object) -> None:
    assert canonical_form_shared(doc) is doc


_OWNER = entity_id_for_type((Namespace("ns"),), "Owner")

_SCOPES = [
    (),
    (Namespace("a"),),
    (Record("R", access="public"),),
    (InlineNamespace("v1", version_tag="1"),),
    (Anonymous("namespace", 0),),
    (LocalToFunction(owner=_OWNER, block_ordinal=2),),
    (Namespace("a"), Record("B"), Anonymous("struct", 3)),
]


@pytest.mark.parametrize("scope", _SCOPES, ids=range(len(_SCOPES)))
def test_entity_id_dto_is_already_canonical(scope: tuple[object, ...]) -> None:
    _assert_self_canonical(domain_entity_id_to_dto(entity_id_for_type(scope, "T")))


@pytest.mark.parametrize(
    "fact",
    [
        Fact.present("int"),
        Fact.present(("a", "b"), "note"),
        Fact.present("x", producer="castxml"),
        Fact.partial("y", "d1", "d2", producer="dwarf"),
        Fact.failed("boom"),
    ],
)
def test_semantic_ir_fact_dict_is_already_canonical(fact: Fact[object]) -> None:
    _assert_self_canonical(_fact_to_dict(fact))
