# SPDX-License-Identifier: Apache-2.0
"""Compare the declared overloads of one function template.

A row of ``model/source_name_table`` holds each overload's result, parameters
and qualifiers with the template parameters spelled by position. An overload
that differs is always a finding. What it is graded as follows from which old
uses the new declaration provably still takes: a call only, or every use that
names the function.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from itertools import chain
from typing import NamedTuple

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_name_table import (
    CONSTRUCTOR,
    any_parameter,
    binds_an_lvalue,
    mandatory_parameters,
    parameter_marks,
    type_parameters,
)
from ..model.template_default_table import TemplateDefaults, template_default_key
from .pattern_member_types import unqualified
from .result_const import graded
from .scope_names import finding
from .template_heads import Head

__all__ = [
    "OverloadContext",
    "Signature",
    "TemplateDefaultsTable",
    "template_function_changes",
]

TemplateDefaultsTable = Mapping[str, TemplateDefaults]

#: Qualifiers that only widen what a member can be called on. ``&`` and ``&&``
#: narrow it.
_WIDENING = frozenset({"const", "volatile"})


class Signature(NamedTuple):
    result: str
    parameters: tuple[str, ...]
    qualifiers: str

    @property
    def types(self) -> tuple[str, ...]:
        """The parameter types without the mark of a default argument."""
        return tuple(_type(p) for p in self.parameters)

    @property
    def key(self) -> str:
        """The signature's name in the rows that describe an overload."""
        qualifiers = f" {self.qualifiers}" if self.qualifiers else ""
        return f"({', '.join(self.types)}){qualifiers}"

    def takes(self, count: int) -> bool:
        """Whether a call with *count* arguments can select it."""
        mandatory = mandatory_parameters(self.parameters)
        unbounded = any(parameter_marks(p)[1] for p in self.parameters)
        return mandatory <= count and (unbounded or count <= len(self.parameters))

    def text(self, name: str) -> str:
        text = f"{name}({', '.join(self.types)})"
        return " ".join(filter(None, (self.result, text, self.qualifiers)))


@dataclass(frozen=True)
class OverloadContext:
    """What the headers say about one overload set besides its signatures.

    A pair holds the old side and the new one.
    """

    defaults: tuple[TemplateDefaultsTable | None, TemplateDefaultsTable | None]
    heads: tuple[Mapping[str, list[Head]], Mapping[str, list[Head]]]
    #: Whether the library may export an instance that has no record on the new
    #: side.
    instance_unmatched: Callable[[], bool]
    #: The old functions of this name that are no templates.
    plain_overloads: Callable[[], list[Signature]]
    #: A signature with the aliases of its side read through.
    read: tuple[Callable[[Signature], Signature], Callable[[Signature], Signature]]


def _type(parameter: str) -> str:
    spelled, pack, _ = parameter_marks(parameter)
    return spelled + ("..." if pack else "")


def _defaulted(parameter: str) -> bool:
    return parameter_marks(parameter)[2]


def _signatures(value: str | None) -> list[Signature]:
    return [
        Signature(str(result), tuple(map(str, parameters)), str(qualifiers))
        for result, parameters, qualifiers in json.loads(value or "[]")
    ]


def _parameter_defaults(
    name: str, signature: Signature, table: TemplateDefaultsTable | None
) -> TemplateDefaults:
    """The template parameter list of one overload, or ``None`` if unknown."""
    leaf = name.rpartition("::")[2]
    if leaf == CONSTRUCTOR:
        owner = name.rpartition("::")[0]
        name = f"{owner}::{owner.rpartition('::')[2]}"
    function = f"{signature.result or 'void'} ({', '.join(signature.types)})"
    function = " ".join(filter(None, (function, signature.qualifiers)))
    return (table or {}).get(template_default_key("function", f"{name}({function})"))


def _sole_head(heads: Mapping[str, list[Head]], signature: Signature) -> Head | None:
    """What the one template with this *signature* states besides it."""
    found = heads.get(signature.key, [])
    return found[0] if len(found) == 1 else None


