# SPDX-License-Identifier: Apache-2.0
"""Project concrete Clang base selections back to their declared patterns."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from ....model.specialization_spelling import (
    canonical_specialization_spelling,
    specialized_template,
)
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .base_resolution import resolver_for
from .callable_alias_types import record_alias_target_id

if TYPE_CHECKING:
    from ....model.entities import RecordType
    from .context import _Decl

WITNESSED_PATTERNS = "_abicheck_template_base_witnesses"
WITNESSED_BASE_MEMBERS = "_abicheck_default_base_members"


_Site = tuple[str, int]
_Node = dict[str, Any]


def _site(node: _Node, file: str) -> _Site | None:
    """Use the file offset of the name token shared by a pattern and instance."""
    location = node.get("loc", {})
    offset = location.get("offset")
    # Macro-expanded locations have nested spelling/expansion coordinates.
    if file and type(offset) is int and location.get("file", file) == file:
        return file, offset
    return None


def _instance_sites(root: _Node, ids: set[str]) -> dict[str, set[_Site]]:
    sites: dict[str, set[_Site]] = defaultdict(set)

    def walk(node: _Node, file: str) -> str:
        file = _loc_file(node, file)
        if (
            node.get("kind") == "ClassTemplateSpecializationDecl"
            and (ident := node.get("id")) in ids
        ):
            if site := _site(node, file):
                sites[ident].add(site)
        for child in ast_inner(node):
            if isinstance(child, dict):
                file = walk(child, file)
        return file

    walk(root, "")
    return sites


def _pattern_sites(
    declarations: Iterable[tuple[_Decl, str]],
    records: Mapping[str, RecordType],
) -> dict[tuple[str, _Site], set[str]]:
    patterns: dict[tuple[str, _Site], set[str]] = defaultdict(set)
    for entry, leaf in declarations:
        key = "::".join((*entry.scope, leaf))
        record = records.get(key)
        if record is None or not record.is_template_pattern:
            continue
        if site := _site(entry.node, entry.file):
            patterns[specialized_template(key) or key, site].add(key)
    return patterns


def _base_alias_ids(instance: _Node) -> dict[str, set[str]]:
    ids: dict[str, set[str]] = defaultdict(set)
    for member in ast_inner(instance):
        if not isinstance(member, dict) or member.get("kind") not in (
            "TypeAliasDecl",
            "TypedefDecl",
        ):
            continue
        # This spelling and the base's canonical type must agree in the same
        # concrete record. The alias then supplies the exact declaration ID.
        spelling = member.get("type", {}).get("desugaredQualType")
        if spelling and (target := record_alias_target_id(member, cv_unqualified=True)):
            ids[spelling].add(target)
    return ids


def _concrete_base(
    base: _Node, node: _Node, families: Mapping[str, list[tuple[str, _Node]]]
) -> str | None:
    """The specialization *node* derives from through *base*.

    A complete class has complete bases, so the one it names is among the
    complete specializations of the same template. Clang omits the arguments
    a default supplies, which leaves the written ones as a prefix."""
    spelling = canonical_specialization_spelling(
        str(base.get("type", {}).get("desugaredQualType") or "")
    )
    template = specialized_template(spelling)
    if template is None:
        return None
    prefix = spelling[:-1]
    found = [
        (name, candidate)
        for name, candidate in families.get(template, ())
        if canonical_specialization_spelling(name).startswith((spelling, prefix + ","))
    ]
    if len(found) > 1:
        ids = _base_alias_ids(node).get(
            base.get("type", {}).get("desugaredQualType"), set()
        )
        found = [(name, c) for name, c in found if {c.get("id")} == ids]
    return found[0][0] if len(found) == 1 else None


def _attach_instance_bases(
    base_index: dict[str, _Node], records: Mapping[str, RecordType]
) -> None:
    """Link a concrete specialization to the base record its spelling hides.

    Clang writes ``Base<int, 2U>`` for a base whose record is
    ``Base<int, 2, Mode<true>>``, so the written name reaches no record."""
    concrete = {
        name: node
        for name, record in records.items()
        if not record.is_template_pattern
        and (node := base_index.get(name)) is not None
        and node.get("kind") == "ClassTemplateSpecializationDecl"
    }
    families: dict[str, list[tuple[str, _Node]]] = defaultdict(list)
    if any(node.get("bases") for node in concrete.values()):
        for name, node in base_index.items():
            if node.get("kind") == "ClassTemplateSpecializationDecl" and node.get(
                "completeDefinition"
            ):
                families[specialized_template(name) or ""].append((name, node))
    for name, node in concrete.items():
        record = records[name]
        hidden = {
            target
            for base in node.get("bases") or ()
            if (target := _concrete_base(base, node, families)) is not None
            and target in records
            and not {target, records[target].name} & set(record.resolved_bases())
        }
        if hidden:
            record.instantiated_base_patterns = tuple(sorted(hidden))


def attach_instantiated_bases(
    root: _Node,
    primary: Iterable[_Decl],
    specializations: Iterable[tuple[_Decl, str]],
    base_index: dict[str, _Node],
    records: list[RecordType],
) -> list[RecordType]:
    """Record selected partial base patterns without guessing template arguments."""
    records_by_name = {
        record.qualified_name or record.name: record for record in records
    }
    _attach_instance_bases(base_index, records_by_name)
    for name, targets in root.get(WITNESSED_PATTERNS, {}).items():
        if name in records_by_name:
            observed = tuple(target for target in targets if target in records_by_name)
            if observed:
                records_by_name[name].instantiated_base_patterns = observed
    for name, members in root.get(WITNESSED_BASE_MEMBERS, {}).items():
        if name in records_by_name:
            records_by_name[name].witnessed_base_members = tuple(members)
    partials = _pattern_sites(specializations, records_by_name)
    if not partials:
        return records
    instances = {
        name: node
        for name, node in base_index.items()
        if node.get("kind") == "ClassTemplateSpecializationDecl"
        and node.get("completeDefinition") is True
        and isinstance(node.get("id"), str)
    }
    derived = {name: node for name, node in instances.items() if node.get("bases")}
    if not derived:
        return records
    names_by_id: dict[str, set[str]] = defaultdict(set)
    for name, node in instances.items():
        names_by_id[node["id"]].add(name)
    by_id = {
        ident: next(iter(names))
        for ident, names in names_by_id.items()
        if len(names) == 1
    }
    patterns = _pattern_sites(
        ((entry, entry.node["name"]) for entry in primary if entry.node.get("name")),
        records_by_name,
    )
    sites = _instance_sites(root, set(by_id))
    resolver = resolver_for(base_index)
    edges: dict[str, set[str]] = defaultdict(set)

    def pattern_for(name: str, index: dict[tuple[str, _Site], set[str]]) -> str | None:
        locations = sites.get(instances[name]["id"], set())
        if len(locations) != 1:
            return None
        keys = index.get(
            (specialized_template(name) or "", next(iter(locations))), set()
        )
        return next(iter(keys)) if len(keys) == 1 else None

    for name, instance in derived.items():
        source = pattern_for(name, patterns) or pattern_for(name, partials)
        if source is None:
            continue
        aliases = _base_alias_ids(instance)
        for base in instance["bases"]:
            spelling = base.get("type", {}).get("desugaredQualType")
            targets = aliases.get(spelling, set())
            concrete = resolver.resolve(base, name)
            if targets:
                target = by_id.get(next(iter(targets))) if len(targets) == 1 else None
                if target is None or concrete not in (None, target):
                    continue
                concrete = target
            if concrete in instances and (selected := pattern_for(concrete, partials)):
                edges[source].add(selected)

    for name, targets in edges.items():
        record = records_by_name[name]
        record.instantiated_base_patterns = tuple(
            sorted(targets.union(record.instantiated_base_patterns or ()))
        )
    return records
