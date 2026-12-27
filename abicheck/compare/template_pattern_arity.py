# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Mandatory template arity of a class-template *pattern* record.

A backend that models a class template as its pattern (the clang and
gcc-plugin header backends: ``KMb`` with ``is_template_pattern``) records no
``KMb<int>`` instantiation record whose spelled arity could be counted, so
the recorded parameter defaults (``RecordType.template_param_defaults_fact``,
ADR-085 D1) are the only witness of how many arguments a use must spell.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from abicheck.compare.qualified_name_normalization import strip_inline_abi_namespaces
from abicheck.compare.template_default_evidence import heads_modelled
from abicheck.compare.template_surface import (
    qualified_name_lookup,
    reconciled_public_functions,
    strip_template_args,
)
from abicheck.compare.typedef_respelling import elided_default_templates
from abicheck.compare.uninstantiated_records import graph_min_args
from abicheck.diff_helpers import make_change
from abicheck.model.availability import FactStatus
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.execution_cache import memoized
from abicheck.model.source_contract_evidence import (
    ContractEvidenceByName,
    public_reachability,
)
from abicheck.model.source_name_table import (
    TEMPLATE_PARAMETERS,
    decode_parameters,
    family_rows,
    mandatory_parameters,
)
from abicheck.model.stdlib_surface import stdlib_namespaces_excluded
from abicheck.model.vocabulary import ScopeOrigin
from abicheck.name_classification import STDLIB_TYPE_NAMESPACE_PREFIXES

if TYPE_CHECKING:
    from abicheck.model import AbiSnapshot, Function, RecordType
    from abicheck.model.change import Change


def pattern_mandatory_arity(rec: RecordType) -> int | None:
    """The number of *rec*'s template parameters with no default, or ``None``
    when *rec* is no pattern or its defaults were not recorded (castxml).

    Defaults are trailing, so that count is exactly the arguments every use
    must spell. Known limit: the fact does not mark a parameter pack, which
    reads as a parameter with no default. The header's own parameter list
    (:func:`_required_parameters`) does, and is preferred where recorded.
    """
    if not rec.is_template_pattern:
        return None
    fact = rec.template_param_defaults_fact
    if fact is None or fact.status != FactStatus.PRESENT or fact.value is None:
        return None
    return sum(1 for d in fact.value if d is None)


@memoized(maxsize=16384)
def count_top_level_template_args(name: str) -> int | None:
    """Count the top-level template arguments in ``name<...>``; ``None`` with no
    ``<``. Commas inside ``(...)``/``[...]`` (a function type's parameters) and
    the ``>`` of a ``->`` arrow are not argument separators.

    ``Foo<int, std::pair<int, char>>`` → 2, ``std::function<void(int, int)>`` → 1.
    """
    if "<" not in name:
        return None
    depth = group = args = 0
    for i, ch in enumerate(name):
        if ch == ">" and name[i - 1 : i] == "-":
            continue
        if ch in "([":
            group += 1
        elif ch in ")]":
            group -= 1
        elif ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(depth - 1, 0)
        elif ch == "," and depth == 1 and group == 0:
            args += 1
    return args + 1


class ArityEvidence(StrEnum):
    """What an arity observation counts -- two different quantities.

    ``PATTERN`` is the number of parameters with no default (a lower bound on
    what any use spells); ``INSTANTIATION`` is how many arguments one concrete
    ``Foo<int, int>`` spells, defaults included. The two are never compared
    with each other: ``Foo<T, U = int>`` is 1 by pattern and 2 by instantiation.
    """

    EXACT_PATTERN = "exact_pattern"
    PATTERN = "pattern"
    INSTANTIATION = "instantiation"


@dataclass
class ArityObservations:
    """Per template identity, the arities observed under each evidence kind."""

    arities: dict[str, dict[ArityEvidence, set[int]]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(set))
    )
    # Which declaration kinds ("function"/"type") contributed each identity.
    sources: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    # Whether the public headers' template heads were recorded: then a stem's
    # own declaration answers, and what one use spells is no evidence.
    heads_known: bool = False
    is_public: ContractEvidenceByName = field(default_factory=ContractEvidenceByName)

    def add(self, stem: str, kind: ArityEvidence, arity: int, source: str) -> None:
        self.arities[stem][kind].add(arity)
        self.sources[stem].add(source)


