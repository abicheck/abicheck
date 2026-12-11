# SPDX-License-Identifier: Apache-2.0
"""Preserve CastXML source observations that have no binary symbol identity."""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree.ElementTree import Element

from ....model import castxml_source_contract as keys
from ....model.identity import canonicalize_type_param_references
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name
from .source_contracts import (
    evaluated_literal,
    printed_constraints,
    public_module_interface,
    source_contracts_observed,
)
from .type_resolution import type_name

_CALLABLES = {
    "Constructor",
    "Converter",
    "DeductionGuide",
    "Function",
    "FunctionTemplate",
    "Method",
    "OperatorMethod",
    "OperatorFunction",
}


def _parameters(node: Element) -> tuple[str, ...]:
    return tuple(p.get("name", "") for p in node.iterfind("TemplateParameter"))


def _signature(
    ctx: CastxmlParserContext,
    node: Element,
    params: tuple[str, ...],
    *,
    omit_receiver: bool = False,
) -> str:
    arguments = [
        canonicalize_type_param_references(_argument_type(ctx, arg), params)
        for arg in node.iterfind("Argument")
        if not omit_receiver or arg.get("explicit_object") != "1"
    ]
    if node.find("Ellipsis") is not None:
        arguments.append("...")
    qualifiers = (
        ()
        if omit_receiver
        else (
            node.get("refqual") or node.get("ref_qualifier") or "",
            *(q for q in ("const", "volatile") if node.get(q) == "1"),
        )
    )
    suffix = " ".join(q for q in qualifiers if q)
    return f"({', '.join(arguments)}) {suffix}".rstrip()


def _argument_type(ctx: CastxmlParserContext, arg: Element) -> str:
    return arg.get("type_spelling") or type_name(
        ctx, arg.get("adjusted_type") or arg.get("type") or ""
    )


def _callable_facts(
    ctx: CastxmlParserContext,
    node: Element,
    name: str,
    params: tuple[str, ...],
) -> dict[str, str]:
    subject = name + _signature(ctx, node, params)
    facts: dict[str, str] = {}
    condition = node.get("explicit_condition")
    if (
        condition is not None
        or node.tag in {"Constructor", "Converter", "DeductionGuide"}
        or node.get("kind") in {"constructor", "conversion"}
    ):
        facts[keys.EXPLICIT + subject] = (
            f"explicit({canonicalize_type_param_references(condition, params)})"
            if condition is not None
            else "explicit"
            if node.get("explicit") == "1"
            else "implicit"
        )
    receiver = node.find("./Argument[@explicit_object='1']")
    # Use an observed empty entry when the callable has an implicit receiver.
    if receiver is not None or node.tag in {
        "Method",
        "OperatorMethod",
        "FunctionTemplate",
        "Converter",
    }:
        receiver_key = name + _signature(ctx, node, params, omit_receiver=True)
        facts[keys.RECEIVER + receiver_key] = (
            canonicalize_type_param_references(_argument_type(ctx, receiver), params)
            if receiver is not None
            else ""
        )
    if node.get("requires") is not None or node.get("template"):
        requires = canonicalize_type_param_references(node.get("requires", ""), params)
        facts[keys.CONSTRAINT + f"template {subject}"] = json.dumps(
            [("trailing", requires)] if requires else []
        )
    return facts


def _specialization_name(ctx: CastxmlParserContext, node: Element) -> str | None:
    if node.get("partial") != "1":
        return node.get("canonical_name")
    arguments = [arg.get("spelling", "") for arg in node.iterfind("TemplateArgument")]
    if not arguments or not all(arguments):
        return None
    return f"{qualified_name(ctx, node)}<{', '.join(arguments)}>"


def _initializer(node: Element) -> str | None:
    value = evaluated_literal(node)
    if value is not None:
        return json.dumps(["value", value])
    if init := node.get("init"):
        source = canonicalize_type_param_references(init, _parameters(node))
        return json.dumps(["expression", source])
    return None


