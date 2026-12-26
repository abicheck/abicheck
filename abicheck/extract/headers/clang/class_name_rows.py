# SPDX-License-Identifier: Apache-2.0
"""What a derived class hides, re-exports and inherits non-publicly.

These rows of ``model/source_name_table``, and those of the classes a class
befriends, need every class of the translation unit, so ``source_names``
collects the classes first.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field

from ....model import source_name_table as keys
from ....model.source_name_table import CONSTRUCTOR, Member

__all__ = ["ClassNames", "class_name_rows", "friend_class_rows"]


@dataclass
class ClassNames:
    file: str
    parents: list[tuple[str, str]] = field(default_factory=list)
    #: name -> ``(kind, parameters, symbol, access)`` per declaration.
    members: dict[str, list[tuple[str, str, str, str]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    #: names a using-declaration brings in -> its public targets.
    using: dict[str, set[Member]] = field(default_factory=lambda: defaultdict(set))


Classes = Mapping[str, ClassNames]


def _reachable(
    classes: Classes, name: str, record: ClassNames, seen: frozenset[str] = frozenset()
) -> set[Member]:
    """The public base members lookup of *name* finds through public bases."""
    found: set[Member] = set()
    for base, access in record.parents:
        target = classes.get(base)
        if access != "public" or target is None or base in seen:
            continue
        own = target.members.get(name)
        if own or target.using.get(name):
            found |= {
                (kind, base, name, params, symbol, member_access)
                for kind, params, symbol, member_access in own or ()
                if member_access == "public"
            }
            found |= target.using.get(name, set())
        else:
            found |= _reachable(classes, name, target, seen | {base})
    return found


def _declared_in_a_base(
    classes: Classes, name: str, record: ClassNames, depth: int = 0
) -> bool:
    return depth < 32 and any(
        (base := classes.get(spelled)) is not None
        and (
            name in base.members or _declared_in_a_base(classes, name, base, depth + 1)
        )
        for spelled, _ in record.parents
    )


def _link_bases(classes: Classes) -> None:
    """Replace each base spelling with the class it names from its scope."""
    for owner, record in classes.items():
        scopes = owner.split("::")[:-1]
        linked = []
        for spelled, access in record.parents:
            candidates = [
                "::".join((*scopes[:end], spelled))
                for end in range(len(scopes), -1, -1)
            ]
            name = next((c for c in candidates if c in classes), spelled)
            linked.append((name, access))
        record.parents = linked


def class_name_rows(classes: Classes) -> Iterator[tuple[str, str, str]]:
    """``(key, value, file)`` of each row, once every class is known."""
    _link_bases(classes)
    for owner, record in classes.items():
        for name, targets in record.using.items():
            yield (
                f"{keys.USING}{owner}::{name}",
                keys.encode_members(targets),
                record.file,
            )
        if not record.parents:
            continue
        nonpublic = sorted(b for b, access in record.parents if access != "public")
        if nonpublic:
            yield (keys.NONPUBLIC_BASES + owner, json.dumps(nonpublic), record.file)
        for name, own in record.members.items():
            if name != CONSTRUCTOR and not _declared_in_a_base(classes, name, record):
                continue
            lists = {params for _, params, _, access in own if access == "public"}
            key = f"{owner}::{name}"
            yield (keys.OWN + key, json.dumps(sorted(lists)), record.file)
            if name == CONSTRUCTOR:
                continue
            exposed = {
                (m[0], m[1], m[2], m[3], m[4]) for m in record.using.get(name, ())
            }
            hidden = {
                member
                for member in _reachable(classes, name, record)
                if member[:5] not in exposed
            }
            if hidden:
                yield (keys.HIDDEN + key, keys.encode_members(hidden), record.file)


def friend_class_rows(
    friends: Iterable[tuple[str, str, str]],
    declarations: Iterable[Member],
    classes: Classes,
) -> Iterator[tuple[str, str, str]]:
    """The row of each ``(class, befriended class, file)`` in *friends*."""
    declared = {
        f"{owner}::{name}" if owner else name
        for kind, owner, name, *_ in declarations
        if kind == "type"
    }
    for owner, spelled, file in friends:
        name = spelled.split(" ", 1)[-1].lstrip(":")
        if not all(map(str.isidentifier, name.split("::"))):
            continue  # a specialization, or a parameter of the template
        # A member class has its owner's access already.
        if not name.startswith(f"{owner}::"):
            state = (
                "defined"
                if name in classes
                else ""
                if name in declared
                else keys.FRIEND_ONLY
            )
            yield f"{keys.FRIEND_CLASS}{owner} {name}", state, file
