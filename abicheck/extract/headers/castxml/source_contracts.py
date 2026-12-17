# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Project native source-contract XML into the existing header observations."""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Iterator
from pathlib import Path
from xml.etree.ElementTree import Element

from ....model import Function
from ....model.concept_constraint import NATIVE_TEXT_CONSTRAINTS
from ....model.identity import canonicalize_type_param_references
from ....model.lambda_call_kinds import LambdaCallKind
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..clang.lambda_aliases import LambdaAliasRows, deduced_receiver_kind
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name, source_location

_FLOAT_FORMATS = {"ieee-binary16": ">e", "ieee-binary32": ">f", "ieee-binary64": ">d"}
_WIDE_FLOAT_BYTES = {"ieee-binary128": 16, "x87-extended": 10}
SOURCE_CONTRACTS = "--castxml-source-contracts=1"
HEADER_GRAPH = "--castxml-header-graph=1"
_SOURCE_CONTRACTS_OBSERVED = "abicheck-source-contracts"


def native_options(source_options: tuple[str, ...], interface: bool) -> tuple[str, ...]:
    if interface and "--castxml-interface=1" not in source_options:
        return (*source_options, "--castxml-interface=1")
    return source_options


def mark_source_contracts(root: Element, source_options: tuple[str, ...]) -> None:
    if SOURCE_CONTRACTS in source_options:
        root.set(_SOURCE_CONTRACTS_OBSERVED, "1")


def source_contracts_observed(root: Element) -> bool:
    return root.get(_SOURCE_CONTRACTS_OBSERVED) == "1"


def evaluated_literal(el: Element) -> int | str | list[int] | None:
    integer = el.get("initialized_value")
    if integer is not None:
        kind = el.get("initialized_value_kind", "integer")
        if kind not in {"integer", "enum", "bool"}:
            return None
        try:
            value = int(integer)
        except ValueError:
            return None
        return value if kind != "bool" or value in {0, 1} else None
    array = el.get("initialized_bytes")
    if array is not None:
        try:
            return list(bytes.fromhex(array))
        except ValueError:
            return None
    floating = el.get("initialized_float_bits")
    fmt = el.get("initialized_float_format", "")
    if floating is None:
        return None
    try:
        bits = bytes.fromhex(floating)
        if fmt in _FLOAT_FORMATS:
            (number,) = struct.unpack(_FLOAT_FORMATS[fmt], bits)
            if math.isfinite(number):
                # Keep the same finite-value representation as Clang probes.
                return repr(number)
        elif _WIDE_FLOAT_BYTES.get(fmt) != len(bits):
            return None
    except (ValueError, struct.error):
        return None
    return f"bits:{fmt}:0x{bits.hex()}"


def resolved_literal_constants(
    ctx: CastxmlParserContext,
) -> dict[str, int | str | list[int]]:
    values = dict(ctx.clang_semantics.literal_values)
    for el in ctx.variable_els:
        if (
            not el.get("template")
            and el.get("access") not in ("private", "protected")
            and (value := evaluated_literal(el)) is not None
            and decl_is_public(ctx, el)
        ):
            values[qualified_name(ctx, el)] = value
    return values


def public_module_interface(ctx: CastxmlParserContext, path: Path) -> str | None:
    unit = ctx.root.find("ModuleUnit")
    if (
        unit is not None
        and unit.get("kind") in {"interface", "interface-partition"}
        and classify_origin(
            str(path),
            ctx.pub_header_segs,
            ctx.pub_dir_segs,
            have_public_set=ctx.have_public_set,
        )
        == ScopeOrigin.PUBLIC_HEADER
    ):
        return unit.get("name")
    return None


def module_reexports(
    ctx: CastxmlParserContext, path: Path
) -> dict[str, tuple[str, ...] | None] | None:
    name = public_module_interface(ctx, path)
    if name is None:
        return None
    targets: set[str] = set()
    for entry in ctx.root.iterfind("ModuleImport"):
        if entry.get("exported") != "1" or entry.get("module") != name:
            continue
        target = entry.get("target")
        if not target:
            return {name: None}
        if entry.get("kind") == "header-unit":
            header = Path(target)
            if header.is_absolute() and header.is_relative_to(path.parent):
                header = header.relative_to(path.parent)
            target = f"header-unit:{header.as_posix()}"
        targets.add(target)
    return {name: tuple(sorted(targets))}


def stamp_module_exports(
    ctx: CastxmlParserContext, path: Path, functions: list[Function]
) -> None:
    module = public_module_interface(ctx, path)
    if module is None:
        return
    stamps: dict[str, bool] = {}
    for member in ctx.root.iterfind("ModuleMember"):
        if member.get("module") != module or member.get("fragment"):
            continue
        decl = ctx.id_map.get(member.get("target", ""))
        if decl is None:
            continue
        symbol = decl.get("symbol") or decl.get("mangled")
        if not symbol and decl.get("language_linkage") == "C":
            symbol = decl.get("name")
        if symbol:
            stamps[symbol] = stamps.get(symbol, False) or member.get("exported") == "1"
    for fn in functions:
        if fn.mangled in stamps:
            fn.module_export = module, stamps[fn.mangled]


