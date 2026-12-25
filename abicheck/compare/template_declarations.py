# SPDX-License-Identifier: Apache-2.0
"""Compare what the headers declare about their templates besides signatures.

Reads the parameter lists, written specializations and names of
``model/source_name_table``. A template has no symbol of its own: a client
instantiates it, so these edits meet a client when it compiles, and an exported
instantiation is compared by its own symbol.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping
from typing import TYPE_CHECKING, Protocol

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fundamental_type import holds_every_value
from ..model.identity import Namespace, Record
from ..model.source_contract_evidence import public_reachability
from ..model.type_identifiers import type_identifiers

if TYPE_CHECKING:
    from ..model import Function
    from ..model.change import Change

__all__ = [
    "TemplateSide",
    "body_changes",
    "finding",
    "incomparable_classes",
    "parameter_changes",
    "specialization_changes",
    "template_additions",
]

#: Members of a specialization no record comparison reads.
_VALUES = frozenset({"constant", "enumerator", "body"})


class TemplateSide(Protocol):
    """One snapshot's rows and declared names."""

    @property
    def table(self) -> Mapping[str, str]: ...

    @property
    def types(self) -> Collection[str]: ...

    @property
    def enums(self) -> Collection[str]: ...

    @property
    def functions(self) -> Mapping[str, Function]: ...

    @property
    def callables(self) -> Collection[str]: ...

    def rows(self, family: str) -> dict[str, str]: ...

    def declares(self, name: str) -> bool: ...


def finding(
    kind: ChangeKind, symbol: str, description: str, old: str | None, new: str | None
) -> Change:
    """A finding about a name only the headers state."""
    return make_change(
        kind,
        symbol=symbol,
        name=symbol,
        description=description,
        old_value=old,
        new_value=new,
        **public_reachability(True),
    )


def _bare(name: str) -> str:
    """*name* without template arguments: ``P<int>::get`` -> ``P::get``."""
    out, depth = [], 0
    for char in name:
        depth += (char == "<") - (char == ">")
        if depth == 0 and char != ">":
            out.append(char)
    return "".join(out)


# -- parameter lists


def _kind(parameters: list[keys.Parameter], index: int) -> str | None:
    """What the argument at *index* has to be; a pack takes the rest."""
    if index < len(parameters):
        return parameters[index].form
    if parameters and parameters[-1].pack:
        return parameters[-1].form
    return None


def _lost_parameter(
    old: list[keys.Parameter], new: list[keys.Parameter]
) -> tuple[bool, bool, bool]:
    """``(unfit, narrowed, retyped)``: whether no argument list *old* accepted
    fits *new*, whether a constant argument gets a type that excludes some of
    its values, and whether it only gets another type.

    A list that is only too short is ``mandatory_template_param_added``'s.
    """
    unbounded = bool(old) and old[-1].pack
    unfit = narrowed = retyped = False
    for index in range(max(len(old), len(new) + 1) if unbounded else len(old)):
        was, now = _kind(old, index), _kind(new, index)
        if was == now:
            continue
        if was is None or now is None or {was, now} & {"type", "template"}:
            unfit = True
        elif holds_every_value(now, was) is False:
            narrowed = True
        else:
            retyped = True
    return unfit, narrowed, retyped


def incomparable_classes(
    old: Mapping[str, str], new: Mapping[str, str]
) -> frozenset[str]:
    """Class templates that lost a parameter, gained a mandatory one or changed
    one's kind.

    No specialization has the same full argument list on both sides, so a
    member of one definition is not a changed member of the other: the
    parameter finding is the change. Empty when a side did not collect the lists.
    """
    if any(keys.SPECIALIZATIONS_MODELLED not in table for table in (old, new)):
        return frozenset()
    after = keys.family_rows(new, keys.TEMPLATE_PARAMETERS)
    out = set()
    for name, value in keys.family_rows(old, keys.TEMPLATE_PARAMETERS).items():
        if name not in after or after[name] == value:
            continue
        before, now = map(keys.decode_parameters, (value, after[name]))
        mandatory = any(not p.optional for p in now[len(before) :])
        if mandatory or _lost_parameter(before, now)[0]:
            out.add(name)
    return frozenset(out)


