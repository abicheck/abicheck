# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Read template observations added by CastXML #335."""

from __future__ import annotations

from ....model.identity import canonicalize_type_param_references
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from .context import CastxmlParserContext
from .location import qualified_name, source_location
from .source_contracts import written_constraint_spelling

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