def _pack_takes_every_use(
    name: str, old: Signature, new: Signature, context: OverloadContext
) -> bool:
    """Whether *new*'s trailing pack provably takes what *old*'s last
    parameters took, written explicitly or deduced.

    A pack deduces each element by itself. So every parameter it absorbs must
    have had a template parameter of its own, named nowhere else, with no
    default (``f(1, {})`` relies on one), and together these must be the last
    template parameters in order (``f<int, long>`` fills them by position). A
    constraint on either declaration can tell the two apart.
    """
    if not new.parameters:
        return False
    was, now = (
        _sole_head(side, signature)
        for side, signature in zip(context.heads, (old, new), strict=True)
    )
    if was is None or now is None or was.flags != now.flags:
        return False
    if "constrained" in now.flags:
        return False
    element, pack, _ = parameter_marks(new.parameters[-1])
    head = new.parameters[:-1]
    taken = old.parameters[len(head) :]
    if not pack or not taken or head != old.parameters[: len(head)]:
        return False
    if old.result != new.result or old.qualifiers != new.qualifiers:
        return False
    named = [type_parameters(text) for text in (element, *taken)]
    if any(len(indexes) != 1 for indexes in named):
        return False
    first, *absorbed = (indexes[0] for indexes in named)
    if absorbed != list(range(first, first + len(taken))):
        return False
    form = any_parameter(element)
    if any(any_parameter(t) != form for t in taken):
        return False
    elsewhere = {
        index for text in (old.result, *head) for index in type_parameters(text)
    }
    before, after = (
        _parameter_defaults(name, signature, table)
        for signature, table in zip((old, new), context.defaults, strict=True)
    )
    return (
        not elsewhere & set(absorbed)
        and before == (None,) * (first + len(taken))
        and after == (None,) * (first + 1)
    )


def _loses_result_const(old: Signature, new: Signature) -> bool:
    """Whether only the ``const`` of the result itself went: every use of the
    old one compiles. Aliases are read through and a scalar has none by then."""
    return old.result != new.result == unqualified(old.result)


def _takes_every_call(old: Signature, new: Signature, aliases_read: bool) -> bool:
    """Whether every call of *old* is one of *new*: the same types, with only
    defaulted parameters or a wider qualifier added."""
    before, after = set(old.qualifiers.split()), set(new.qualifiers.split())
    count = len(old.parameters)
    return (
        (old.result == new.result or (aliases_read and _loses_result_const(old, new)))
        and before <= after
        and after - before <= _WIDENING
        and new.types[:count] == old.types
        and all(
            _defaulted(now) or not _defaulted(was)
            for was, now in zip(old.parameters, new.parameters, strict=False)
        )
        and all(map(_defaulted, new.parameters[count:]))
    )


def _only_gains_defaults(old: Signature, new: Signature) -> bool:
    return old.types == new.types and old.qualifiers == new.qualifiers


def _takes_copies(old: Signature, new: Signature) -> bool:
    """Whether a default of the constructor *new* lets it take one argument by a
    reference that binds an object of its own class better than ``const &``."""
    return mandatory_parameters(new.parameters) <= 1 < mandatory_parameters(
        old.parameters
    ) and binds_an_lvalue(new.parameters[0])


def _joins_shorter_calls(
    old: Signature, new: Signature, others: Iterable[Signature]
) -> bool:
    """Whether a default of *new* makes it a candidate for a call that one of
    *others* took alone. Neither has to win ([over.match.best]): ``f(1)`` is
    ambiguous between ``f(A)`` and ``f(A, int = 0)``."""
    counts = range(
        mandatory_parameters(new.parameters), mandatory_parameters(old.parameters)
    )
    return any(other.takes(count) for other in others for count in counts)


def _added(
    display: str, old_set: list[Signature], gained: list[Signature], constructor: bool
) -> Change:
    """An overload beside the old ones: it can take over an old call."""
    text = "; ".join(s.text(display) for s in gained)
    # The address of a name with one declaration was unambiguous before.
    single = len(old_set) == 1 and not constructor
    return finding(
        ChangeKind.OVERLOAD_ADDED if single else ChangeKind.FUNC_ADDED,
        display,
        f"Template overload added to {display}: {text}",
        "; ".join(s.text(display) for s in old_set),
        text,
    )


