# SPDX-License-Identifier: Apache-2.0
"""Project only the requested specialization, without exporting probe symbols."""

from __future__ import annotations

import json
from xml.etree.ElementTree import Element

from ....model.identity import canonicalize_type_param_references
from .context import CastxmlParserContext
from .source_contracts import evaluated_literal, written_constraint_spelling
from .template_evidence import _default_spelling
from .type_resolution import type_name

_CALLABLES = {"Method", "OperatorMethod", "Constructor", "Destructor", "Converter"}
_FLAGS = (
    "static",
    "virtual",
    "pure_virtual",
    "final",
    "deleted",
    "constexpr",
    "consteval",
    "explicit",
    "const",
    "volatile",
    "inline",
    "override",
)


def _type(ctx: CastxmlParserContext, node: Element, attr: str = "type") -> str:
    return (
        type_name(ctx, node.attrib[attr])
        if node.get(attr)
        else node.get("type_spelling", "")
    )


def _variable(ctx: CastxmlParserContext, node: Element) -> dict[str, str]:
    row = {"type": _type(ctx, node), "storage": node.get("thread_local", "0")}
    literal = evaluated_literal(node)
    if literal is not None:
        row["value"] = json.dumps(literal)
    if node.get("template"):
        partial = ctx.id_map.get(node.get("selected_partial", ""))
        if partial is None and not node.get("selected_partial"):
            row["pattern"] = "primary"
        elif partial is not None:
            args = [a.get("spelling", "") for a in partial.iterfind("TemplateArgument")]
            params = tuple(
                p.get("name", "") for p in partial.iterfind("TemplateParameter")
            )
            if args and all(args):
                row["pattern"] = canonicalize_type_param_references(
                    ", ".join(args), params
                )
    if node.get("align"):
        row["align"] = node.attrib["align"]
    return row


def _callable(ctx: CastxmlParserContext, node: Element) -> dict[str, str]:
    args = node.findall("Argument")
    row = {flag: node.get(flag, "0") for flag in _FLAGS}
    attributes = node.get("attributes", "").split()
    for flag in ("final", "override"):
        if flag in attributes:
            row[flag] = "1"
    row.update(
        params=", ".join(_type(ctx, arg) for arg in args),
        returns=_type(ctx, node, "returns"),
        ref=node.get("ref_qualifier", node.get("refqual", "")),
        variadic="1" if node.find("Ellipsis") is not None else "0",
        noexcept=node.get("noexcept", node.get("effective_noexcept", "0")),
        convention=node.get("calling_convention", ""),
        requires=node.get("requires", ""),
        condition=node.get("explicit_condition", ""),
    )
    for i, arg in enumerate(args):
        row[f"default {i + 1}"] = arg.get("default", "")
    return row


def _method_key(row: dict[str, str]) -> str:
    return json.dumps(
        [row[k] for k in ("params", "const", "volatile", "ref", "variadic", "requires")]
    )


def _template(ctx: CastxmlParserContext, node: Element) -> dict[str, str]:
    params = node.findall("TemplateParameter")
    names = tuple(p.get("name", "") for p in params)
    return {
        "defaults": json.dumps(
            [
                canonicalize_type_param_references(value, names)
                if (value := _default_spelling(ctx, p))
                else None
                for p in params
            ]
        ),
        "constraints": written_constraint_spelling(ctx, node, names),
    }


def replay_facts(ctx: CastxmlParserContext, node: Element) -> str:
    """Store strings in the snapshot. Local CastXML ids never cross the TU boundary."""
    if node.tag in {"Function", "Method"}:
        return json.dumps({"function": _callable(ctx, node)}, sort_keys=True)
    if node.tag == "Variable":
        return json.dumps({"variable": _variable(ctx, node)}, sort_keys=True)
    record = {
        k: node.attrib[k]
        for k in ("size", "align", "trivially_copyable", "arg_passing")
        if k in node.attrib
    }
    record.update(
        kind="union" if node.tag == "Union" else "class",
        abstract=node.get("abstract", "0"),
        final="1"
        if node.get("attributes", "").rsplit(" ", 1)[-1] == "final"
        else node.get("final", "0"),
    )
    record["bases"] = json.dumps(
        [
            (_type(ctx, b), b.get("access"), b.get("virtual", "0"), b.get("offset"))
            for b in node.iterfind("Base")
        ]
    )
    result = {"record": record}
    virtuals = []
    ambiguous = set()
    for mid in node.get("members", "").split():
        member = ctx.id_map.get(mid)
        if member is None or member.get("artificial") == "1":
            continue
        name = member.get("name", "")
        tag = member.tag
        if tag == "Converter":
            name = "operator " + _type(ctx, member, "returns")
        if not name:
            continue
        if tag == "Field":
            key = "field " + name
            row = {
                "type": _type(ctx, member),
                "bits": member.get("bits", ""),
                "offset": member.get("offset", ""),
                "mutable": member.get("mutable", "0"),
                "init": member.get("init", ""),
            }
        elif tag in _CALLABLES:
            row = _callable(ctx, member)
            if tag == "OperatorMethod":
                name = "operator" + name
            elif tag == "Destructor":
                name = "~" + name.lstrip("~")
            key = "method " + name + " " + _method_key(row)
            if row["virtual"] == "1":
                virtuals.append(key)
        elif tag == "Variable":
            row = _variable(ctx, member)
            key = "static " + name
        elif tag == "Typedef":
            row = {"type": _type(ctx, member)}
            key = "alias " + name
        elif tag == "Enumeration":
            row = {"size": member.get("size", ""), "scoped": member.get("scoped", "0")}
            row.update(
                {
                    "enum " + v.attrib["name"]: v.attrib["init"]
                    for v in member.iterfind("EnumValue")
                    if "init" in v.attrib and "name" in v.attrib
                }
            )
            key = "enum " + name
        elif tag in {
            "ClassTemplate",
            "FunctionTemplate",
            "TypeAliasTemplate",
            "VarTemplate",
        }:
            key = "nested " + name
            row = _template(ctx, member)
        else:
            continue
        row["access"] = member.get("access", "public")
        if key in result:
            ambiguous.add(key)
        result[key] = row
    for key in ambiguous:
        del result[key]
    record["virtuals"] = json.dumps(virtuals)
    return json.dumps(result, sort_keys=True, separators=(",", ":"))
