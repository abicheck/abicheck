# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Classify structural differences against findings for coverage diagnostics."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from itertools import chain
from typing import Any

from abicheck.compare.surface_coverage import Coverage, classify_coverage
from abicheck.compare.surface_delta import surface_differences
from abicheck.compare.template_instance_absence import TemplateInstanceAbsence
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import EnumType, RecordType
from abicheck.model.snapshot import AbiSnapshot
from abicheck.model.stdlib_surface import stdlib_namespaces_excluded
from abicheck.policy.public_surface_closure import resolve_public_surface
from abicheck.policy.public_surface_index import PublicSurface


def reachability_scoping_available(surfaces: Sequence[PublicSurface]) -> bool:
    """Whether "unreached" may mean "not public" on these surfaces.

    Only with real typed roots on every side, as the policy layer requires
    (``surface._demote_by_reachability``): an export-table-only surface (a PE
    whose header scoping fell back to the export table) reaches nothing, so
    every record would look private.
    """
    return all(s.resolvable and s.has_typed_roots for s in surfaces)


def nonpublic_type_identities(
    snaps: Sequence[AbiSnapshot], surfaces: Sequence[PublicSurface]
) -> set[str]:
    """Records and enums the public-surface closure reaches on neither side.

    Each is named by its canonical identity (``qualified_name or name``), the
    spelling coverage subjects and record-keyed extensions use; castxml's
    bare ``name`` is what ``all_types`` holds. ``public_types`` holds both
    spellings, and a record public under either is public.
    """
    public: set[str] = set().union(*(s.public_types for s in surfaces))
    declarations: Iterable[RecordType | EnumType] = chain.from_iterable(
        table
        for snap in snaps
        for table in (snap.declarations.types, snap.declarations.enums)
    )
    out: set[str] = set()
    for rec in declarations:
        if (rec.qualified_name or rec.name) in public or rec.name in public:
            continue
        out.add(rec.qualified_name or rec.name)
        # The structural diff labels a record by its entity id, whose scope
        # omits inline namespaces (``fmt::detail`` for ``fmt::v12::detail``);
        # name the record that way too.
        if (
            spelling := entity_id_spelling(getattr(rec, "entity_id", None))
        ) is not None:
            out.add(spelling)
    return out


def entity_id_spelling(entity_id: Any) -> str | None:
    """``scope::leaf`` of a named-scope entity id, else ``None``."""
    if entity_id is None or not entity_id.leaf_name:
        return None
    names: list[str] = []
    for seg in entity_id.scope:
        name = getattr(seg, "name", None)
        if not isinstance(name, str) or not name:
            return None
        names.append(name)
    return "::".join((*names, entity_id.leaf_name))


def uninstantiated_specializations(old: AbiSnapshot, new: AbiSnapshot) -> set[str]:
    """Old specializations the compare pipeline does not call removed
    (``TemplateInstanceAbsence``), by canonical identity and by the
    entity-id spelling the structural diff uses."""
    absence = TemplateInstanceAbsence(new, old)
    out: set[str] = set()
    for rec in old.declarations.types:
        if not absence.specialization_vanished(rec):
            continue
        out.add(rec.qualified_name or rec.name)
        # The structural diff labels the removed record by its entity id,
        # whose scope omits inline namespaces, as nonpublic_type_identities.
        if (spelling := entity_id_spelling(rec.entity_id)) is not None:
            out.add(spelling)
    return out


def classify_surface_residual(
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_document: Mapping[str, Any],
    new_document: Mapping[str, Any],
    changes: Iterable[Any],
) -> list[Coverage]:
    """Compare the recorded surface using the scope of the supplied snapshots."""
    diffs = surface_differences(old_document, new_document)
    if not diffs:
        return []
    snaps = (old, new)
    aliases = {
        alias
        for snap in snaps
        for table in (snap.declarations.typedefs, snap.declarations.typedefs_qualified)
        for alias in (table or {})
    }
    surfaces = [resolve_public_surface(snap) for snap in snaps]
    return classify_coverage(
        diffs,
        changes,
        exclude_stdlib_namespaces=stdlib_namespaces_excluded(old, new),
        typedef_surface=aliases,
        nonpublic_types=(
            nonpublic_type_identities(snaps, surfaces)
            if reachability_scoping_available(surfaces)
            else None
        ),
        uninstantiated_specializations=uninstantiated_specializations(old, new),
    )


#: Longest before/after value a residual finding quotes; a whole record's
#: projection can run to kilobytes.
_VALUE_LIMIT = 240


def _quote(value: Any) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= _VALUE_LIMIT else text[: _VALUE_LIMIT - 1] + "…"


def residual_findings(
    old: AbiSnapshot, new: AbiSnapshot, changes: Iterable[Any]
) -> list[Change]:
    """ADR-096 D3: one ``UNCLASSIFIED_SURFACE_CHANGE`` per surface difference
    that no finding in *changes* explains and no scope rule excludes.

    Only the residual becomes a finding; an out-of-scope difference carries
    its own reason and stays a coverage diagnostic. The findings join the
    raw changes before disposition, so a suppression or acknowledgment rule
    can dispose of them and the ledger keeps that visible.
    """
    from abicheck.storage.snapshot_codec import sectioned_document_for_write as doc

    coverage = classify_surface_residual(old, new, doc(old), doc(new), list(changes))
    out: list[Change] = []
    for entry in coverage:
        if entry.rule is not None:
            continue
        diff = entry.difference
        subject = diff.entity[-1] if diff.entity else "<snapshot>"
        where = ".".join(p for p in (*diff.entity[1:-1], diff.field_path) if p)
        # One finding per (entity, field): the field joins the symbol so two
        # residual fields of one entity stay two findings.
        symbol = f"{subject}#{where}" if where else subject
        out.append(
            Change(
                kind=ChangeKind.UNCLASSIFIED_SURFACE_CHANGE,
                symbol=symbol,
                description=f"Unclassified surface change: {symbol} {diff.kind}",
                old_value=_quote(diff.old),
                new_value=_quote(diff.new),
            )
        )
    return out
