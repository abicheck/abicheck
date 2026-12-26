# SPDX-License-Identifier: Apache-2.0
"""What else changed in a function whose symbol changed too.

A mangled name holds a function's scope, parameters and cv- and ref-qualifiers.
Its result type, ``static``, access, ``noexcept``, default arguments, ``inline``
and ``= delete`` are not in it. Every detector of those facts joins the two
sides by symbol, so a release that changes a parameter *and* the result showed
one function gone and another added, and the second edit was nowhere in the
report. This detector joins what the symbol join leaves over by the name a
caller writes and reports those facts with the kinds they have on their own.

It adds nothing to the verdict: the old symbol was exported and is gone, which
is the break. The pair must be one declaration, not two overloads that came and
went:

* both sides are read from headers and the old symbol was exported;
* the function template instantiations are left to ``diff_templates``;
* the parameter lists are equal, or, for the only two declarations of the name
  left over, one is an edit of the other: they share at least half of the longer
  list, or they are the only declarations of the name and as long as each other.
"""

from __future__ import annotations

import copy
import functools
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from difflib import SequenceMatcher
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..diff_default_value_reliability import (
    default_value_fingerprint_comparison_unreliable,
)
from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.mangled_name import itanium_scope_components_with_template_positions
from ..model.snapshot_reliability import both_header_aware
from ..model.source_name_table import (
    INLINE_NAMESPACE,
    family_rows,
    without_inline_namespaces,
)
from .declaration_facts import access_changes
from .export_names import default_export_names
from .function_lifecycle import inline_changes
from .function_signature import (
    FunctionSignatureIndex,
    function_signature_changes,
    function_signature_index,
)
from .parameter_facts import ParameterView, parameter_default_changes
from .public_surface import reconciled_function_surfaces

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change

__all__ = ["replaced_declarations"]

#: The signature findings about a fact the symbol does not hold. The others
#: (parameters, ref-qualifier) are what the replaced symbol already says.
_UNMANGLED = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.FUNC_NOEXCEPT_ADDED,
        ChangeKind.FUNC_NOEXCEPT_REMOVED,
        ChangeKind.FUNC_VIRTUAL_NOEXCEPT_ADDED,
        ChangeKind.CTOR_EXPLICIT_ADDED,
        ChangeKind.CTOR_EXPLICIT_REMOVED,
    }
)


def _types(function: Function) -> tuple[str, ...]:
    return tuple(p.type for p in function.params)


def _by_name(
    functions: Iterable[Function], snapshot: AbiSnapshot
) -> dict[str, list[Function]]:
    """The functions under the name a caller writes: no inline namespace."""
    written = without_inline_namespaces(
        family_rows(snapshot.cxx_source_names or {}, INLINE_NAMESPACE)
    )
    out: dict[str, list[Function]] = defaultdict(list)
    for function in functions:
        parsed = itanium_scope_components_with_template_positions(function.mangled)
        if parsed is None or parsed[1]:
            continue
        out[written("::".join(parsed[0]))].append(function)
    return out


def _one_is_an_edit(old: Function, new: Function, alone: bool) -> bool:
    was, now = _types(old), _types(new)
    shared = sum((Counter(was) & Counter(now)).values())
    if shared and 2 * shared >= max(len(was), len(now)):
        return True
    return alone and len(was) == len(now)