def _record_identity(rec: RecordType) -> str:
    """The namespace-qualified spelling of *rec* (``a::Box``), falling back to
    the bare ``name`` when the backend recorded no qualification."""
    return rec.qualified_name or rec.name


def _required_parameters(snap: AbiSnapshot) -> dict[str, int]:
    """Per class or alias template, the arguments every use has to spell."""
    rows = family_rows(snap.cxx_source_names or {}, TEMPLATE_PARAMETERS)
    return {
        name: mandatory_parameters(decode_parameters(value))
        for name, value in rows.items()
    }


def collect_arity_observations(
    snap: AbiSnapshot, funcs: list[Function]
) -> ArityObservations:
    """Every template arity *snap* witnesses, keyed by qualified template stem."""
    obs = ArityObservations(heads_known=heads_modelled(snap))
    exclude_stdlib = stdlib_namespaces_excluded(snap, snap)
    required = _required_parameters(snap)
    name_of, hdr = qualified_name_lookup(snap), bool(snap.from_headers)
    for f in funcs:
        qname = name_of(f)
        arity = count_top_level_template_args(qname)
        if arity is None:
            continue
        stem = strip_template_args(qname)
        if exclude_stdlib and stem.startswith(STDLIB_TYPE_NAMESPACE_PREFIXES):
            continue
        owner = qname.partition("<")[0]
        if owner != stem and owner in required:
            continue  # the arguments are its class's, whose list is known
        obs.add(stem, ArityEvidence.INSTANTIATION, arity, "function")
        # ADR-084: an export-only function proves no public contract.
        obs.is_public.add(stem, f, header_parsed=hdr)
    minimums = {**(snap.class_template_min_args or {}), **required}
    for stem, arity in minimums.items():
        obs.add(stem, ArityEvidence.EXACT_PATTERN, arity, "type")
        obs.is_public.confirm(stem)
    for t in snap.declarations.types:
        # A partial pattern can carry a constraint after its template-id.
        ident = _record_identity(t).partition(" requires ")[0]
        arity = pattern_mandatory_arity(t)
        kind = ArityEvidence.PATTERN
        if arity is None:
            arity, kind = (
                count_top_level_template_args(ident),
                ArityEvidence.INSTANTIATION,
            )
        if arity is None:
            continue
        stem = strip_template_args(ident)
        if t.origin is ScopeOrigin.SYSTEM_HEADER or (
            exclude_stdlib and stem.startswith(STDLIB_TYPE_NAMESPACE_PREFIXES)
        ):
            continue  # a dependency's template is not this library's to change
        obs.add(stem, kind, arity, "type")
        if t.origin == ScopeOrigin.PUBLIC_HEADER:
            obs.is_public.confirm(stem)
    # The headers' own count, for a dependency's template too. A name that lacks
    # its inline namespace takes the count only if one template can have it.
    in_graph = graph_min_args(snap)
    loose: dict[tuple[str, ...], set[str]] = {}
    for template in in_graph:
        loose.setdefault(strip_inline_abi_namespaces(template), set()).add(template)
    for stem, kinds in obs.arities.items():
        names = loose.get(strip_inline_abi_namespaces(stem), set())
        name = stem if stem in names else next(iter(names), "")
        if ArityEvidence.EXACT_PATTERN in kinds or not name:
            continue
        if name == stem or len(names) == 1:
            kinds[ArityEvidence.EXACT_PATTERN].add(in_graph[name])
    return obs


