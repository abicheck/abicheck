# SPDX-License-Identifier: Apache-2.0
"""A private or protected overload that takes calls from a public one.

Overload resolution comes before the access check ([class.access]/6). With
``int open(int)`` public, a private ``int open(double)`` is the better match for
``open(3.0)``, and the call that converted its argument no longer compiles. The
same holds for ``T &get()`` beside a public ``const T &get() const`` on an object
that is not ``const``. A deleted overload does the same
(``deleted_overload_added``).

Adding a function is otherwise compatible, so the finding becomes a source break
only with a proof that such a call exists. For arguments of the new overload's
own types, each argument and the object is a better match, a tie or a worse
match than for a public overload that both releases have. The call fails unless
the new overload is worse somewhere and better nowhere.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from enum import IntEnum

from ..model import AbiSnapshot, AccessLevel, Function
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fact import replace_with_fact_sync
from .callable_keys import callable_key
from .cxx_type_identity import Scope
from .overload_exact_match import Tie, argument_type, reference_tie
from .slot_types import SlotPair, SlotTypes, written_param
from .typedef_type_identity import ARITHMETIC, CType, Unproven

__all__ = ["grade_inaccessible_overloads"]

_HIDDEN = (AccessLevel.PRIVATE, AccessLevel.PROTECTED)
_REASON = "Overload resolution chooses it for calls of the public overload."


class _Match(IntEnum):
    """How the new overload matches one argument, against the public one."""

    WORSE = -1
    TIE = 0
    BETTER = 1


def _references(public: str, hidden: str) -> _Match | None:
    """For one type behind the two references (``""`` for a value)."""
    if reference_tie(public, hidden) is not Tie.NEVER:
        return _Match.TIE
    if public == "const &":
        return _Match.BETTER
    # ``T &`` and ``T &&`` accept no common argument.
    return _Match.WORSE if hidden == "const &" else None


def _arithmetic(ctype: CType) -> bool:
    return ctype[0] == "leaf" and set(str(ctype[2]).split()) <= ARITHMETIC


def _adds_const(source: CType, target: CType) -> bool:
    """``T *`` to ``const T *``."""
    if source[0] != "*" or target[0] != "*":
        return False
    pointee, qualified = source[-1], target[-1]
    return (
        pointee[0] in ("leaf", "*")
        and qualified[0] == pointee[0]
        and qualified[1] == pointee[1] | {"const"}
        and qualified[2:] == pointee[2:]
    )


def _argument(pair: tuple[CType, CType] | None) -> _Match | None:
    """The match of an argument that has the new parameter's type."""
    if pair is None:
        return None
    try:
        (public, theirs), (hidden, ours) = map(argument_type, pair)
    except Unproven:
        return None
    if theirs == ours:
        return _references(public, hidden)
    if public == "&":
        return None  # binds no value of another type
    converts = _arithmetic(theirs) and _arithmetic(ours)
    if converts and "void" not in (theirs[2], ours[2]):
        return _Match.BETTER
    if _adds_const(ours, theirs):
        return _Match.BETTER
    return _Match.WORSE if _adds_const(theirs, ours) else None


def _object(public: Function, hidden: Function) -> _Match | None:
    """The match of an object that both functions accept."""
    if public.is_static or hidden.is_static:
        return _Match.TIE
    kinds = {public.ref_qualifier or "", hidden.ref_qualifier or ""}
    if kinds == {"&", "&&"}:
        # Only ``const &`` accepts what ``&&`` accepts.
        lvalue = public if public.ref_qualifier == "&" else hidden
        if not lvalue.is_const:
            return None
        return _Match.BETTER if lvalue is public else _Match.WORSE
    return _Match(int(public.is_const) - int(hidden.is_const))


def _required(function: Function) -> int:
    return sum(param.default is None for param in function.params)


def _matches(
    public: Function, hidden: Function, types: SlotTypes, scope: Scope
) -> Iterator[list[_Match]]:
    """The matches of every call that both accept, by its number of arguments."""
    first = _object(public, hidden)
    if first is None:
        return
    found = [first]
    shortest = max(_required(public), _required(hidden))
    if shortest == 0:
        yield list(found)
    for count, (theirs, ours) in enumerate(
        zip(public.params, hidden.params, strict=False), 1
    ):
        slot = SlotPair(written_param(theirs), written_param(ours), scope, True)
        entities = {slot.old.entity, slot.new.entity} - {None}
        match = _argument(types.types[slot]) if len(entities) < 2 else None
        if match is None:
            return
        found.append(match)
        if count >= shortest:
            yield list(found)


def _takes_a_call(
    hidden: Function, publics: Iterable[Function], types: SlotTypes
) -> bool:
    scope = types.scopes[hidden.mangled]
    takes = False
    for public in publics:
        for found in _matches(public, hidden, types, scope):
            if _Match.WORSE in found and _Match.BETTER not in found:
                return False  # a public overload keeps such a call
            takes = True
    return takes


def _plain(function: Function) -> bool:
    return not (function.is_deleted or function.is_variadic or "<" in function.name)


def grade_inaccessible_overloads(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the additions of the module docstring as source breaks."""
    if not (old.from_headers and new.from_headers):
        return changes
    added = {
        change.symbol: function
        for change in changes
        if change.kind is ChangeKind.FUNC_ADDED
        and change.effective_verdict is None
        and (function := new.function_map.get(change.symbol)) is not None
        and function.access in _HIDDEN
        and _plain(function)
    }
    if not added:
        return changes
    keys = {callable_key(function) for function in added.values()} - {None}
    publics: dict[str | None, list[Function]] = {}
    for symbol, function in new.function_map.items():
        key = callable_key(function)
        before = old.function_map.get(symbol) if key in keys else None
        if (
            before is not None
            and before.access not in _HIDDEN
            and function.access not in _HIDDEN
            and _plain(function)
        ):
            publics.setdefault(key, []).append(function)
    types = SlotTypes(new, new)
    taking = {
        symbol
        for symbol, function in added.items()
        if _takes_a_call(function, publics.get(callable_key(function), ()), types)
    }
    return [
        replace_with_fact_sync(
            change,
            effective_verdict=Verdict.API_BREAK,
            modulation_rule="inaccessible_overload.takes_a_call",
            modulation_reason=_REASON,
        )
        if change.kind is ChangeKind.FUNC_ADDED and change.symbol in taking
        else change
        for change in changes
    ]