def printed_constraints(ctx: CastxmlParserContext) -> dict[str, str] | None:
    """Written constraints, used when the structural Clang table is unavailable."""
    if not ctx.have_public_set or not source_contracts_observed(ctx.root):
        return None
    result: dict[str, str] = {}
    ambiguous: set[str] = set()
    lambda_keys = {
        operator: f"lambda {qualified_name(ctx, alias)}"
        for alias, operator, _ in _named_lambda_operators(ctx)
        if decl_is_public(ctx, alias)
    }
    for el in ctx.root:
        if el.tag not in {
            "Concept",
            "ClassTemplate",
            "FunctionTemplate",
            "TypeAliasTemplate",
            "VarTemplate",
        }:
            continue
        if not decl_is_public(ctx, el):
            continue
        name = qualified_name(ctx, el)
        params = tuple(p.get("name", "") for p in el.findall("TemplateParameter"))
        if el in lambda_keys:
            key = lambda_keys[el]
        elif el.tag == "FunctionTemplate":
            signature = el.get("canonical_type") or el.get("type_spelling")
            if not signature:
                continue
            name += f"({canonicalize_type_param_references(signature, params)})"
            key = f"template {name}"
        else:
            key = ("concept " if el.tag == "Concept" else "template ") + name
        candidates = [(el, key, params)]
        for method in el.findall("Method"):
            signature = method.get("type_spelling")
            if signature and method.get("access") in (None, "public"):
                method_params = (
                    *params,
                    *(p.get("name", "") for p in method.findall("TemplateParameter")),
                )
                candidates.append(
                    (
                        method,
                        f"template {name}::{method.get('name', '')}"
                        f"({canonicalize_type_param_references(signature, method_params)})",
                        method_params,
                    )
                )
        for node, key, parameters in candidates:
            value = written_constraint_spelling(ctx, node, parameters)
            if result.setdefault(key, value) != value:
                ambiguous.add(key)
    return {
        NATIVE_TEXT_CONSTRAINTS: "1",
        **{k: v for k, v in result.items() if k not in ambiguous},
    }


def written_constraint_spelling(
    ctx: CastxmlParserContext, node: Element, params: tuple[str, ...]
) -> str:
    clauses: list[tuple[str, str]] = []
    for index, parameter in enumerate(node.iterfind("TemplateParameter")):
        concept = ctx.id_map.get(parameter.get("concept", ""))
        if concept is not None:
            name = qualified_name(ctx, concept)
            declaration = parameter.get("declaration", "")
            clauses.append((f"parameter-{index}:{name}", declaration))
    clauses.extend(
        (rule.get("position", ""), expression)
        for rule in node.iterfind("Constraint")
        if (expression := rule.get("expression"))
    )
    if requires := node.get("requires"):
        clauses.append(("trailing", requires))
    return json.dumps(
        [
            (position, canonicalize_type_param_references(expr, params))
            for position, expr in clauses
        ],
        separators=(",", ":"),
    )


def native_lambda_aliases(ctx: CastxmlParserContext) -> LambdaAliasRows | None:
    if not source_contracts_observed(ctx.root):
        return None
    return {
        qualified_name(ctx, alias): (file, kind)
        for alias, operator, file in _named_lambda_operators(ctx)
        if (kind := _lambda_kind(operator)) is not None
    }


def _named_lambda_operators(
    ctx: CastxmlParserContext,
) -> Iterator[tuple[Element, Element, str]]:
    for alias in ctx.typedef_els:
        context = ctx.id_map.get(alias.get("context", ""))
        record = ctx.id_map.get(alias.get("type", ""))
        if context is None or context.tag != "Namespace" or record is None:
            continue
        operator = ctx.id_map.get(record.get("call_operator", ""))
        location = source_location(ctx, alias)
        # An alias of another lambda's type is not a declared lambda alias.
        if operator is None or not location or location != source_location(ctx, record):
            continue
        yield alias, operator, location.rsplit(":", 1)[0]


def _lambda_kind(operator: Element) -> LambdaCallKind | None:
    if operator.get("static") == "1":
        return LambdaCallKind.STATIC
    obj = operator.find("./Argument[@explicit_object='1']")
    if operator.tag != "FunctionTemplate":
        return LambdaCallKind.MEMBER if obj is None else LambdaCallKind.EXPLICIT_OBJECT
    params = operator.findall("TemplateParameter")
    if obj is None or len(params) != 1:
        return None
    param = params[0]
    if param.get("kind") != "type" or param.get("pack") == "1":
        return None
    receiver = param.get("name", "").removesuffix(":auto")
    if param.get("name", "").endswith(":auto"):
        receiver = "auto"
    return deduced_receiver_kind(receiver, obj.get("type_spelling", ""))
