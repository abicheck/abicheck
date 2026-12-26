# SPDX-License-Identifier: Apache-2.0
"""Read template definitions without treating a dependent pattern as a layout."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from xml.etree.ElementTree import Element

from ....model import Fact, RecordType, TypeField
from ....model.aggregate_spelling import anonymous_member_name
from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from ....model.identity import (
    Namespace,
    canonicalize_type_param_references,
    entity_id_for_type,
)
from ....model.specialization_spelling import specialized_template, split_top_level
from ...nested_aggregate import declarator, nested_member_type, unnamed_enum_type
from ..scope_segments import flat_names
from .context import CastxmlParserContext
from .location import access_level, decl_is_public, qualified_name, source_location
from .scope import scope_path


def friend_templates(
    ctx: CastxmlParserContext, node: Element
) -> tuple[str, ...] | None:
    inventory = node.get("friend_templates")
    if inventory is None:
        # An explicit, even if unreadable, CastXML inventory takes precedence.
        # Only complete ordinary definitions can match the Clang table.
        joined = ctx.clang_semantics.friend_template_grants
        if (
            not joined
            or node.tag not in {"Struct", "Class"}
            or node.get("incomplete") == "1"
            or not node.get("name")
            or any(
                not isinstance(segment, Namespace) for segment in scope_path(ctx, node)
            )
        ):
            return None
        return joined.get(qualified_name(ctx, node))
    names = set()
    for idref in inventory.split():
        target = ctx.resolve(idref)
        if target is None or target.tag != "ClassTemplate" or not target.get("name"):
            return None
        names.add(qualified_name(ctx, target))
    return tuple(sorted(names))


def _partial_argument(spelling: str) -> str:
    """Unify the standard enable_if alias with its equivalent member type."""
    candidate = spelling.removeprefix("typename ").removeprefix("::")
    template = candidate.removesuffix("::type")
    owner = specialized_template(template)
    if not (
        (owner == "std::enable_if" and candidate != template)
        or (owner == "std::enable_if_t" and candidate == template)
    ):
        return spelling
    args = [
        part.strip() for part in split_top_level(template.partition("<")[2][:-1], ",")
    ]
    if len(args) == 2 and args[1] == "void":
        args.pop()
    return f"std::enable_if_t<{', '.join(args)}>"


def _fields(
    definition: Element, spelling: Callable[[str], str]
) -> tuple[
    list[TypeField],
    dict[str, EmbeddedAggregate],
    dict[str, EmbeddedAggregate],
    EmbeddedAggregate | None,
]:
    """The flat fields, the injected groups, the unnamed records of the members
    and *definition* itself as an unnamed record."""
    fields: list[TypeField] = []
    anonymous: dict[str, EmbeddedAggregate] = {}
    embedded: dict[str, EmbeddedAggregate] = {}
    own: list[EmbeddedAggregateMember] = []
    unnamed = 0
    for node in definition.iterfind("PatternField"):
        name = node.get("name", "")
        nested = node.find("Definition")
        shape = None
        written = node.get("type_spelling", "")
        if nested is not None:
            members, groups, inner, shape = _fields(nested, spelling)
            if shape is None:
                continue
            if name:
                embedded[name] = shape
            else:
                fields.extend(members)
                embedded.update(inner)
                unnamed += 1
                own.append(
                    EmbeddedAggregateMember(
                        anonymous_member_name(unnamed), nested_member_type(shape), None
                    )
                )
                anchor = min(f.name for f in members)
                anonymous[anchor] = EmbeddedAggregate(
                    shape.kind,
                    tuple(
                        EmbeddedAggregateMember(f.name, f.type, f.bitfield_bits)
                        for f in members
                    ),
                )
                anonymous.update(
                    {f"{anchor}/{key}": value for key, value in groups.items()}
                )
                continue
        if name:
            width = node.get("bit_width")
            bits = (
                int(width) if width and len(width) <= 10 and width.isdecimal() else None
            )
            written = spelling(written) or "<unnamed>"
            fields.append(
                TypeField(
                    name=name,
                    type=written,
                    access=access_level(node),
                    bitfield_bits=bits,
                    is_bitfield=width is not None,
                )
            )
            own.append(
                EmbeddedAggregateMember(
                    name,
                    nested_member_type(shape, declarator(written))
                    if shape
                    else unnamed_enum_type(written),
                    bits,
                )
            )
    kind = definition.get("kind", "struct")
    whole = EmbeddedAggregate(kind, tuple(own)) if own else None
    return fields, anonymous, embedded, whole


def _pattern(
    ctx: CastxmlParserContext, node: Element, definition: Element
) -> RecordType | None:
    partial = node.tag == "ClassTemplatePartialSpecialization"
    primary = ctx.resolve(node.get("template", "")) if partial else node
    if primary is None or primary.tag != "ClassTemplate" or not primary.get("name"):
        return None
    if node.get("access") in {"private", "protected"} or primary.get("access") in {
        "private",
        "protected",
    }:
        return None
    names = tuple(p.get("name", "") for p in node.iterfind("TemplateParameter"))

    def spelling(text: str) -> str:
        return canonicalize_type_param_references(text, names)

    leaf = primary.get("name", "")
    if partial:
        args = [a.get("spelling", "") for a in node.iterfind("TemplateArgument")]
        if not args or not all(args):
            return None
        leaf += "<" + ", ".join(spelling(_partial_argument(arg)) for arg in args) + ">"
        constraints = []
        for parameter in node.iterfind("TemplateParameter"):
            if concept_id := parameter.get("concept"):
                concept = ctx.resolve(concept_id)
                declaration = parameter.get("declaration")
                if concept is None or not declaration:
                    return None
                constraints.append(
                    f"{qualified_name(ctx, concept)}: {spelling(declaration)}"
                )
        constraints.extend(
            spelling(c.get("expression", "")) for c in node.iterfind("Constraint")
        )
        if constraints:
            leaf += " requires (" + " && ".join(constraints) + ")"
    scope = scope_path(ctx, node)
    qualified = "::".join((*flat_names(scope), leaf)) if scope else None
    fields, anonymous, embedded, _ = _fields(definition, spelling)
    bases: list[str] = []
    virtual_bases: list[str] = []
    for base in definition.iterfind("PatternBase"):
        bucket = virtual_bases if base.get("virtual") == "1" else bases
        bucket.append(spelling(base.get("type_spelling", "")))
    kind = definition.get("kind", "struct")
    return RecordType(
        name=leaf,
        qualified_name=qualified,
        qualified_name_fact=Fact.present(qualified),
        kind=kind,
        is_union=kind == "union",
        is_template_pattern=node.tag
        in {"ClassTemplate", "ClassTemplatePartialSpecialization"},
        entity_id=entity_id_for_type(scope, leaf),
        source_location=source_location(ctx, node),
        fields=fields,
        bases=bases,
        virtual_bases=virtual_bases,
        anonymous_aggregates=anonymous or None,
        embedded_aggregates=embedded or None,
        cxx_friend_templates=friend_templates(ctx, definition),
    )


def template_records(ctx: CastxmlParserContext) -> list[RecordType]:
    if ctx.root.get("template_definitions") != "1":
        return []
    records = [
        record
        for tag in ("ClassTemplate", "ClassTemplatePartialSpecialization")
        for node in ctx.root.iterfind(tag)
        if decl_is_public(ctx, node)
        and (definition := node.find("Definition")) is not None
        and (record := _pattern(ctx, node, definition)) is not None
    ]
    keys = Counter(record.qualified_name or record.name for record in records)
    return [
        record for record in records if keys[record.qualified_name or record.name] == 1
    ]