def parameter_changes(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Class and alias templates that take other arguments than before."""
    after = new.rows(keys.TEMPLATE_PARAMETERS)
    for name, value in sorted(old.rows(keys.TEMPLATE_PARAMETERS).items()):
        if name not in after or after[name] == value:
            continue
        before, now = map(keys.decode_parameters, (value, after[name]))
        unfit, narrowed, retyped = _lost_parameter(before, now)
        if not (unfit or narrowed or retyped):
            continue
        spelled = [
            f"{name}<{', '.join(json.loads(row))}>" for row in (value, after[name])
        ]
        change = finding(
            ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED,
            name,
            f"Template parameters of {name} changed: {spelled[0]} -> {spelled[1]}",
            *spelled,
        )
        if not (unfit or narrowed):
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = "template_parameter_list_changed.constant_type"
            change.modulation_reason = (
                "Only the type of a constant parameter changed, and the new type "
                "is not known to exclude a value of the old one."
            )
        yield change


# -- specializations


def _differs_only_in_values(old: str, new: str) -> bool:
    return [m for m in json.loads(old) if m[0] not in _VALUES] == [
        m for m in json.loads(new) if m[0] not in _VALUES
    ]


def _members(value: str | None) -> str | None:
    if value is None:
        return None
    return "; ".join(
        " ".join(filter(None, member))
        for member in json.loads(value)
        if member[0] != "body"
    )


def _definitions(
    names: Mapping[str, frozenset[str]], written: Mapping[str, str], arguments: str
) -> list[frozenset[str]]:
    """Member names of each definition *arguments* may select: the one written
    for them, else the template's own and every partial one."""
    if arguments in written:
        return [names.get(arguments, frozenset())]
    return [
        members for form, members in names.items() if not form or "type-param-" in form
    ]


def _lost_names(old: list[frozenset[str]], new: list[frozenset[str]]) -> frozenset[str]:
    """What every old definition had and no new one has, bases included."""
    if not old or not new or any("" in names for names in new):
        return frozenset()
    return frozenset.intersection(*old) - frozenset().union(*new)


def _leaves(side: TemplateSide) -> frozenset[str]:
    return frozenset(n.rpartition("::")[2] for n in (*side.types, *side.enums))


def specialization_changes(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Written specializations of a class template both sides declare."""
    before, after = (side.rows(keys.TEMPLATE_SPECIALIZATIONS) for side in (old, new))
    kept = (
        old.rows(keys.TEMPLATE_PARAMETERS).keys()
        & new.rows(keys.TEMPLATE_PARAMETERS).keys()
    )
    defined = new.rows(keys.TEMPLATE_CLASS)
    instantiated = {_bare(t) for side in (old, new) for t in side.types if "<" in t}
    members = [side.rows(keys.TEMPLATE_MEMBERS) for side in (old, new)]
    fresh, stale = _leaves(new) - _leaves(old), _leaves(old) - _leaves(new)
    for name in sorted((before.keys() | after.keys()) & kept):
        was, now = (keys.decode_mapping(rows.get(name)) for rows in (before, after))
        names = [keys.decode_member_names(rows.get(name)) for rows in members]
        for arguments in sorted(was.keys() | now.keys()):
            old_body, new_body = was.get(arguments), now.get(arguments)
            if old_body == new_body:
                continue
            unshared = fresh if old_body is None else stale if new_body is None else ()
            if type_identifiers(arguments).intersection(unshared):
                continue  # one side cannot name these arguments
            symbol = f"{name}<{arguments}>"
            if new_body is None and name not in defined:
                if name in instantiated:
                    continue  # the specialization's record reports its removal
                yield finding(
                    ChangeKind.TYPE_REMOVED,
                    symbol,
                    f"Specialization {symbol} was removed and {name} has no "
                    "definition of its own",
                    symbol,
                    None,
                )
                continue
            if (
                old_body is not None
                and new_body is not None
                and name in instantiated
                and "type-param-" not in arguments
                and not _differs_only_in_values(old_body, new_body)
            ):
                continue  # its record's fields, bases and members are compared
            verb = (
                "was added"
                if old_body is None
                else "was removed"
                if new_body is None
                else "changed"
            )
            lost = _lost_names(
                _definitions(names[0], was, arguments),
                _definitions(names[1], now, arguments),
            )
            without = f" without {', '.join(sorted(lost))}" if lost else ""
            change = finding(
                ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED,
                symbol,
                f"Specialization {symbol} {verb}: those arguments now select "
                f"another definition{without}",
                _members(old_body),
                _members(new_body),
            )
            if lost:
                change.effective_verdict = Verdict.API_BREAK
                change.modulation_rule = (
                    "class_template_specialization_changed.lost_member"
                )
                change.modulation_reason = (
                    "A use of a member the selected definition lacks no longer "
                    "compiles."
                )
            yield change


# -- bodies


def body_changes(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Functions of a template whose definition changed under one signature."""
    after = new.rows(keys.TEMPLATE_BODIES)
    for name, value in sorted(old.rows(keys.TEMPLATE_BODIES).items()):
        was, now = keys.decode_mapping(value), keys.decode_mapping(after.get(name))
        for parameters in sorted(was.keys() & now.keys()):
            if was[parameters] == now[parameters]:
                continue
            owner, _, leaf = name.rpartition("::")
            shown = owner.rpartition("::")[2] if leaf == keys.CONSTRUCTOR else leaf
            symbol = f"{owner}::{shown}" if owner else shown
            yield finding(
                ChangeKind.TEMPLATE_BODY_CHANGED,
                symbol,
                f"The body of template function {symbol}{parameters} changed: a "
                "client compiles the new one when it is rebuilt",
                was[parameters],
                now[parameters],
            )


# -- additions


def _record_name(function: Function) -> str:
    """The qualified name of a pattern's record, which has no mangled name."""
    entity = function.entity_id
    if entity is None or not entity.leaf_name:
        return ""
    scope = [
        part.name
        for part in entity.scope
        if isinstance(part, (Namespace, Record)) and part.name
    ]
    return "::".join((*scope, entity.leaf_name))


def template_additions(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Function and alias templates a backend holds no record of."""
    new_classes = set(new.types) - set(old.types) | (
        new.rows(keys.TEMPLATE_CLASS).keys() - old.rows(keys.TEMPLATE_CLASS).keys()
    )
    recorded = {_bare(name) for name in new.callables} | {
        _bare(name) for f in new.functions.values() if (name := _record_name(f))
    }
    for family, kind, what in (
        (keys.TEMPLATE_FUNCTION, ChangeKind.FUNC_ADDED, "Template function"),
        (keys.TEMPLATE_ALIAS, ChangeKind.TYPEDEF_ADDED, "Alias"),
    ):
        added = new.rows(family).keys() - old.rows(family).keys()
        for name in sorted(added):
            owner, _, leaf = name.rpartition("::")
            if (
                owner in new_classes
                or name in recorded
                or leaf == keys.CONSTRUCTOR
                or any(side.declares(name) for side in (old, new))
            ):
                continue
            yield finding(kind, name, f"{what} added: {name}", None, name)
