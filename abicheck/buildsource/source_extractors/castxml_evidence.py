# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Translate CastXML's native source graph and macro inventory for L4 replay."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from os.path import abspath
from pathlib import Path
from typing import Any, Protocol
from xml.etree.ElementTree import Element

from ...extract.headers.castxml.context import CastxmlParserContext
from ...extract.headers.castxml.location import qualified_name, source_location
from ...model.graph_vocabulary import CALL_KIND_FUNCTION_POINTER
from ..source_abi import SourceAbiTu, SourceEntity, coverage_state_for_family
from ._argv import resolve_read_files, unredact_home
from ._deadline_bound import run_bounded_for_extraction
from .base import SourceExtractionError
from .clang_macros import macro_entities, macros_from_preprocessor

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


def collect_c_macros(
    tu: SourceAbiTu,
    cmd: list[str],
    public_roots: list[str],
    directory: str,
    timeout: float,
) -> None:
    """Replay C definitions with CastXML's own preprocessor (ADR-030 D6)."""
    try:
        result = run_bounded_for_extraction(
            [unredact_home(token) for token in cmd],
            timeout=timeout,
            tool_label="castxml",
            unit_label=tu.source,
            capture_output=True,
            text=True,
            cwd=directory or None,
        )
        if result.returncode:
            raise SourceExtractionError(
                f"preprocessor exited {result.returncode}: {result.stderr[:300]}"
            )
        macros, files = macros_from_preprocessor(
            result.stdout, public_roots, directory=directory
        )
        if not files:
            raise SourceExtractionError("preprocessor emitted no file markers")
    except (SourceExtractionError, OSError, UnicodeError) as exc:
        # Discard partial definitions. A failed replay cannot establish
        # that a public macro disappeared.
        tu.diagnostics.append(f"castxml macro pass failed: {exc}")
        tu.coverage["macros"] = coverage_state_for_family(
            entities_present=False, family_diagnostics_seen=True
        )
        return
    tu.macros = macros
    tu.read_files = sorted(
        set(tu.read_files) | set(resolve_read_files(set(files), directory))
    )
    tu.coverage["macros"] = coverage_state_for_family(
        entities_present=bool(macros), family_diagnostics_seen=False
    )


def source_edges(root: Element, unit_id: str, directory: str) -> list[dict[str, Any]]:
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    rows: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def add(
        kind: str, src: str, dst: str, *, confidence: str = "high", **attrs: object
    ) -> None:
        if src and dst:
            rows.setdefault(
                (kind, src, dst, str(attrs.get("role", ""))),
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
        symbol = node.get("mangled") or node.get("symbol")
        if symbol:
            return symbol
        name = qualified_name(ctx, node)
        signature = (
            node.get("canonical_type") if node.tag == "FunctionTemplate" else None
        )
        return f"{name}({signature})" if signature else name

    def declaration_file(node: Element) -> str:
        location = source_location(ctx, node)
        return _absolute(location.rsplit(":", 1)[0], directory) if location else ""

    for edge in root.iterfind("Include"):
        parent = ctx.id_map.get(edge.get("source", ""))
        target = ctx.id_map.get(edge.get("target", ""))
        if parent is not None and target is not None:
            source = _absolute(parent.get("name", ""), directory)
            destination = _absolute(target.get("name", ""), directory)
            add("COMPILE_UNIT_INCLUDES_FILE", unit_id, destination)
            add("FILE_INCLUDES_FILE", source, destination)

    unit = root.find("ModuleUnit")
    module_name = unit.get("name", "") if unit is not None else ""
    if unit is not None and module_name:
        add(
            "COMPILE_UNIT_DEFINES_MODULE",
            unit_id,
            module_name,
            unit_kind=unit.get("kind", ""),
        )
    for entry in root.iterfind("ModuleImport"):
        target_name = entry.get("target", "")
        import_kind = entry.get("kind", "")
        fragment = entry.get("fragment", "")
        if import_kind == "header-unit":
            target_name = _absolute(target_name, directory)
        add(
            "CXX_MODULE_IMPORT",
            module_name or unit_id,
            target_name,
            import_kind=import_kind,
            exported=entry.get("exported") == "1",
            fragment=fragment,
            unit_kind=unit.get("kind", "") if unit is not None else "",
            source_location=source_location(ctx, entry) or "",
            role=fragment,
        )

    for body in root.iterfind("FunctionBody"):
        owner = ctx.id_map.get(body.get("function", ""))
        if owner is None:
            continue
        caller = identity(owner)
        unresolved: Counter[str] = Counter()
        unresolved_parameters: dict[str, set[str]] = {}
        location = source_location(ctx, body) or ""
        for entry in body:
            if entry.tag == "CallbackBinding":
                _binding(ctx, entry, add, identity)
                continue
            target = ctx.id_map.get(entry.get("target") or entry.get("type") or "")
            if target is None:
                if entry.tag != "Call":
                    continue
                call_kind = entry.get("kind", "")
                parameter = entry.get("parameter", "")
                if call_kind == "indirect" and parameter.isdecimal():
                    add(
                        "DECL_CALLS_DECL",
                        caller,
                        _parameter(caller, parameter),
                        confidence="reduced",
                        call_kind=CALL_KIND_FUNCTION_POINTER,
                        resolution="unknown",
                        source_location=location,
                    )
                elif call_kind in {"indirect", "dependent"}:
                    unresolved[call_kind] += 1
                    if parameter.isdecimal():
                        unresolved_parameters.setdefault(call_kind, set()).add(
                            parameter
                        )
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
                        source_location=location,
                        call_kind=call_kind,
                        resolution="exact" if call_kind != "virtual" else "overapprox",
                    )
                for callback in entry.iterfind("CallbackArgument"):
                    function = ctx.id_map.get(callback.get("function", ""))
                    if function is not None:
                        parameter = callback.get("index", "")
                        if parameter.isdecimal():
                            add(
                                "DECL_REGISTERS_CALLBACK",
                                identity(function),
                                _parameter(identity(target), parameter),
                                source_location=location,
                            )
            elif entry.tag == "Reference":
                add(
                    "DECL_REFERENCES_DECL",
                    caller,
                    identity(target),
                    dst_file=dst_file,
                    source_location=location,
                )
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
                        source_location=location,
                        role="local",
                    )
        add(
            "WRITTEN_FUNCTION_BODY",
            caller,
            caller,
            source_location=location,
            unresolved_calls=dict(unresolved),
            unresolved_parameters={
                k: sorted(v) for k, v in unresolved_parameters.items()
            },
        )
    for binding in root.iterfind("CallbackBinding"):
        _binding(ctx, binding, add, identity)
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


def _parameter(owner: str, index: str) -> str:
    return f"{owner}#param{index}" if owner else ""


def _binding(
    ctx: CastxmlParserContext,
    row: Element,
    add: _AddEdge,
    identity: Callable[[Element], str],
) -> None:
    slot = ctx.id_map.get(row.get("slot", ""))
    function = ctx.id_map.get(row.get("function", ""))
    if slot is not None and function is not None:
        add(
            "DECL_TAKES_ADDRESS_OF",
            identity(function),
            identity(slot),
        )
