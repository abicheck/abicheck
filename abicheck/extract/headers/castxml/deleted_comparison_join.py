# SPDX-License-Identifier: Apache-2.0
"""Restore CastXML omissions backed by a Clang declaration."""

from __future__ import annotations

from os.path import realpath
from xml.etree.ElementTree import Element

from ....model import Fact, Function
from ....model.source_contract_evidence import (
    CASTXML_DELETED_COMPARISON,
    CASTXML_DELETED_METHOD,
)
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin, is_system_header
from ..clang.context import _Decl
from ..clang.functions import parse_functions as parse_clang_functions
from ..clang.literal_operators import is_literal_operator
from ..scope_segments import namespace_segment, record_segment
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name
from .scope import scope_path


def restore_deleted_declarations(
    ctx: CastxmlParserContext, functions: list[Function]
) -> list[Function]:
    rows = ctx.clang_semantics.deleted_declarations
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
    literals: list[_Decl] = []
    methods: set[str] = set()
    for scope, file, node in rows:
        if node["mangledName"] in declared:
            continue
        if is_literal_operator(node):
            if _library_file(ctx, file):
                path = tuple(namespace_segment(name) for name in scope)
                literals.append(
                    _Decl(node, tuple(scope), file, "public", scope_path=path)
                )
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
        if node["name"].isidentifier():
            owner_file = ctx.id_map.get(owner.get("file", ""))
            if owner_file is None or realpath(owner_file.get("name", "")) != realpath(
                file
            ):
                continue
            methods.add(node["mangledName"])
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
    additions = _parse(ctx, entries)
    for fn in additions:
        fn.declared_in_headers_fact = Fact.present(
            True,
            producer=CASTXML_DELETED_METHOD
            if fn.mangled in methods
            else CASTXML_DELETED_COMPARISON,
        )
    return [*functions, *additions, *_parse(ctx, literals)]


def _library_file(ctx: CastxmlParserContext, file: str) -> bool:
    if not is_system_header(file):
        return True
    return (
        classify_origin(
            file,
            ctx.pub_header_segs,
            ctx.pub_dir_segs,
            have_public_set=ctx.have_public_set,
        )
        is ScopeOrigin.PUBLIC_HEADER
    )


def _parse(ctx: CastxmlParserContext, entries: list[_Decl]) -> list[Function]:
    return parse_clang_functions(
        entries,
        exports=ctx.exports,
        export_lookups=ctx.export_lookups,
        virtual_mangled_names=frozenset(),
        target_triple=ctx.target_triple,
        default_value=lambda parameter: None,
    )
