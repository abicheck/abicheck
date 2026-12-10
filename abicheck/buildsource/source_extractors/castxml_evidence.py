# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Translate CastXML's native source graph and macro inventory for L4 replay."""

from __future__ import annotations

from os.path import abspath
from pathlib import Path
from typing import Any, Protocol
from xml.etree.ElementTree import Element

from ...extract.headers.castxml.context import CastxmlParserContext
from ...extract.headers.castxml.location import qualified_name, source_location
from ..source_abi import SourceEntity
from .clang_macros import macro_entities

SOURCE_CONTRACTS = "--castxml-source-contracts=1"
HEADER_GRAPH = "--castxml-header-graph=1"
GRAPH_PRODUCER = "castxml-native-graph"


def _absolute(file: str, directory: str) -> str:
    if not file or file.startswith("<"):
        return ""
    path = Path(file)
    return abspath(Path(directory) / path)


def macro_inventory(
    root: Element, public_roots: list[str], directory: str
) -> list[SourceEntity]:
    files = {el.get("id"): el.get("name", "") for el in root.iterfind("File")}
    definitions: dict[str, tuple[str, str, str]] = {}
    for el in root.iterfind("Macro"):
        name = el.get("name")
        file = _absolute(files.get(el.get("file"), ""), directory)
        if not name or not file:
            continue
        body = " ".join(t.get("spelling", "") for t in el.iterfind("Token"))
        form = f"{el.get('kind', 'object')}-like"
        if form == "function-like":
            params = [p.get("name", "") for p in el.iterfind("Parameter")]
            if el.get("variadic") == "c99":
                if params[-1:] != ["__VA_ARGS__"]:
                    params.append("...")
                else:
                    params[-1] = "..."
            elif el.get("variadic") == "gnu" and params:
                params[-1] += "..."
            body = f"({','.join(params)}) {body}".rstrip()
        definitions[name] = body, form, file
    return macro_entities(definitions, public_roots)


def source_edges(root: Element, unit_id: str, directory: str) -> list[dict[str, Any]]:
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add(
        kind: str, src: str, dst: str, *, confidence: str = "high", **attrs: object
    ) -> None:
        if src and dst:
            rows.setdefault(
                (kind, src, dst),
                {
                    "edge": kind,
                    "src": src,
                    "dst": dst,
                    "provenance": GRAPH_PRODUCER,
                    "confidence": confidence,
                    "attrs": attrs,
                },
            )

    def identity(node: Element) -> str:
        return node.get("mangled") or node.get("symbol") or qualified_name(ctx, node)

    def declaration_file(node: Element) -> str:
        location = source_location(ctx, node)
        return _absolute(location.rsplit(":", 1)[0], directory) if location else ""

    for edge in root.iterfind("Include"):
        parent = ctx.id_map.get(edge.get("source", ""))
        target = ctx.id_map.get(edge.get("target", ""))
        if parent is not None and target is not None:
            add(
                "COMPILE_UNIT_INCLUDES_FILE",
                unit_id,
                _absolute(target.get("name", ""), directory),
                included_from=_absolute(parent.get("name", ""), directory),
            )

    for body in root.iterfind("FunctionBody"):
        owner = ctx.id_map.get(body.get("function", ""))
        if owner is None:
            continue
        caller = identity(owner)
        for entry in body:
            if entry.tag == "CallbackBinding":
                _binding(ctx, entry, add)
                continue
            target = ctx.id_map.get(entry.get("target") or entry.get("type") or "")
            if target is None:
                continue
            dst_file = declaration_file(target)
            if entry.tag == "Call":
                call_kind = entry.get("kind", "")
                if call_kind in {"direct", "constructor", "virtual"}:
                    add(
                        "DECL_CALLS_DECL",
                        caller,
                        identity(target),
                        confidence="reduced" if call_kind == "virtual" else "high",
                        dst_file=dst_file,
                        call_kind=call_kind,
                        resolution="exact" if call_kind != "virtual" else "overapprox",
                    )
                for callback in entry.iterfind("CallbackArgument"):
                    function = ctx.id_map.get(callback.get("function", ""))
                    if function is not None:
                        add(
                            "DECL_REFERENCES_DECL",
                            caller,
                            identity(function),
                            dst_file=declaration_file(function),
                            role="callback-argument",
                            parameter=callback.get("index", ""),
                            callee=identity(target),
                        )
            elif entry.tag == "Reference":
                add("DECL_REFERENCES_DECL", caller, identity(target), dst_file=dst_file)
            elif entry.tag == "TypeUse":
                visited: set[Element] = set()
                while target not in visited and target.tag in {
                    "CvQualifiedType",
                    "PointerType",
                    "ReferenceType",
                    "RValueReferenceType",
                    "ArrayType",
                }:
                    visited.add(target)
                    child = ctx.id_map.get(target.get("type", ""))
                    if child is None:
                        break
                    target = child
                if target.tag in {"Struct", "Class", "Union", "Enumeration", "Typedef"}:
                    add(
                        "DECL_HAS_TYPE",
                        caller,
                        identity(target),
                        dst_file=declaration_file(target),
                        role="local",
                    )
    for binding in root.iterfind("CallbackBinding"):
        _binding(ctx, binding, add)
    return [rows[key] for key in sorted(rows)]


class _AddEdge(Protocol):
    def __call__(
        self,
        kind: str,
        src: str,
        dst: str,
        *,
        confidence: str = "high",
        **attrs: object,
    ) -> None: ...


def _binding(ctx: CastxmlParserContext, row: Element, add: _AddEdge) -> None:
    slot = ctx.id_map.get(row.get("slot", ""))
    function = ctx.id_map.get(row.get("function", ""))
    if slot is not None and function is not None:
        add(
            "DECL_REFERENCES_DECL",
            slot.get("mangled") or qualified_name(ctx, slot),
            function.get("mangled") or qualified_name(ctx, function),
            role="callback-binding",
        )