def comparable_min_arities(
    old: ArityObservations, new: ArityObservations, stem: str
) -> tuple[ArityEvidence, int, int] | None:
    """``(kind, old_min, new_min)`` for *stem* under the strongest evidence kind both
    sides recorded, or ``None`` when the sides share none (unknown, not a break).

    A pattern's mandatory count is preferred: a growing instantiation minimum
    can also mean only that the library stopped exporting its smallest use. When
    the old side already had an instantiation with the new minimum's arity,
    that is what happened (a variadic ``tuple<int>`` beside ``tuple<int, int>``),
    so the counts show no added parameter. It is not read at all when both
    sides recorded their template heads (*heads_known*).
    """
    old_kinds, new_kinds = old.arities.get(stem, {}), new.arities.get(stem, {})
    for kind in (
        ArityEvidence.EXACT_PATTERN,
        ArityEvidence.PATTERN,
        ArityEvidence.INSTANTIATION,
    ):
        if old.heads_known and new.heads_known and kind is ArityEvidence.INSTANTIATION:
            break
        if old_kinds.get(kind) and new_kinds.get(kind):
            new_min = min(new_kinds[kind])
            if kind is ArityEvidence.INSTANTIATION and new_min in old_kinds[kind]:
                return None
            return kind, min(old_kinds[kind]), new_min
    return None


def _takes_a_pack(stem: str, sides: Iterable[Iterable[Function]]) -> bool:
    """Whether a symbol shows that *stem* takes a parameter pack (``J...E``), so
    the arguments one use writes count no parameters."""
    leaf = stem.rpartition("::")[2]
    pack = re.compile(rf"(?<!\d){len(leaf)}{re.escape(leaf)}I[a-z]*J")
    return any(pack.search(f.mangled or "") for side in sides for f in side)


def detect_mandatory_template_param_added(
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> list[Change]:
    """Report templates whose number of mandatory parameters grew.

    Two kinds of evidence, compared only like with like
    (``compare.template_pattern_arity.comparable_min_arities``): a template
    pattern's count of parameters without a default, when the backend records
    defaults, and the smallest argument count among a stem's instantiations.
    Pattern evidence wins when both sides have it (a rising instantiation
    minimum can also mean the smallest instantiation was dropped); a stem
    with no shared evidence kind reports nothing. Keys are qualified names.

    Without headers only instantiations are seen, and ``f<int>`` that became
    ``f<int, int>`` says that the template has one more parameter, never that
    the parameter has no default. So no argument count is read there.
    """
    if not (old.from_headers and new.from_headers):
        return []
    reconciled_old, reconciled_new = reconciled_public_functions(old, new)
    old_obs = collect_arity_observations(old, reconciled_old)
    new_obs = collect_arity_observations(new, reconciled_new)

    # Two spellings of one specialization, one with its defaults written out.
    elided = elided_default_templates(reconciled_old, reconciled_new)

    changes: list[Change] = []
    for stem in sorted(set(old_obs.arities) & set(new_obs.arities)):
        # Pattern vs pattern, instantiation vs instantiation -- never mixed.
        mins = comparable_min_arities(old_obs, new_obs, stem)
        if mins is None:
            continue
        kind, old_min, new_min = mins
        if new_min <= old_min or (
            kind is ArityEvidence.INSTANTIATION
            and strip_inline_abi_namespaces(stem) in elided
        ):
            continue
        if kind is ArityEvidence.INSTANTIATION and _takes_a_pack(
            stem, (reconciled_old, reconciled_new)
        ):
            continue
        # ADR-044 D1 / ADR-084: public only with header/source evidence.
        subject_is_public = old_obs.is_public.has(stem) or new_obs.is_public.has(stem)
        # A stem seen only as a class (function) template is a type (function)
        # finding; one both contributed to falls back to the kind's entity.
        contributing = old_obs.sources.get(stem, set()) | new_obs.sources.get(
            stem, set()
        )
        entity_discriminator = (
            next(iter(contributing)) if len(contributing) == 1 else None
        )
        changes.append(
            make_change(
                ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED,
                symbol=stem,
                name=stem,
                entity_discriminator=entity_discriminator,
                old=str(old_min),
                **public_reachability(subject_is_public),
                new=str(new_min),
                old_value=f"min_arity={old_min}",
                new_value=f"min_arity={new_min}",
            )
        )

    return changes
