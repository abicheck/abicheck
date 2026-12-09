# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Which surface differences a set of findings explains (ADR-096 D2, slice S2).

``compare/surface_delta.py`` records every surface difference; this module
decides, for each one, whether some finding accounts for it, and by which
rule. A difference no rule explains is the residual ADR-096 D3 reports.

Rules, tried in order (the first that matches is recorded):

``named``
    A finding names an entity on the difference's identity chain (its
    mangled name, qualified name or leaf name).
``owner``
    A finding *about a record* (catalog entity ``type``) names the record
    that owns the difference's entity: a
    member function (``_ZN6Widget7recolorEv`` -> ``Widget``), a constructor
    or destructor placeholder, or class metadata (``_ZTV``/``_ZTI``/
    ``_ZTS``/``_ZTT``). A record finding (added, removed, layout, vtable)
    accounts for its members and the metadata emitted for it. Owners come
    from ``model``'s structural Itanium parsers; a symbol they cannot read
    (thunks, for one) gets no owner rather than a guessed one.
``kind_field``
    A finding's kind is declared to cover a field that carries no entity
    name (a whole ``elf.needed`` list), matched component by component. :data:`KIND_FIELD_COVERAGE` holds
    those declarations until ADR-096 moves them onto ``ChangeKindMeta``.

Report-free like ``surface_delta``: only
``scripts/measure_surface_residual.py`` calls it until ADR-096 is accepted.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from abicheck.compare.surface_delta import SurfaceDifference, entity_names
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.dimensions import ChangeEntity
from abicheck.model.cxx_artifact_symbols import cxx_class_artifact_kind
from abicheck.model.export_entity_name import entity_name_components
from abicheck.model.owner_recovery import itanium_class_metadata_owner
from abicheck.model.symbol_ownership import owning_scope_components
from abicheck.model.synthetic_key import is_synthetic_dtor_key, synthetic_ctor_owner

#: Kind -> the ``(section, field path)`` locations it explains, for
#: differences that carry no entity name. A location covers itself and every
#: field below it. Every entry is a field the kind's detector reads.
KIND_FIELD_COVERAGE: Mapping[str, tuple[tuple[str, str], ...]] = {
    "needed_added": (("binary", "elf.needed"),),
    "needed_removed": (("binary", "elf.needed"),),
    "needed_order_changed": (("binary", "elf.needed"),),
    "symbol_version_required_added": (("binary", "elf.versions_required"),),
    "symbol_version_required_added_compat": (("binary", "elf.versions_required"),),
    "symbol_version_required_removed": (("binary", "elf.versions_required"),),
    "runtime_floor_raised": (("binary", "elf.versions_required"),),
    "imported_symbol_added": (("binary", "elf.imports"),),
    "imported_symbol_removed": (("binary", "elf.imports"),),
}


@dataclass(frozen=True)
class Coverage:
    """How one surface difference is explained, or that it is not."""

    difference: SurfaceDifference
    rule: str | None  # "named" | "owner" | "kind_field" | None (residual)

    @property
    def explained(self) -> bool:
        return self.rule is not None


def record_finding_names(changes: Iterable[Any]) -> frozenset[str]:
    """Names of the findings about a record (catalog entity ``type``).

    Only these may explain a difference through the record that owns it: a
    removed C function that happens to be called ``Widget`` says nothing
    about ``api::Widget``'s members.
    """
    records = [
        c for c in changes if REGISTRY.entity_for(_kind_value(c)) is ChangeEntity.TYPE
    ]
    return finding_names(records)


def _kind_value(change: Any) -> str:
    return str(getattr(change.kind, "value", change.kind))


def finding_names(changes: Iterable[Any]) -> frozenset[str]:
    """Every name a set of findings refers to an entity by."""
    names: set[str] = set()
    for c in changes:
        for value in (c.symbol, getattr(c, "qualified_name", None), c.caused_by_type):
            if value:
                names.add(str(value))
                names.add(str(value).rsplit("::", 1)[-1])
        for sym in c.affected_symbols or ():
            names.add(str(sym))
    return frozenset(names)


def _owner_of(label: str) -> str | None:
    """The record that owns the entity *label* names, or ``None``."""
    owner = synthetic_ctor_owner(label)
    if owner:
        return owner
    if is_synthetic_dtor_key(label):
        return label[1:].split("(", 1)[0] or None
    metadata = itanium_class_metadata_owner(label)
    if metadata:
        return metadata
    scope = owning_scope_components(label)
    if scope:
        return "::".join(scope)
    return _thunk_owner(label)


def _thunk_owner(label: str) -> str | None:
    """The class a ``_ZTh``/``_ZTv``/``_ZTc`` thunk adjusts into, or ``None``.

    The thunk's operand is the target member's encoding, which
    :func:`entity_name_components` peels structurally; its scope is the
    owning class. A template-specialization owner stays ``None``, as in
    :func:`itanium_class_metadata_owner`, because no finding names the
    specialization by its bare spelling.
    """
    if cxx_class_artifact_kind(label) != "thunk":
        return None
    name = entity_name_components(label)
    if name is None or not name.nested or len(name.components) < 2:
        return None
    owner = name.components[:-1]
    if any(pos < len(owner) for pos in name.template_positions):
        return None
    return "::".join(owner)


def owner_names(diff: SurfaceDifference) -> frozenset[str]:
    """Qualified and leaf names of the records owning *diff*'s entities."""
    names: set[str] = set()
    for label in diff.entity[2:]:
        owner = _owner_of(label)
        if owner:
            names.add(owner)
            names.add(owner.rsplit("::", 1)[-1])
    return frozenset(names)


def _field_components(diff: SurfaceDifference) -> list[str]:
    """The difference's location below its section, one key per component."""
    parts: list[str] = []
    for piece in (*diff.entity[1:2], diff.field_path):
        parts.extend(p for p in piece.split(".") if p)
    return parts


def _kind_covers(kinds: frozenset[str], diff: SurfaceDifference) -> bool:
    location = _field_components(diff)
    for kind in kinds:
        for section, field in KIND_FIELD_COVERAGE.get(kind, ()):
            covered = field.split(".")
            if diff.section == section and location[: len(covered)] == covered:
                return True
    return False


def classify_coverage(
    differences: Iterable[SurfaceDifference], changes: Iterable[Any]
) -> list[Coverage]:
    """Each difference with the first rule that explains it (or ``None``)."""
    change_list = list(changes)
    named = finding_names(change_list)
    records = record_finding_names(change_list)
    kinds = frozenset(_kind_value(c) for c in change_list)
    out: list[Coverage] = []
    for diff in differences:
        if entity_names(diff) & named:
            rule: str | None = "named"
        elif owner_names(diff) & records:
            rule = "owner"
        elif _kind_covers(kinds, diff):
            rule = "kind_field"
        else:
            rule = None
        out.append(Coverage(diff, rule))
    return out


__all__ = [
    "KIND_FIELD_COVERAGE",
    "Coverage",
    "classify_coverage",
    "finding_names",
    "owner_names",
    "record_finding_names",
]
