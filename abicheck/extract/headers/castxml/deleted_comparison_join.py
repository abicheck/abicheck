# SPDX-License-Identifier: Apache-2.0
"""Restore CastXML omissions backed by a Clang declaration."""

from __future__ import annotations

from os.path import realpath
from xml.etree.ElementTree import Element

from ....model import Fact, Function
from ....model.identity import Namespace
from ....model.source_contract_evidence import (
    CASTXML_DELETED_COMPARISON,
    CASTXML_DELETED_METHOD,
)
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..clang.context import _Decl, undecorated_symbol
from ..clang.deleted_comparisons import literal_operator
from ..clang.functions import parse_functions as parse_clang_functions
from ..scope_segments import record_segment
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name
from .scope import scope_path
from .specialization_names import inline_namespace_segments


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
            # CastXML elides inline namespaces. Only a member on this
            # record can supply the missing segments of Clang's owner.
            # Keep the exact qualified key and reject duplicate owners.
            if "<" not in name:
                *parents, leaf = name.split("::")
                segments = inline_namespace_segments(ctx, record, parents)
                name = "::".join((*segments, leaf))
            owners[name] = None if name in owners else record

    entries = []
    methods: set[str] = set()
    literals: set[str] = set()
    for scope, file, raw in rows:
        # The supplemental Clang AST may carry Mach-O decoration even
        # when CastXML supplied no triple. Join in its export namespace.
        node = {**raw, "mangledName": undecorated_symbol(raw)}
        if node["mangledName"] in declared:
            continue
        if (
            classify_origin(
                file,
                ctx.pub_header_segs,
                ctx.pub_dir_segs,
                have_public_set=ctx.have_public_set,
            )
            is not ScopeOrigin.PUBLIC_HEADER
        ):
            continue
        if literal_operator(node):
            literals.add(node["mangledName"])
            path = tuple(Namespace(name) for name in scope)
            entries.append(_Decl(node, tuple(scope), file, "", scope_path=path))
            continue
        owner = owners.get("::".join(scope))
        if owner is None:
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
    additions = parse_clang_functions(
        entries,
        exports=ctx.exports,
        export_lookups=ctx.export_lookups,
        virtual_mangled_names=frozenset(),
        target_triple=ctx.target_triple,
        default_value=lambda parameter: None,
    )
    for fn in additions:
        if fn.mangled in literals:
            continue
        fn.declared_in_headers_fact = Fact.present(
            True,
            producer=CASTXML_DELETED_METHOD
            if fn.mangled in methods
            else CASTXML_DELETED_COMPARISON,
        )
    return [*functions, *additions]
