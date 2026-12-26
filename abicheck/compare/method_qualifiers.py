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

"""Changes to C++ member qualifiers with a uniquely identified declaration."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from itertools import chain

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.mangled_name import (
    itanium_scope_components_with_template_positions,
    msvc_scope_components,
)
from ..model.snapshot import AbiSnapshot
from ..model.surface_facts import EXPORT_STUB_TYPE
from .internal_linkage import has_internal_linkage
from .public_surface import reconciled_function_surfaces
from .pure_virtual_peers import PureVirtualPeers

_ReplacementKey = tuple[tuple[str, ...], frozenset[int], tuple[str, ...]]


def _replacement_candidates(
    functions: Iterable[Function],
) -> dict[_ReplacementKey, list[Function]]:
    """Group disappeared symbols by scoped name and explicit parameters."""
    candidates: dict[_ReplacementKey, list[Function]] = defaultdict(list)
    for fn in functions:
        template_positions: frozenset[int] = frozenset()
        if parsed := itanium_scope_components_with_template_positions(fn.mangled):
            components, template_positions = parsed
            name = tuple(components)
        elif scoped := msvc_scope_components(fn.mangled):
            name = tuple(scoped)
        elif "::" in fn.name:
            name = (fn.name,)
        else:
            # An unqualified display name does not identify a class member.
            continue
        candidates[
            name, template_positions, tuple(param.type for param in fn.params)
        ].append(fn)
    return candidates


def diff_method_qualifiers(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Compare stable symbols and one-to-one qualifier replacements."""
    changes: list[Change] = []
    disappeared: list[Function] = []
    old_by_mangled, new_by_mangled = reconciled_function_surfaces(old, new)
    pure_peers = PureVirtualPeers(new)  # a now-pure virtual has no new symbol
    # --- Same-mangled checks: Itanium encodes neither static-ness (Widget::bar()
    # and static Widget::bar() share a symbol) nor pure-virtual-ness ---
    for mangled, f_old in old_by_mangled.items():
        f_new = new_by_mangled.get(mangled) or pure_peers.of(f_old)
        if f_new is None:
            disappeared.append(f_old)
            continue

        if EXPORT_STUB_TYPE in (f_old.return_type, f_new.return_type):
            continue  # an export-table record states no member property
        if f_old.is_static != f_new.is_static and not (
            has_internal_linkage(f_old) or has_internal_linkage(f_new)
        ):
            changes.append(
                make_change(
                    ChangeKind.FUNC_STATIC_CHANGED,
                    symbol=mangled,
                    name=f_old.name,
                    old_value=str(f_old.is_static),
                    new_value=str(f_new.is_static),
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )

        if not f_old.is_pure_virtual and f_new.is_pure_virtual:
            kind = (
                ChangeKind.FUNC_VIRTUAL_BECAME_PURE
                if f_old.is_virtual
                else ChangeKind.FUNC_PURE_VIRTUAL_ADDED
            )
            changes.append(
                make_change(
                    kind,
                    symbol=mangled,
                    name=f_old.name,
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )

    # A qualifier change can move the mangling. Attribute it only if the
    # disappeared and appeared sets each have one symbol for this declaration.
    appeared = [
        fn for symbol, fn in new_by_mangled.items() if symbol not in old_by_mangled
    ]
    if not disappeared or not appeared:
        return changes
    qualifiers = {
        (fn.is_static, fn.is_const, fn.is_volatile, fn.ref_qualifier or "")
        for fn in chain(disappeared, appeared)
    }
    if len(qualifiers) == 1:
        return changes
    removed = _replacement_candidates(disappeared)
    added = _replacement_candidates(appeared)
    for key, old_candidates in removed.items():
        new_candidates = added.get(key)
        if (
            len(old_candidates) != 1
            or new_candidates is None
            or len(new_candidates) != 1
        ):
            continue
        f_old, f_new = old_candidates[0], new_candidates[0]
        if (
            f_old.is_variadic is not None
            and f_new.is_variadic is not None
            and f_old.is_variadic != f_new.is_variadic
        ):
            continue
        if f_old.is_static != f_new.is_static:
            changes.append(
                make_change(
                    ChangeKind.FUNC_STATIC_CHANGED,
                    symbol=f_old.mangled,
                    name=f_old.name,
                    old_value=str(f_old.is_static),
                    new_value=str(f_new.is_static),
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )
        if f_old.is_const != f_new.is_const or f_old.is_volatile != f_new.is_volatile:
            changes.append(
                make_change(
                    ChangeKind.FUNC_CV_CHANGED,
                    symbol=f_old.mangled,
                    name=f_old.name,
                    old_value=f"const={f_old.is_const} volatile={f_old.is_volatile}",
                    new_value=f"const={f_new.is_const} volatile={f_new.is_volatile}",
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )

        # Ref-qualifier change (&/&&) — also changes mangled name
        old_rq = f_old.ref_qualifier or ""
        new_rq = f_new.ref_qualifier or ""
        if old_rq != new_rq:
            changes.append(
                make_change(
                    ChangeKind.FUNC_REF_QUAL_CHANGED,
                    symbol=f_old.mangled,
                    name=f_old.name,
                    old=repr(old_rq),
                    new=repr(new_rq),
                    old_value=old_rq or "(none)",
                    new_value=new_rq or "(none)",
                    entity_id=f_old.entity_id or f_new.entity_id,
                )
            )

    return changes
