# SPDX-License-Identifier: Apache-2.0
"""Build source evidence for a public typedef in a Clang replay."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...extract.headers.clang.typedefs import typedef_underlying
from ..model import LayerConfidence
from ..source_abi import RECORD_ALIAS_TARGET, SourceAbiTu, SourceEntity
from .clang_node_predicates import _location
from .clang_nodes import _entity_names, _entity_ownership, _hash, _node_line, _qualified

if TYPE_CHECKING:
    from .clang_node_predicates import _ClassifyContext


def emit_typedef(
    node: dict[str, Any],
    ctx: _ClassifyContext,
    tu: SourceAbiTu,
    scope: list[str],
    file: str,
) -> None:
    """Emit a public typedef/alias entity so a target change is detectable (D6).

    A bare typedef leaves no exported symbol of its own, so an underlying-type
    change is invisible to L0/L1 unless some other declaration's signature
    happens to spell it. Recording the alias and its underlying type lets the
    source diff flag ``public_typedef_target_changed`` (ADR-030 follow-up #3).
    """
    visibility, origin, public = ctx.classify(file)
    if not public:
        return
    underlying = typedef_underlying(node)
    if not underlying:
        return
    name = _qualified(scope, str(node.get("name", "")))
    record_target = ctx.record_alias_targets.get(str(node.get("id", "")))
    tu.types.append(
        SourceEntity(
            id=_hash("typedef", name, underlying),
            kind="typedef",
            qualified_name=name,
            type_hash=_hash("typedef-target", underlying),
            value=underlying,
            relations={RECORD_ALIAS_TARGET: record_target} if record_target else {},
            names=_entity_names(name),
            ownership=_entity_ownership(visibility, origin),
            source_location=_location(file, _node_line(node), origin),
            visibility=visibility,
            api_relevant=True,
            confidence=LayerConfidence.HIGH,
        )
    )