def _pairs(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[tuple[Function, Function]]:
    old_map, new_map = reconciled_function_surfaces(old, new)
    before, after = default_export_names(old), default_export_names(new)
    if before is None or after is None:
        return
    gone = [
        f
        for symbol, f in old_map.items()
        if symbol not in new_map and symbol in before and symbol not in after
    ]
    if not gone:
        return
    fresh = _by_name((f for s, f in new_map.items() if s not in old_map), new)
    if not fresh:
        return
    old_names, new_names = (
        _by_name(m.values(), side) for m, side in ((old_map, old), (new_map, new))
    )
    for name, left in _by_name(gone, old).items():
        right = list(fresh.get(name, ()))
        rest = []
        for f in left:
            same = [g for g in right if _types(g) == _types(f)]
            if len(same) == 1:
                right.remove(same[0])
                yield f, same[0]
            else:
                rest.append(f)
        alone = len(old_names[name]) == len(new_names[name]) == 1
        if len(rest) == len(right) == 1 and _one_is_an_edit(rest[0], right[0], alone):
            yield rest[0], right[0]


def _aligned(
    old: ParameterView, new: ParameterView
) -> tuple[ParameterView, ParameterView]:
    """Both views cut to the parameters the two declarations share: by name and
    type, so that an ``int`` added before another is not taken for it, or by
    type where a side has no names."""
    if old.types is None or new.types is None or len(old.types) == len(new.types):
        return old, new
    was, now = list(old.types), list(new.types)
    if old.names is not None and new.names is not None:
        was = [f"{t} {n}" for t, n in zip(old.types, old.names)]
        now = [f"{t} {n}" for t, n in zip(new.types, new.names)]
    blocks = SequenceMatcher(None, was, now, autojunk=False).get_matching_blocks()
    at = [(b.a + k, b.b + k) for b in blocks for k in range(b.size)]

    def cut(view: ParameterView, places: list[int]) -> ParameterView:
        out = copy.copy(view)
        if view.defaults is not None:
            out.defaults = tuple(view.defaults[i] for i in places)
        if view.names is not None:
            out.names = tuple(view.names[i] for i in places)
        return out

    return cut(old, [i for i, _ in at]), cut(new, [j for _, j in at])


def _changes(
    f_old: Function,
    f_new: Function,
    sides: tuple[AbiSnapshot, AbiSnapshot],
    indexes: tuple[FunctionSignatureIndex, FunctionSignatureIndex],
    same_backend: bool,
) -> list[Change]:
    symbol, name = f_old.mangled, f_old.name
    entity_id = f_old.entity_id or f_new.entity_id
    old, new = indexes[0].entity_for(f_old), indexes[1].entity_for(f_new)
    out = [
        change
        for change in function_signature_changes(
            symbol,
            name,
            old,
            new,
            entity_id=entity_id,
            old_declaration=(f_old, sides[0]),
        )
        if change.kind in _UNMANGLED
    ]
    out += access_changes(
        symbol, name, old, new, entity_id=entity_id, is_variable=False
    )
    if f_new.is_deleted is True and f_old.is_deleted is not True:
        out.append(
            make_change(
                ChangeKind.FUNC_DELETED, symbol=symbol, name=name, entity_id=entity_id
            )
        )
    else:
        out += inline_changes(
            symbol, name, old, new, entity_id=entity_id, still_exported=False
        )
    # With equal parameters ``method_qualifiers`` pairs the two and says so.
    if f_old.is_static != f_new.is_static and _types(f_old) != _types(f_new):
        out.append(
            make_change(
                ChangeKind.FUNC_STATIC_CHANGED,
                symbol=symbol,
                name=name,
                old_value=str(f_old.is_static),
                new_value=str(f_new.is_static),
                entity_id=entity_id,
            )
        )
    if same_backend:
        views = _aligned(
            indexes[0].parameters_for(f_old), indexes[1].parameters_for(f_new)
        )
        out += parameter_default_changes(
            symbol,
            name,
            *views,
            entity_id=entity_id,
            value_comparison_unreliable=functools.partial(
                default_value_fingerprint_comparison_unreliable, *sides, None, None
            ),
        )
    return out


@registry.detector("replaced_declarations")
def replaced_declarations(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """The changes of a re-mangled function that its symbol does not show."""
    if not both_header_aware(old, new):
        return []
    pairs = list(_pairs(old, new))
    if not pairs:
        return []
    indexes = (
        function_signature_index(old.canonical_ir, [f for f, _ in pairs]),
        function_signature_index(new.canonical_ir, [f for _, f in pairs]),
    )
    same_backend = old.ast_producer == new.ast_producer
    return [
        change
        for f_old, f_new in pairs
        for change in _changes(f_old, f_new, (old, new), indexes, same_backend)
    ]
