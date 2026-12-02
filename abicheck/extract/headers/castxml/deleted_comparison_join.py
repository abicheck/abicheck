# SPDX-License-Identifier: Apache-2.0
"""Restore CastXML omissions backed by a Clang comparison declaration."""

from __future__ import annotations

from xml.etree.ElementTree import Element

from ....model import Fact, Function
from ....model.source_contract_evidence import CASTXML_DELETED_COMPARISON
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..clang.context import _Decl
from ..clang.functions import parse_functions as parse_clang_functions
from ..scope_segments import record_segment
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name
from .scope import scope_path


def restore_deleted_comparisons(
    ctx: CastxmlParserContext, functions: list[Function]
) -> list[Function]:
    rows = ctx.clang_semantics.deleted_comparisons
    if not rows:
        return functions
    declared = {fn.mangled for fn in functions}
    owners: dict[str, Element | None] = {}
    for record in ctx.record_els:
        if record.tag not in {"Struct", "Class"} or record.get("incomplete") == "1":
            continue
        if decl_is_public(ctx, record):
            name = qualified_name(ctx, record)
            owners[name] = None if name in owners else record

    entries = []
    for scope, file, node in rows:
        if node["mangledName"] in declared:
            continue
        owner = owners.get("::".join(scope))
        if (
            owner is None
            or classify_origin(
                file,
                ctx.pub_header_segs,
                ctx.pub_dir_segs,
                have_public_set=ctx.have_public_set,
            )
            is not ScopeOrigin.PUBLIC_HEADER
        ):
            continue
        entries.append(
            _Decl(
                node,
                tuple(scope),
                file,
                "public",
                in_friend=node["kind"] == "FunctionDecl",
                scope_path=(*scope_path(ctx, owner), record_segment(scope[-1])),
            )
        )
    additions = parse_clang_functions(
        entries,
        exported_dynamic=ctx.exported_dynamic,
        exported_static=ctx.exported_static,
        virtual_mangled_names=frozenset(),
        target_triple=ctx.target_triple,
        default_value=lambda parameter: None,
        no_binary_evidence=ctx.no_binary_evidence,
    )
    for fn in additions:
        fn.declared_in_headers_fact = Fact.present(
            True, producer=CASTXML_DELETED_COMPARISON
        )
    return [*functions, *additions]
