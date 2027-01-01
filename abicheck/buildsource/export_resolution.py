# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""How completely a header-backed snapshot's export table resolved against
its public contract.

Each export falls in exactly one class:

* **in contract** -- the resolved public surface admits it
  (``policy.public_surface_closure.resolve_public_surface``, passed in);
* **internal** -- outside the contract on purpose: its enclosing scope is an
  internal namespace (``detail``, ``impl`` …), a template argument is a
  type in one (``Box<detail::H>``), or
  :func:`~.export_account_decision.account_export` (the owner
  ``exported_not_public`` and the existence wording share) calls it an
  internal-namespace export or a leaked dependency;
* **unresolved** -- everything else: an export the parsed public headers do
  not let the contract place. These are the coverage gaps -- their findings
  stay UNKNOWN (ADR-049 D2) -- each with its ``account_export`` category as
  the reason.

Unresolved exports are grouped by the template or namespace that owns them,
each group with a hint naming what would resolve it, so a report can say
"template ``ns::foo`` is not declared in the parsed headers" instead of
listing every symbol.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..compare.export_names import default_export_names
from ..model.comparison_memo import comparison_memoized_pair
from ..model.cxx_artifact_symbols import (
    KIND_CONSTRUCTOR,
    KIND_DESTRUCTOR,
    cxx_class_artifact_kind,
)
from ..model.export_entity_name import entity_name_components
from ..model.vocabulary import ScopeOrigin
from .export_account_decision import account_export, accounting_context
from .export_accounting import (
    ACCOUNT_EXTERNAL_DEP,
    ACCOUNT_INTERNAL_NS,
    _entity_owner_is_internal,
    _is_internal_ns_component,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ..model.snapshot import AbiSnapshot
    from ..policy.public_surface_index import PublicSurface
    from ..policy.public_surface_query import ComparisonPublicSurfaces

__all__ = [
    "ExportResolution",
    "UnresolvedGroup",
    "contract_export_resolution",
    "export_resolution",
    "has_internal_template_argument",
    "unresolved_owner",
]

#: ``account_export`` categories that are outside the contract on purpose.
INTERNAL_CATEGORIES = frozenset({ACCOUNT_INTERNAL_NS, ACCOUNT_EXTERNAL_DEP})

_MAX_EXAMPLES = 3
_GLOBAL = "<global>"


_SOURCE_NAME = re.compile(r"(\d+)")


def _qualifying_names(span: str) -> list[str]:
    """The ``<length><identifier>`` source names of a mangled span that
    qualify another name: those followed by a further component."""
    names: list[tuple[str, int]] = []
    i = 0
    while (m := _SOURCE_NAME.search(span, i)) is not None:
        start = m.end()
        end = start + int(m.group(1))
        if end > len(span):
            break
        names.append((span[start:end], end))
        i = end
    return [name for name, end in names if end < len(span) and span[end].isdigit()]


def has_internal_template_argument(symbol: str) -> bool:
    """Whether a template argument of *symbol*'s entity names a type in an
    internal namespace (``Box<detail::H>``, ``Box<vector<ns::impl::X>>``).

    Only a source name that *qualifies* a further name counts, so a type
    that is merely called ``detail`` is not a namespace.
    """
    name = entity_name_components(symbol)
    if name is None:
        return False
    return any(
        _is_internal_ns_component(component)
        for span in name.template_arg_spans
        for component in _qualifying_names(span)
    )


def unresolved_owner(symbol: str) -> tuple[str, str]:
    """The owner of *symbol* and its kind: ``template``, ``class`` or
    ``namespace``.

    The owner is the entity name up to its first templated component (a
    template); for a class artifact the class (a vtable, typeinfo or VTT
    names it; a structor or thunk has a final member component); otherwise the enclosing scope.
    ``<global>`` for an unscoped or C symbol, and for a name the mangling
    walker does not model.
    """
    name = entity_name_components(symbol)
    if name is None:
        return _GLOBAL, "namespace"
    comps = name.components
    if name.template_positions:
        return "::".join(comps[: min(name.template_positions) + 1]), "template"
    artifact = cxx_class_artifact_kind(symbol)
    if artifact is not None:
        owner = (
            comps[:-1]
            if artifact in {"thunk", KIND_CONSTRUCTOR, KIND_DESTRUCTOR}
            else comps
        )
        return ("::".join(owner) if owner else _GLOBAL), "class"
    scope = comps[:-1]
    return ("::".join(scope) if scope else _GLOBAL), "namespace"


_TAIL = (
    "pass the header that declares it with -H (or its include root), or "
    "record it as internal in a policy file"
)


def _hint(owner: str, kind: str, declared: bool) -> str:
    if owner == _GLOBAL:
        return (
            f"no parsed public header declares these: {_TAIL.replace('it', 'them', 1)}"
        )
    if kind == "template" and declared:
        return (
            f"template `{owner}` is public, but these instantiations' template "
            "arguments are not public types: expose the argument types, or "
            "record the instantiations as internal in a policy file"
        )
    if kind == "namespace":
        return (
            f"no parsed public header declares these exports of namespace "
            f"`{owner}`: {_TAIL.replace('it', 'them', 1)}"
        )
    if kind == "class":
        if declared:
            return (
                f"class `{owner}` is declared in the parsed public headers, but "
                "these C++ ABI symbols were not matched to its public contract"
            )
        return f"class `{owner}` has no confirmed public-header declaration: {_TAIL}"
    return f"{kind} `{owner}` is not declared in the parsed public headers: {_TAIL}"


@dataclass(frozen=True)
class UnresolvedGroup:
    """Unresolved exports sharing one owning template or namespace."""

    owner: str
    #: ``template``, ``class`` or ``namespace`` (:func:`unresolved_owner`)
    owner_kind: str
    count: int
    #: ``account_export`` category -> count, the reasons the exports stay out
    reasons: Mapping[str, int]
    examples: tuple[str, ...]
    hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "owner_kind": self.owner_kind,
            "count": self.count,
            "reasons": dict(sorted(self.reasons.items())),
            "examples": list(self.examples),
            "hint": self.hint,
        }


