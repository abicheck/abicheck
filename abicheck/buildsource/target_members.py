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

"""Which compile and link steps of a build belong to a set of its targets.

Shared by the collection side (:mod:`.target_scope`) and the build-evidence
diff (:mod:`.build_diff`), so both draw the line in the same place.
"""

from __future__ import annotations

from ..model.link_facts import claimed_inputs, link_key, normalize_source_path
from .build_evidence import BuildEvidence, CompileUnit, LinkUnit, TargetKind

__all__ = ["Members", "split_library_units", "split_units"]

#: A dependency of these kinds ships as its own file, so what it was compiled
#: with is not part of the dependent library.
_SEPARATE_KINDS = frozenset({TargetKind.SHARED_LIBRARY, TargetKind.EXECUTABLE})


def split_library_units(
    ev: BuildEvidence,
) -> tuple[list[CompileUnit], list[CompileUnit]]:
    """*ev*'s compile units: the analyzed library's, and other targets'.

    All of them are the library's while no target is known to be it.
    """
    if not ev.library_targets:
        return list(ev.compile_units), []
    return split_units(ev, set(ev.library_targets))


def split_units(
    ev: BuildEvidence, roots: set[str]
) -> tuple[list[CompileUnit], list[CompileUnit]]:
    members = Members(ev, roots)
    own: list[CompileUnit] = []
    foreign: list[CompileUnit] = []
    for unit in ev.compile_units:
        (foreign if members.owns(unit) is False else own).append(unit)
    return own, foreign


class Members:
    """Membership of compile and link units in a set of root targets."""

    def __init__(self, ev: BuildEvidence, roots: set[str]) -> None:
        self.targets = _static_closure(ev, roots)
        self._links = {link_key(u): u for u in ev.link_units}
        self._claims = claimed_inputs(ev.link_units)
        self._roots = {r for r in roots if r in self._links}

    def owns(self, unit: CompileUnit) -> bool | None:
        """True/False when the build says so, ``None`` when it does not."""
        if unit.target_id:
            return unit.target_id in self.targets
        users: set[str] = set()
        for path in (unit.output, unit.source):
            if path:
                users |= self._claims.get(normalize_source_path(path), set())
        return bool(users & self._roots) if users else None

    def owns_link(self, unit: LinkUnit) -> bool:
        if unit.target_id:
            return unit.target_id in self.targets
        return link_key(unit) in self._roots or bool(
            self._claims.get(normalize_source_path(unit.output), set()) & self._roots
        )


def _static_closure(ev: BuildEvidence, roots: set[str]) -> set[str]:
    """*roots* and every target whose objects end up inside them."""
    by_id = {t.id: t for t in ev.targets}
    closure = set(roots)
    stack = list(roots)
    while stack:
        target = by_id.get(stack.pop())
        for dep_id in target.dependencies if target is not None else []:
            dep = by_id.get(dep_id)
            if dep_id in closure or (dep is not None and dep.kind in _SEPARATE_KINDS):
                continue
            closure.add(dep_id)
            stack.append(dep_id)
    return closure
