# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""Demote what an older snapshot listed of an endless specialization chain
(ADR-062 D2 fallback; bug class ``storage.cross_generation_spelling_drift``).

Completing ``future<T>`` can name ``future<future<T>>`` and so on. Before
generation 151 the header frontends followed such a chain to their round limit
and recorded every level; from 151 on they stop where a template sits more than
two levels inside itself, unless a header writes it. An older baseline then
holds classes, members and aliases that the newer snapshot does not.

A stored record does not say whether a header wrote it, so no load-time rewrite
is sound. Comparison annotates the finding instead: only across that boundary,
only between header snapshots, never for an exported function, and only for

* a class that nests one template three or more levels deep and that the older
  side alone has, or has complete;
* a helper template's instantiation for the argument of such a class
  (``future_base<X>`` beside ``future<X>``), while the newer side still has
  other instantiations of the helper;
* what is declared inside one of these. A declaration that only mentions one
  in its type is no part of it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..demangle import demangle
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from ..model.special_member_identity import split_demangled_signature
from ..model.specialization_nesting import nesting_depths, self_nesting
from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)
from ..model.surface_facts import is_binary_exported
from ..model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX
from .generation_drift_demotion import GENERATION_DRIFT_REASON, GENERATION_DRIFT_RULE

__all__ = ["CHAIN_END_GENERATION", "demote_specialization_chain_drift"]

#: The first extractor generation that ends a self-nesting chain itself.
CHAIN_END_GENERATION = 151

_FUNCTION_KINDS = frozenset(
    {ChangeKind.FUNC_REMOVED, ChangeKind.INLINE_FUNCTION_REMOVED}
)
_TYPE_KINDS = frozenset(
    {
        ChangeKind.INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API,
        ChangeKind.LAYOUT_UNVERIFIABLE,
        ChangeKind.TYPE_BECAME_OPAQUE,
        ChangeKind.TYPE_REMOVED,
    }
)
_QUALIFIER = re.compile(r"\b(?:\w+::)+")
#: ``typedefs`` names the alias's class in the finding's text alone.
_ALIAS_SCOPE = re.compile(r"\((.+)::\w+\)$")


def _specializations(scope: str) -> frozenset[str]:
    """The class-template specializations *scope* consists of, without the
    namespaces of their arguments: a demangled name writes the inline ones."""
    spelled = canonical_specialization_spelling(scope)
    return frozenset(
        _QUALIFIER.sub("", part)
        for part in split_top_level(spelled, "::")
        if part.endswith(">")
    )


def _recorded(snapshot: AbiSnapshot, *, opaque: bool) -> frozenset[str]:
    return frozenset().union(
        *(
            _specializations(record.name)
            for record in snapshot.declarations.types
            if record.is_opaque == opaque and "<" in record.name
        )
    )


@dataclass(frozen=True)
class _ChainEnds:
    """What the older side alone has of its endless chains."""

    classes: frozenset[str]
    #: Templates the newer side still has some instantiation of.
    kept: frozenset[str]

    @classmethod
    def between(cls, old: AbiSnapshot, new: AbiSnapshot) -> _ChainEnds:
        present = _recorded(new, opaque=False)
        gone = _recorded(old, opaque=False) - present
        # The last level of a chain was declared only.
        gone |= _recorded(old, opaque=True) - present - _recorded(new, opaque=True)
        return cls(
            frozenset(c for c in gone if self_nesting(c) > 2),
            frozenset(c.partition("<")[0] for c in present),
        )

    def _holds(self, specialization: str) -> bool:
        if specialization in self.classes:
            return True
        template, _, arguments = specialization.partition("<")
        return template in self.kept and any(
            f"{chain}<{arguments}" in self.classes
            for chain in nesting_depths(arguments)
            if chain != template
        )

    def contain(self, scope: str) -> bool:
        """Whether *scope* is, or lies in, such a class or its helper."""
        return any(map(self._holds, _specializations(scope)))

    def explain(self, change: Change, old: AbiSnapshot) -> bool:
        if change.kind in _TYPE_KINDS:
            return self.contain(change.qualified_name or change.symbol)
        if change.kind in _FUNCTION_KINDS:
            return _is_local(change.symbol, old) and self.contain(_owner(change.symbol))
        if change.kind is ChangeKind.TYPEDEF_REMOVED:
            alias = _ALIAS_SCOPE.search(change.description)
            return alias is not None and self.contain(alias[1])
        if change.kind is ChangeKind.INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API:
            gone = change.removed_instantiations or ()
            return bool(gone) and all(
                _is_local(one.mangled, old) and self.contain(_enclosing(one.demangled))
                for one in gone
            )
        return False


def _is_local(symbol: str, old: AbiSnapshot) -> bool:
    """Whether *old* has the function and no program can link to it."""
    function = old.function_map.get(symbol)
    return function is not None and not is_binary_exported(function)


def _enclosing(demangled: str) -> str:
    """The scope of a demangled function, without its return type."""
    split = split_demangled_signature(demangled)
    name = canonical_specialization_spelling(split[0] if split else demangled)
    scope, operator, _ = name.partition("::operator")
    if not operator:
        scope = "::".join(split_top_level(name, "::")[:-1])
    return split_top_level(scope, " ")[-1]


def _owner(symbol: str) -> str:
    """The class a function's linker name or placeholder key puts it in."""
    if symbol.startswith(SYNTHETIC_CTOR_KEY_PREFIX):
        split = split_demangled_signature(symbol[len(SYNTHETIC_CTOR_KEY_PREFIX) :])
        return split[0] if split else ""
    if symbol.startswith("~"):
        return symbol[1:]
    return _enclosing(demangle(symbol, accept_macho_prefix=True) or "")


def demote_specialization_chain_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Annotate them as ``COMPATIBLE_WITH_RISK`` (see the module docstring)."""
    if not old_generation < CHAIN_END_GENERATION <= new_generation:
        return
    if not (old.from_headers and new.from_headers):
        return
    ends = _ChainEnds.between(old, new)
    if not ends.classes:
        return
    for change in changes:
        if change.effective_verdict is not None or not ends.explain(change, old):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation}; before generation "
            f"{CHAIN_END_GENERATION} a template that names itself nested in itself "
            "was recorded to an arbitrary depth)"
        )
