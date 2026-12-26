# SPDX-License-Identifier: Apache-2.0
"""A function whose class result became ``const``, or stopped being it.

``R get()`` and ``const R get()`` return in the same place under the same
symbol, so the signature comparison drops the qualifier and an old client
works. A rebuilt client sees it ([basic.lval], [over.ics.rank]):

* ``const`` added: ``get().change()`` and ``R &&r = get()`` do not compile;
* ``const`` removed: every such use compiles, and an overload set with ``R &&``
  beside ``const R &`` chooses the first instead of the second.

A ``const`` on a result of arithmetic, enumeration or pointer type has no
effect ([expr.type]/2). So the finding needs both spellings resolved to one
type that is known to be a class: a record of the snapshot or a template's
specialization. A member of a class template is compared by ``source_names``.
"""

from __future__ import annotations

from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fact import replace_with_fact_sync
from .slot_types import SlotPair, SlotTypes
from .typedef_type_identity import CType

__all__ = ["became_const", "grade_result_const", "graded"]

_RULE = "result_const.source_only"
_GAINED = "A rebuilt client cannot change the returned object or bind R && to it."
_LOST = "Every use compiles; an overload that takes R && is now the better match."
#: Class templates of the standard library. A Clang snapshot does not say what an
#: unrecorded name is, and an alias template such as ``enable_if_t`` can be ``int``.
_STANDARD_CLASSES = frozenset(
    f"{scope}{name}"
    for scope in ("", "std::")
    for name in "array basic_string basic_string_view bitset complex deque forward_list function "
    "list map multimap multiset optional pair priority_queue queue set shared_ptr span "
    "stack tuple unique_ptr unordered_map unordered_multimap unordered_multiset "
    "unordered_set variant vector weak_ptr".split()
)


def _object_type(ctype: CType) -> tuple[bool, CType]:
    """Whether the type itself is ``const``, and the type without that."""
    const = False
    while ctype[0] == "alias":
        const |= "const" in ctype[1]
        ctype = ctype[3]
    if ctype[0] != "leaf":
        return False, ctype
    return const or "const" in ctype[1], ("leaf", frozenset(), *ctype[2:])


def _specializations(slot: SlotPair) -> bool:
    """Whether both frontends resolved the slot to one specialization."""
    entity = slot.old.entity
    return bool(entity) and "<" in str(entity) and entity == slot.new.entity


def _is_class(ctype: CType, slot: SlotPair) -> bool:
    """A recorded class, a resolved specialization or a standard class template."""
    if ctype[0] != "leaf":
        return False
    kind, _, name = str(ctype[2]).partition(" ")
    if kind == "record" or _specializations(slot):
        return True
    return kind == "?" and len(ctype) > 3 and name in _STANDARD_CLASSES


def _own_const(spelling: str | None) -> tuple[bool, str] | None:
    """A name's own ``const`` and the name; ``None`` for a declarator."""
    if spelling is None or any(mark in spelling for mark in "*&([<"):
        return None
    words = spelling.split()
    return "const" in words, " ".join(word for word in words if word != "const")


def became_const(types: SlotTypes, symbol: str) -> bool | None:
    """Whether the result became ``const``; ``None`` for any other change."""
    slot = types.returned[symbol]
    if slot is None or len({slot.old.entity, slot.new.entity} - {None}) > 1:
        return None
    if (pair := types.types[slot]) is not None:
        (was, one), (now, other) = map(_object_type, pair)
        same = one == other and _is_class(one, slot)
    else:
        # The name has namesakes, but both frontends resolved it.
        before, after = _own_const(slot.old.spelling), _own_const(slot.new.spelling)
        if before is None or after is None:
            return None
        (was, name), (now, renamed) = before, after
        same = name == renamed and _specializations(slot)
    return now if same and was != now else None


def graded(change: Change, now: bool) -> Change:
    """*change* with the verdict of a result that became ``const`` (*now*) or lost it."""
    return replace_with_fact_sync(
        change,
        effective_verdict=Verdict.API_BREAK if now else Verdict.COMPATIBLE_WITH_RISK,
        modulation_rule=_RULE,
        modulation_reason=_GAINED if now else _LOST,
    )


def grade_result_const(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the finding of the spelling comparison, which reports the change
    as a break where an alias hides that the class is the same."""
    if not any(change.kind is ChangeKind.FUNC_RETURN_CHANGED for change in changes):
        return changes
    if not (old.from_headers and new.from_headers):
        return changes
    types = SlotTypes(old, new)
    out: list[Change] = []
    for change in changes:
        if (
            change.kind is ChangeKind.FUNC_RETURN_CHANGED
            and change.effective_verdict is None
            and (now := became_const(types, change.symbol)) is not None
        ):
            change = graded(change, now)
        out.append(change)
    return out
