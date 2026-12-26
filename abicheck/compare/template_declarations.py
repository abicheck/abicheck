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

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.export_entity_name import entity_name_components
from ..model.identity import scope_names
from ..model.type_contract_spelling import without_qualifiers
from ..model.type_identifiers import type_identifiers
from .scope_names import finding
from .template_parameters import parameter_list_change

if TYPE_CHECKING:
    from ..model import Function
    from ..model.change import Change

__all__ = [
    "TemplateSide",
    "body_changes",
    "incomparable_classes",
    "parameter_changes",
    "record_name",
    "specialization_changes",
    "template_additions",
]

#: Members of a specialization no record comparison reads.
_VALUES = frozenset(
    {"body"}
    | {p + k for p in ("", keys.HIDDEN_MEMBER) for k in ("constant", "enumerator")}
)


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


def _bare(name: str) -> str:
    """*name* without template arguments: ``P<int>::get`` -> ``P::get``."""
    out, depth = [], 0
    for char in name:
        depth += (char == "<") - (char == ">")
        if depth == 0 and char != ">":
            out.append(char)
    return "".join(out)


# -- parameter lists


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
        mandatory = keys.mandatory_parameters(now[len(before) :])
        if mandatory or parameter_list_change(before, now).rejects:
            out.add(name)
    return frozenset(out)


def parameter_changes(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Class and alias templates that take other arguments than before."""
    after = new.rows(keys.TEMPLATE_PARAMETERS)
    for name, value in sorted(old.rows(keys.TEMPLATE_PARAMETERS).items()):
        if name not in after or after[name] == value:
            continue
        before, now = map(keys.decode_parameters, (value, after[name]))
        difference = parameter_list_change(before, now)
        if not any(difference):
            continue
        spelled = [f"{name}<{', '.join(p)}>" for p in (before, now)]
        change = finding(
            ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED,
            name,
            f"Template parameters of {name} changed: {spelled[0]} -> {spelled[1]}",
            *spelled,
        )
        if not difference.breaks:
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = "template_parameter_list_changed.constant_type"
            change.modulation_reason = (
                "Only the type of a constant parameter changed, and the new one "
                "holds every value of the old."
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


_FIELDS = frozenset({"field", keys.HIDDEN_MEMBER + "field"})
_BASES = frozenset({"base", keys.HIDDEN_MEMBER + "base"})


def _stored(body: str) -> list[tuple[str, str]]:
    """``(name, type)`` of what an object of a definition holds, in order."""
    out = []
    for kind, name, spelling in json.loads(body):
        if kind in _FIELDS:
            out.append((name, without_qualifiers(spelling)))
        elif kind in _BASES:
            out.append(("", name))
    return out


def _moves_storage(old: str, new: str) -> bool:
    """Whether an object of the definition *new* holds other members than one
    of *old*, or holds them in another place. A renamed member moves nothing."""
    was, now = _stored(old), _stored(new)
    if [spelling for _, spelling in was] != [spelling for _, spelling in now]:
        return True
    places = {name: at for at, (name, _) in enumerate(now) if name}
    return any(places.get(name, at) != at for at, (name, _) in enumerate(was))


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
                and not keys.is_partial(arguments)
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
            if old_body is not None and new_body and _moves_storage(old_body, new_body):
                change.effective_verdict = Verdict.BREAKING
                change.modulation_rule = (
                    "class_template_specialization_changed.layout_changed"
                )
                change.modulation_reason = (
                    "The same specialization lays its objects out differently, so "
                    "code compiled against either header disagrees about them."
                )
            elif lost:
                change.effective_verdict = Verdict.API_BREAK
                change.modulation_rule = (
                    "class_template_specialization_changed.member_lost"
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


def record_name(function: Function) -> str:
    """The qualified name a function's record states, also for a pattern, which
    has no mangled name."""
    entity = function.entity_id
    if entity is None or not entity.leaf_name:
        return ""
    return "::".join((*scope_names(entity.scope), entity.leaf_name))


def pattern_friends(value: str) -> list[str]:
    """The friend signatures in one row of class template facts."""
    friends: list[str] = json.loads(value).get("friends", [])
    return friends


def template_additions(old: TemplateSide, new: TemplateSide) -> Iterator[Change]:
    """Function and alias templates a backend holds no record of."""
    new_classes = set(new.types) - set(old.types) | (
        new.rows(keys.TEMPLATE_CLASS).keys() - old.rows(keys.TEMPLATE_CLASS).keys()
    )
    recorded = {_bare(name) for name in new.callables} | {
        _bare(name) for f in new.functions.values() if (name := record_name(f))
    }
    # The clang backend records the pattern of a function template, too.
    patterns = {
        record_name(f)
        for symbol, f in new.functions.items()
        if entity_name_components(symbol) is None and not f.is_extern_c
    }
    # A friend that is a namespace member now could be called before.
    befriended = {
        "::".join((*name.split("::")[:-1], friend.partition("(")[0]))
        for name, value in old.rows(keys.PATTERN_FACTS).items()
        for friend in pattern_friends(value)
    }
    for family, kind, what in (
        (keys.TEMPLATE_FUNCTION, ChangeKind.FUNC_ADDED, "Template function"),
        (keys.TEMPLATE_ALIAS, ChangeKind.TYPEDEF_ADDED, "Alias"),
    ):
        added = new.rows(family).keys() - old.rows(family).keys()
        for name in sorted(added):
            owner, _, leaf = name.rpartition("::")
            if owner in new_classes or leaf == keys.CONSTRUCTOR or name in patterns:
                continue
            if family == keys.TEMPLATE_FUNCTION and name in old.callables:
                yield finding(
                    ChangeKind.OVERLOAD_ADDED,
                    name,
                    f"Template overload added to {name}: it can take over a call "
                    "that converted its arguments",
                    None,
                    name,
                )
                continue
            if family == keys.TEMPLATE_FUNCTION and name in befriended:
                continue
            if name in recorded or any(side.declares(name) for side in (old, new)):
                continue
            yield finding(kind, name, f"{what} added: {name}", None, name)