def _respelled(
    display: str, old: Signature, new: Signature, *, pack: bool, constructor: bool
) -> Change:
    """The finding for an overload whose every call the new one still takes."""
    was, now = old.text(display), new.text(display)
    if old.result != new.result:
        change = finding(
            ChangeKind.FUNC_RETURN_CHANGED,
            display,
            f"Template function return type changed: {was} -> {now}",
            was,
            now,
        )
        return graded(change, now=False)
    if _only_gains_defaults(old, new):
        return finding(
            ChangeKind.PARAM_DEFAULT_VALUE_ADDED,
            display,
            f"Parameter default added: template function {now}",
            was,
            now,
        )
    change = finding(
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        display,
        f"Template function signature changed: {was} -> {now}",
        was,
        now,
    )
    if pack or constructor:
        # Whatever took the function's address needs the old type. A pack still
        # gives it, and a constructor has no address ([class.ctor]).
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        rule = "parameter_pack" if pack else "constructor"
        change.modulation_rule = f"header_only_function_params_changed.{rule}"
        change.modulation_reason = (
            "Every use of the old declaration is still accepted. The new one also "
            "takes longer calls: a caller that tests whether one compiles, or that "
            "adds overloads of its own, can see a difference."
        )
    return change


def _lost(
    display: str,
    lost: list[Signature],
    gained: list[Signature],
    unmatched: bool,
) -> Change:
    was = "; ".join(s.text(display) for s in lost)
    if not gained:
        return finding(
            ChangeKind.INLINE_FUNCTION_REMOVED,
            display,
            f"Template function {was} was removed",
            was,
            None,
        )
    now = "; ".join(s.text(display) for s in gained)
    if {s[1:] for s in lost} <= {n[1:] for n in gained}:
        # Every call still matches; only what it returns differs.
        change = finding(
            ChangeKind.FUNC_RETURN_CHANGED,
            display,
            f"Template function return type changed: {was} -> {now}",
            was,
            now,
        )
        if not unmatched:
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "func_return_changed.template_pattern"
            change.modulation_reason = (
                "The template itself has no library export; an exported "
                "instantiation is compared by its own symbol."
            )
        return change
    return finding(
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        display,
        f"Template function signature changed: {was} -> {now}",
        was,
        now,
    )


_Replaced = list[tuple[Signature, Signature, bool]]


def _paired(
    name: str,
    old_set: list[Signature],
    new_set: list[Signature],
    context: OverloadContext,
    aliases_read: bool = False,
) -> tuple[list[Signature], _Replaced]:
    """The old overloads no new one provably stands in for, and
    ``(old, new, by a pack)`` of each other one that changed."""
    constructor = name.endswith(CONSTRUCTOR)
    gained = [n for n in new_set if n not in old_set]
    lost: list[Signature] = []
    replaced: _Replaced = []
    for old in old_set:
        if old in new_set:
            continue
        # An overload that was already there took no part in the change, but
        # the calls of a removed one can still go to it.
        for new in (*gained, *(n for n in new_set if n in old_set)):
            pack = _pack_takes_every_use(name, old, new, context)
            if pack or (
                _takes_every_call(old, new, aliases_read)
                and not (constructor and _takes_copies(old, new))
                and not _joins_shorter_calls(
                    old,
                    new,
                    chain(
                        (o for o in old_set if o is not old), context.plain_overloads()
                    ),
                )
            ):
                replaced.append((old, new, pack))
                break
        else:
            lost.append(old)
    return lost, replaced


def _read_through(
    old_set: list[Signature], new_set: list[Signature], context: OverloadContext
) -> tuple[list[Signature], list[Signature]]:
    """Both sets with their aliases read through."""
    old_read, new_read = context.read
    return list(map(old_read, old_set)), list(map(new_read, new_set))


def template_function_changes(
    name: str,
    before: str,
    after: str | None,
    context: OverloadContext,
) -> Iterator[Change]:
    """The findings for the overload set *name*."""
    old_set, new_set = _signatures(before), _signatures(after)
    owner, _, leaf = name.rpartition("::")
    constructor = leaf == CONSTRUCTOR
    display = f"{owner}::{owner.rpartition('::')[2]}" if constructor else name
    lost, replaced = _paired(name, old_set, new_set, context)
    if lost and new_set:
        # A difference of spelling is none: compare what the aliases name.
        read = _read_through(old_set, new_set, context)
        still_lost, still_replaced = _paired(name, *read, context, aliases_read=True)
        if len(still_lost) < len(lost):
            (old_set, new_set), lost, replaced = read, still_lost, still_replaced
    gained = [n for n in new_set if n not in old_set]
    if lost:
        yield _lost(display, lost, gained, context.instance_unmatched())
        return
    for old, new, pack in replaced:
        yield _respelled(display, old, new, pack=pack, constructor=constructor)
    beside = [n for n in gained if all(n is not new for _, new, _ in replaced)]
    if beside:
        yield _added(display, old_set, beside, constructor)
