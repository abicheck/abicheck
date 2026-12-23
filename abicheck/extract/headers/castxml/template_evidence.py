# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Read template observations added by CastXML #335."""

from __future__ import annotations

from xml.etree.ElementTree import Element

from ....model.identity import canonicalize_type_param_references
from ....model.template_default_table import TemplateDefaults, template_default_key
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..clang.template_default_entries import (
    TemplateDefaultEntry,
    public_template_defaults,
)
from .context import CastxmlParserContext
from .location import qualified_name, source_location
from .source_contracts import written_constraint_spelling
from .type_resolution import type_name

NATIVE_TEMPLATE_EVIDENCE = "abicheck-native-template-evidence"


def deduction_guide_entries(
    ctx: CastxmlParserContext,
) -> list[tuple[str, str, str]] | None:
    guides = ctx.root.findall("DeductionGuide")
    fallback = ctx.clang_semantics.deduction_guides
    if not guides and ctx.root.get(NATIVE_TEMPLATE_EVIDENCE) != "1":
        return fallback

    entries = []
    for guide in guides:
        target = ctx.id_map.get(guide.get("template", ""))
        location = source_location(ctx, guide)
        # Both producers feed the existing comparison keys using the source
        # signature. Clang's canonical printer can change namespace and alias
        # spelling between releases.
        spelling = guide.get("type_spelling")
        if (
            target is None
            or target.tag != "ClassTemplate"
            or not location
            or not spelling
        ):
            return fallback
        subject = qualified_name(ctx, target)
        if "(anonymous)" in subject.split("::"):
            continue
        parameters = tuple(
            p.get("name", "") for p in guide.findall("TemplateParameter")
        )
        signature = canonicalize_type_param_references(spelling, parameters)
        if guide.get("explicit") == "1":
            signature += "\n  explicit"
        constraints = written_constraint_spelling(ctx, guide, parameters)
        if constraints != "[]":
            signature += "\n  written constraints " + constraints
        entries.append((f"{subject}: {signature}", subject, location.rsplit(":", 1)[0]))
    return entries


def defined_class_templates(
    ctx: CastxmlParserContext, public_definitions: dict[str, bool] | None
) -> dict[str, bool] | None:
    # CastXML's location is the first declaration, while defined=1 means
    # a definition anywhere in the TU. Keep the join's definition-site scope:
    # a public forward declaration can have a private definition.
    forward_only: set[str] = set()
    for template in ctx.root.iterfind("ClassTemplate"):
        if template.get("defined") != "0":
            continue
        location = source_location(ctx, template)
        if (
            location
            and classify_origin(
                location.rsplit(":", 1)[0],
                ctx.pub_header_segs,
                ctx.pub_dir_segs,
                have_public_set=ctx.have_public_set,
            )
            == ScopeOrigin.PUBLIC_HEADER
        ):
            forward_only.add(qualified_name(ctx, template))
    if public_definitions is None:
        return None
    return {
        name: value
        for name, value in public_definitions.items()
        if name not in forward_only
    }


def _default_spelling(ctx: CastxmlParserContext, parameter: Element) -> str | None:
    # Preserve the printed contract for comparability with the Clang table.
    # The type reference also covers abbreviated or absent type spellings.
    written = parameter.get("default")
    ref = parameter.get("default_type")
    if ref and ref in ctx.id_map:
        resolved = type_name(ctx, ref)
        if (
            resolved
            and "?" not in resolved
            and (not written or resolved.endswith("::" + written))
        ):
            return resolved
    return written


def _public_owner(ctx: CastxmlParserContext, node: Element) -> bool:
    """Reject local declarations and non-public or unnamed enclosing records."""
    seen: set[str] = set()
    while node.get("access", "public") == "public":
        owner = node.get("context", "")
        if not owner or owner in seen or owner not in ctx.id_map:
            return False
        seen.add(owner)
        node = ctx.id_map[owner]
        if node.tag == "Namespace":
            return True
        if node.tag not in {"Struct", "Class", "Union"} or not node.get("name"):
            return False
    return False


def template_entries(
    ctx: CastxmlParserContext,
    owners: set[str] | None = None,
) -> list[TemplateDefaultEntry]:
    """Use qualified owner names and function signatures to separate overloads."""
    families = {
        "ClassTemplate": "class",
        "FunctionTemplate": "function",
        "TypeAliasTemplate": "alias",
        "VarTemplate": "variable",
    }
    entries: list[TemplateDefaultEntry] = []
    for node in ctx.root:
        family = families.get(node.tag)
        if not family or not node.get("name"):
            continue
        if owners is not None and node.get("context", "") not in owners:
            continue
        if not _public_owner(ctx, node):
            continue
        location = source_location(ctx, node)
        if not location:
            continue
        params = node.findall("TemplateParameter")
        names = tuple(param.get("name", "") for param in params)

        defaults = tuple(
            canonicalize_type_param_references(value, names)
            if (value := _default_spelling(ctx, param))
            else None
            for param in params
        )
        subject = qualified_name(ctx, node)
        if family == "function":
            signature = node.get("type_spelling")
            if not signature:
                continue
            subject += f"({canonicalize_type_param_references(signature, names)})"
        key = template_default_key(family, subject)
        entries.append((key, defaults, location.rsplit(":", 1)[0]))
    return entries


def native_template_defaults(
    ctx: CastxmlParserContext,
) -> dict[str, TemplateDefaults] | None:
    """Use XML when the Clang default table was unavailable."""
    if ctx.root.get(NATIVE_TEMPLATE_EVIDENCE) != "1":
        return None
    entries = template_entries(ctx)
    for row in ctx.root.iterfind("AbicheckNestedTemplate"):
        entries.append(
            (
                row.attrib["key"],
                tuple(p.get("default") for p in row),
                row.attrib["header"],
            )
        )
    return (
        public_template_defaults(entries, ctx.pub_header_segs, ctx.pub_dir_segs)
        if entries
        else None
    )
