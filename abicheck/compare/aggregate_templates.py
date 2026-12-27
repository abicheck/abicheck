# SPDX-License-Identifier: Apache-2.0
"""Report a class template whose instances a client no longer initializes
member by member, or without values.

``Pair<int> p = {1, 2};`` obeys the rules of ``aggregate_initialization``, but a
pattern has no record: its members, bases and constructors are rows of
``model/source_name_table``. The rows say that a parameter has a default
argument and not which, and they do not name the parameters, so a constructor
that takes the types of the members in order is taken to set them in order.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability

if TYPE_CHECKING:
    from ..model.change import Change

__all__ = ["lost_template_aggregates", "takes_no_values"]

#: The name and the type of a member.
_Field = tuple[str, str]


def _pattern(table: Mapping[str, str], owner: str) -> tuple[list[str], list[_Field]]:
    """The bases and the members of the class template *owner*."""
    bases, fields = json.loads(table[keys.TEMPLATE_CLASS + owner])
    return list(map(str, bases)), [(str(name), str(type_)) for name, type_ in fields]


def _constructors(table: Mapping[str, str], owner: str) -> list[list[str]]:
    """The parameter lists of the public constructors of *owner*."""
    row = table.get(f"{keys.TEMPLATE_FUNCTION}{owner}::{keys.CONSTRUCTOR}")
    return [
        [str(p) for p in parameters] for _, parameters, _ in json.loads(row or "[]")
    ]


def _elements(table: Mapping[str, str], owner: str, *, cxx17: bool) -> list[str]:
    """The types ``= {...}`` gives the pattern *owner*, bases first; none when
    anything but its constructors keeps it from being an aggregate."""
    bases, fields = _pattern(table, owner)
    names = keys.decode_member_names(table.get(keys.TEMPLATE_MEMBERS + owner))
    if (
        (bases and not cxx17)
        or keys.NONPUBLIC_BASES + owner in table
        or keys.TEMPLATE_VIRTUAL + owner in table
        or any(name and name not in names.get("", ()) for name, _ in fields)
    ):
        return []
    return [*bases, *(spelled for _, spelled in fields)]


def _takes(parameters: list[str], values: list[str]) -> bool:
    """Whether a constructor with *parameters* takes *values* and no more."""
    marks = [keys.parameter_marks(p) for p in parameters]
    if any(pack for _, pack, _ in marks):  # it takes whatever its types deduce
        marks = [mark for mark in marks if not mark[1]]
    elif len(values) > len(marks):
        return False
    if not all(defaulted for _, _, defaulted in marks[len(values) :]):
        return False

    def bare(spelled: str) -> str:
        return spelled.replace("&", " ").replace("const ", " ").strip()

    return all(
        bare(spelled) == bare(value)
        for (spelled, _, _), value in zip(marks, values, strict=False)
    )


def takes_no_values(table: Mapping[str, str], owner: str) -> bool:
    """Whether a constructor template or a constructor of a class template, as
    *table* records them, serves ``owner x;``."""
    return any(_takes(c, []) for c in _constructors(table, owner))


def _lost_default(
    old: Mapping[str, str], owner: str, constructors: list[list[str]]
) -> bool:
    """Whether ``T<int> t;`` compiled through the implicit default constructor
    of *owner*, and *constructors* ends that."""
    _, fields = _pattern(old, owner)
    constructor = f"{owner}::{keys.CONSTRUCTOR}"
    deleted = {name.partition("(")[0] for name in keys.family_rows(old, keys.DELETED)}
    return (
        not any(_takes(c, []) for c in constructors)
        and not _constructors(old, owner)
        and constructor not in deleted
        and not any(
            spelled[-1:] == "&" or "const" in spelled.partition("*")[0].split()
            for _, spelled in fields
        )
    )


def _loss(owner: str, what: str, description: str) -> Change:
    return make_change(
        ChangeKind.INLINE_FUNCTION_REMOVED,
        symbol=f"{owner}::{what}",
        name=f"{owner}::{what}",
        description=description,
        old_value=what,
        new_value=None,
        **public_reachability(True),
    )


def lost_template_aggregates(
    old: Mapping[str, str],
    new: Mapping[str, str],
    reported: Collection[str],
    *,
    cxx17: bool,
    cxx20: bool,
) -> Iterator[Change]:
    """*reported* holds the templates one of whose instances was reported."""
    after = keys.family_rows(new, keys.OWN_CONSTRUCTORS)
    for owner, row in sorted(keys.family_rows(old, keys.OWN_CONSTRUCTORS).items()):
        if (
            owner in reported
            or owner not in after
            or keys.TEMPLATE_CLASS + owner not in old
            or keys.TEMPLATE_CLASS + owner not in new
        ):
            continue
        constructors = _constructors(new, owner)
        ended = {"provided": True, "inherited": cxx17}.get(after[owner], False)
        if (
            row
            or not (ended or (cxx20 and constructors))
            or (cxx20 and _constructors(old, owner))
        ):
            continue
        elements = _elements(old, owner, cxx17=cxx17)
        if elements and not all(
            any(_takes(c, elements[:n]) for c in constructors)
            for n in range(len(elements) + 1)
        ):
            _, fields = _pattern(old, owner)
            members = f"{{{', '.join(name for name, _ in fields)}}}"
            yield _loss(
                owner,
                members,
                f"The class template {owner} has a constructor now, and its "
                f"instances no longer offer aggregate initialization from {members}",
            )
        elif after[owner] == "provided" and _lost_default(old, owner, constructors):
            leaf = owner.rpartition("::")[2]
            yield _loss(
                owner,
                f"{leaf}()",
                f"The class template {owner} has a constructor now, and its "
                f"instances no longer offer the implicit {leaf}()",
            )