@dataclass(frozen=True)
class ExportResolution:
    """One snapshot's export-table resolution (see module docstring)."""

    total: int
    in_contract: int
    internal: int
    unresolved_groups: tuple[UnresolvedGroup, ...] = field(default=())

    @property
    def unresolved(self) -> int:
        return self.total - self.in_contract - self.internal

    @property
    def unresolved_ratio(self) -> float:
        return self.unresolved / self.total if self.total else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "in_contract": self.in_contract,
            "internal": self.internal,
            "unresolved": self.unresolved,
            "unresolved_ratio": round(self.unresolved_ratio, 4),
            "unresolved_groups": [g.to_dict() for g in self.unresolved_groups],
        }


def export_resolution(
    snapshot: AbiSnapshot,
    contract_public: frozenset[str],
    admitted_templates: Mapping[str, str] | None = None,
    declared_templates: frozenset[str] = frozenset(),
) -> ExportResolution | None:
    """Classify *snapshot*'s export table against *contract_public* (the
    resolved public symbols), or ``None`` when it has no export table or no
    header provenance (no contract to resolve against).

    *admitted_templates* is the contract's admitted instantiation map
    (``policy.admitted_templates.admitted_template_map``). Both are passed by
    a caller that may import policy, as is *declared_templates* (the
    ``::``-joined templates the parsed public headers declare), which picks
    each template group's hint.
    """
    if not snapshot.from_headers:
        return None
    names = default_export_names(snapshot)
    if names is None:
        return None
    exported = frozenset(names)
    ctx = accounting_context(snapshot, exported, admitted_templates)
    declared_classes = {
        rec.qualified_name or rec.name
        for rec in snapshot.declarations.types
        if rec.origin is ScopeOrigin.PUBLIC_HEADER
    }
    in_contract = internal = 0
    members: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for sym in sorted(exported):
        if sym in contract_public:
            in_contract += 1
            continue
        category = account_export(sym, ctx).category
        if (
            category in INTERNAL_CATEGORIES
            or _entity_owner_is_internal(sym)
            or has_internal_template_argument(sym)
        ):
            internal += 1
            continue
        members[unresolved_owner(sym)].append((sym, category))
    groups = sorted(
        (
            UnresolvedGroup(
                owner=owner,
                owner_kind=kind,
                count=len(entries),
                reasons=dict(Counter(cat for _, cat in entries)),
                examples=tuple(sym for sym, _ in entries[:_MAX_EXAMPLES]),
                hint=_hint(
                    owner,
                    kind,
                    owner in declared_templates
                    if kind == "template"
                    else owner in declared_classes,
                ),
            )
            for (owner, kind), entries in members.items()
        ),
        key=lambda g: (-g.count, g.owner),
    )
    return ExportResolution(
        total=len(exported),
        in_contract=in_contract,
        internal=internal,
        unresolved_groups=tuple(groups),
    )


def contract_export_resolution(
    snapshot: AbiSnapshot, surfaces: ComparisonPublicSurfaces | object | None = None
) -> ExportResolution | None:
    """:func:`export_resolution` against *snapshot*'s own resolved contract,
    read from *surfaces* (the comparison's shared resolutions) when it is a
    ``ComparisonPublicSurfaces``; anything else resolves anew."""
    if not snapshot.from_headers:
        return None
    exported = default_export_names(snapshot)
    if exported is None:
        return None
    from ..policy.public_surface_query import (
        ComparisonPublicSurfaces,
        public_surface_of,
    )

    if not isinstance(surfaces, ComparisonPublicSurfaces):
        surfaces = None
    surface = public_surface_of(snapshot, surfaces)
    return comparison_memoized_pair(
        "contract_export_resolution",
        snapshot,
        surface,
        lambda: _resolved_against(snapshot, surface, exported),
    )


def _resolved_against(
    snapshot: AbiSnapshot, surface: PublicSurface, exported: set[str] | frozenset[str]
) -> ExportResolution | None:
    from ..policy.class_metadata_identity import class_metadata_owner_confirmed
    from ..policy.public_template_instantiations import (
        admitted_template_exports,
        public_template_names,
    )

    # The public contract already confirms findings on metadata whose class
    # is an exact public type. Apply the same proof in the export census.
    metadata = {
        symbol
        for symbol in exported - surface.public_symbols
        if class_metadata_owner_confirmed(
            symbol, surface.exact_type_identities, surface.class_owner_scopes
        )
    }
    return export_resolution(
        snapshot,
        frozenset(surface.public_symbols | metadata),
        admitted_template_exports(snapshot, surface),
        frozenset("::".join(t) for t in public_template_names(snapshot)),
    )


def undocumented_exports(snapshot: AbiSnapshot, exported: frozenset[str]) -> int:
    """``undocumented_export_count`` with the contract's admitted template
    instantiations documented, as ``exported_not_public`` accounts them."""
    from ..policy.admitted_templates import admitted_template_map
    from .export_account_decision import undocumented_export_count

    return undocumented_export_count(
        snapshot, exported, admitted_template_map(snapshot)
    )
