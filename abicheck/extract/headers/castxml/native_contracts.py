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
    written_constraint_spelling,
)
from .template_evidence import _public_owner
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
        _parameter_identity(ctx, arg, params)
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


def _parameter_identity(
    ctx: CastxmlParserContext, arg: Element, params: tuple[str, ...]
) -> str:
    # Only a direct reference carries both coordinates. A pointer or a
    # qualified argument must retain its complete written type.
    depth, index = arg.get("parameter_depth"), arg.get("parameter_index")
    if (
        depth is not None
        and index is not None
        and depth.isdecimal()
        and index.isdecimal()
    ):
        return f"type-param-{index}" if depth == "0" else f"type-param-{depth}-{index}"
    return canonicalize_type_param_references(_argument_type(ctx, arg), params)


def _argument_type(ctx: CastxmlParserContext, arg: Element) -> str:
    return arg.get("type_spelling") or type_name(
        ctx, arg.get("adjusted_type") or arg.get("type") or ""
    )


def _linkage_facts(node: Element, subject: str) -> dict[str, str]:
    if node.get("artificial") == "1" or not node.get("language_linkage"):
        return {}
    binding = " ".join(key for key in ("weak", "weak_import") if node.get(key) == "1")
    facts = {keys.WEAK + subject: binding or "ordinary"}
    if label := node.get("asm_label"):
        facts[keys.LINK_NAME + subject] = "asm " + label
    elif symbol := node.get("symbol") or node.get("mangled"):
        facts[keys.LINK_NAME + subject] = "symbol " + symbol
    return facts


def _callable_facts(
    ctx: CastxmlParserContext,
    node: Element,
    name: str,
    params: tuple[str, ...],
) -> dict[str, str]:
    subject = name + _signature(ctx, node, params)
    facts = _linkage_facts(node, subject)
    if node.get("artificial") != "1" and not node.get("deleted"):
        facts[keys.IMMEDIATE + subject] = (
            "consteval" if node.get("consteval") == "1" else "ordinary"
        )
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
        if canonical := node.get("canonical_name"):
            return canonical
        if written := node.get("written_name"):
            # CastXML writes the local spelling, without its namespace.
            scope, _, _ = qualified_name(ctx, node).rpartition("::")
            return f"{scope}::{written}" if scope else written
        return None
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
    overloads: dict[str, list[str]] = {}
    ambiguous: set[str] = set()

    def add(facts: dict[str, str]) -> None:
        for key, value in facts.items():
            if rows.setdefault(key, value) != value:
                ambiguous.add(key)

    for instance in ctx.root.iterfind("AbicheckTemplateInstance"):
        primary = ctx.id_map.get(instance.get("template", ""))
        if primary is None or not decl_is_public(ctx, primary):
            continue
        subject = instance.attrib["name"]
        if "aggregate" in instance.attrib:
            add({keys.AGGREGATE + subject: instance.attrib["aggregate"]})
        if "storage" in instance.attrib:
            add({keys.STORAGE + subject: instance.attrib["storage"]})

    records = {"Struct", "Class", "Union"}
    relevant = _CALLABLES | records | {"Variable", "VarTemplate", "ClassTemplate"}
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
        if not node.get("name"):
            continue
        implicit = node.get("instantiation") == "implicit"
        if (
            implicit
            and node.tag in records | {"Variable"}
            and (not node.get("canonical_name") or not _public_owner(ctx, node))
        ):
            continue
        if node.tag in records:
            aggregate = node.get("aggregate")
            if aggregate in {"0", "1", "true", "false"} and not node.get("incomplete"):
                subject = node.get("canonical_name") or qualified_name(ctx, node)
                add(
                    {
                        keys.AGGREGATE + subject: "aggregate"
                        if aggregate in {"1", "true"}
                        else "non-aggregate"
                    }
                )
            continue
        if node.tag == "Variable":
            add(_specialization_facts(ctx, node))
            if node.get("language_linkage"):
                subject = node.get("canonical_name") or qualified_name(ctx, node)
                if not implicit:
                    add(_linkage_facts(node, subject))
                add(
                    {
                        keys.STORAGE + subject: "thread_local"
                        if node.get("thread_local") == "1"
                        else "ordinary"
                    }
                )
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
        if (
            node.tag == "FunctionTemplate"
            and node.get("canonical_type")
            and not node.get("deleted")
        ):
            signature = json.dumps(
                [
                    node.attrib["canonical_type"],
                    [
                        p.get("declaration", "")
                        for p in node.iterfind("TemplateParameter")
                    ],
                    written_constraint_spelling(ctx, node, parameters),
                ]
            )
            overloads.setdefault(qualified_name(ctx, node), []).append(signature)
        if node.tag != "ClassTemplate":
            add(_callable_facts(ctx, node, qualified_name(ctx, node), parameters))
            continue
        owner = qualified_name(ctx, node)
        for method in node.iterfind("Method"):
            if method.get("kind") == "constructor" and method.get("access"):
                signature = _signature(ctx, method, parameters)
                add(
                    {
                        keys.CTOR_ACCESS
                        + f"{owner}::{method.get('name')}{signature}": method.attrib[
                            "access"
                        ]
                    }
                )
            if method.get("access") in {"private", "protected"}:
                continue
            params = (*parameters, *_parameters(method))
            name = f"{owner}::{method.get('name', '')}"
            add(_callable_facts(ctx, method, name, params))
    for stem, signatures in overloads.items():
        rows[keys.FUNCTION_OVERLOADS + stem] = json.dumps(sorted(signatures))
    rows.update(_module_members(ctx, module_input))
    return {key: value for key, value in rows.items() if key not in ambiguous}