def _specialization_facts(ctx: CastxmlParserContext, node: Element) -> dict[str, str]:
    primary = ctx.id_map.get(node.get("template", ""))
    if primary is None or primary.tag != "VarTemplate":
        return {}
    name = _specialization_name(ctx, node)
    if not name:
        return {}
    result: dict[str, str] = {}
    declared = node.get("partial") == "1" or node.get("instantiation") in {
        "explicit-specialization",
        "explicit-definition",
    }
    key = (keys.SPECIALIZATION if declared else keys.INSTANTIATION) + name
    # A changed evaluated value takes precedence over initializer syntax.
    # Retain dependent initializers for public partial specializations.
    if initializer := _initializer(node):
        result[key] = initializer
    selected = ctx.id_map.get(node.get("selected_partial", ""))
    if node.get("partial") != "1":
        pattern = _specialization_name(ctx, selected) if selected is not None else None
        if selected is None or pattern:
            result[keys.SPECIALIZATION_PATTERN + name] = pattern or qualified_name(
                ctx, primary
            )
    return result


def _module_members(ctx: CastxmlParserContext, path: Path | None) -> dict[str, str]:
    module = public_module_interface(ctx, path) if path is not None else None
    if module is None:
        return {}
    members: dict[str, str] = {}
    for entry in ctx.root.iterfind("ModuleMember"):
        if entry.get("module") != module or entry.get("fragment") == "global":
            continue
        node = ctx.id_map.get(entry.get("target", ""))
        if node is None or node.tag not in {
            "Class",
            "ClassTemplate",
            "Concept",
            "Enumeration",
            "Struct",
            "Typedef",
            "TypeAliasTemplate",
            "Union",
            "Variable",
            "VarTemplate",
        }:
            continue
        owner = ctx.id_map.get(node.get("context", ""))
        if owner is None or owner.tag != "Namespace":
            continue
        name = node.get("canonical_name") or qualified_name(ctx, node)
        if name and node.get("name") and decl_is_public(ctx, node):
            key = f"{keys.MODULE_MEMBER}{module}::{name}"
            if key not in members or entry.get("exported") == "1":
                members[key] = (
                    "exported" if entry.get("exported") == "1" else "module-local"
                )
    return members


def collect_source_contracts(
    ctx: CastxmlParserContext, module_input: Path | None = None
) -> dict[str, str] | None:
    if not ctx.have_public_set:
        return None

    rows: dict[str, str] = {}
    if ctx.root.get("template_definitions") == "1":
        rows[keys.PATTERN_INVENTORY] = "1"
    if not source_contracts_observed(ctx.root):
        return rows or None
    rows.update(
        (keys.CONSTRAINT + key, value)
        for key, value in (printed_constraints(ctx) or {}).items()
    )
    ambiguous: set[str] = set()

    def add(facts: dict[str, str]) -> None:
        for key, value in facts.items():
            if rows.setdefault(key, value) != value:
                ambiguous.add(key)

    relevant = _CALLABLES | {"Variable", "VarTemplate", "ClassTemplate"}
    legacy_constants = {
        qualified_name(ctx, node)
        for node in ctx.variable_els
        if node.get("id", "").startswith("_v")
    }
    for node in ctx.root:
        if node.tag not in relevant:
            continue
        if node.get("access") in {"private", "protected"} or not decl_is_public(
            ctx, node
        ):
            continue
        if node.tag == "Variable":
            add(_specialization_facts(ctx, node))
            continue
        if node.tag == "VarTemplate":
            name = qualified_name(ctx, node)
            is_constant = (
                node.get("constexpr") == "1"
                or "const" in node.get("canonical_type", "").split()
            )
            if (
                is_constant
                and name not in legacy_constants
                and (initializer := _initializer(node))
            ):
                add({keys.PRIMARY_TEMPLATE + name: initializer})
            continue
        parameters = _parameters(node)
        if node.tag != "ClassTemplate":
            add(_callable_facts(ctx, node, qualified_name(ctx, node), parameters))
            continue
        owner = qualified_name(ctx, node)
        for method in node.iterfind("Method"):
            if method.get("access") in {"private", "protected"}:
                continue
            params = (*parameters, *_parameters(method))
            name = f"{owner}::{method.get('name', '')}"
            add(_callable_facts(ctx, method, name, params))
    rows.update(_module_members(ctx, module_input))
    return {key: value for key, value in rows.items() if key not in ambiguous}
