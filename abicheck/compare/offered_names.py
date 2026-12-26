# SPDX-License-Identifier: Apache-2.0
"""Whether a call through a kept name still finds what it found.

A moved class or overload set keeps every declaration it had and can still
refuse a client: a deleted overload takes the call, a using-declaration that
exposed a base member is gone, a member hides one of a base, or the class no
longer befriends the client's class. The source name tables of both sides say
so (``model/source_name_table``), each in the names of its own headers.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Protocol

from ..model import source_name_table as keys
from ..model.source_name_table import CONSTRUCTOR, Member

if TYPE_CHECKING:
    from .declared_scopes import ScopeLookup

__all__ = ["OfferedNames", "predefined_operator"]

#: Operators that work for a class which declares none, member form.
_PREDEFINED = {
    "operator new",
    "operator new[]",
    "operator delete",
    "operator delete[]",
    "operator,",
}


def predefined_operator(leaf: str, parameters: str) -> bool:
    """Whether the member *leaf* with these ``(...)`` *parameters* replaces an
    operation that every class has without a declaration."""
    # ``s & t`` is no such operation; ``&s`` is.
    return leaf in _PREDEFINED or (leaf == "operator&" and parameters.startswith("()"))


class _Types(Protocol):
    old: ScopeLookup
    new: ScopeLookup

    def same_spelling(
        self, before: str, after: str, old_in: str, new_in: str
    ) -> bool: ...


class OfferedNames:
    def __init__(self, sides: _Types) -> None:
        self.sides = sides

    def _rows(self, side: int, family: str, name: str) -> Iterator[tuple[str, str]]:
        """The rows of *family* about the members of *name*, by member."""
        lookup = (self.sides.old, self.sides.new)[side]
        for key, value in keys.family_rows(lookup.table, family).items():
            owner, _, leaf = key.rpartition("::")
            if lookup.transparent(owner) == name:
                yield leaf, value

    def _row(self, side: int, family: str, name: str) -> str | None:
        lookup = (self.sides.old, self.sides.new)[side]
        for key, value in keys.family_rows(lookup.table, family).items():
            if lookup.transparent(key) == name:
                return value
        return None

    # -- deleted overloads

    def _deleted(self, side: int) -> Iterator[tuple[str, str]]:
        """Each deleted function's name and its ``(...)`` parameters."""
        lookup = (self.sides.old, self.sides.new)[side]
        for key, value in keys.family_rows(lookup.table, keys.DELETED).items():
            name = value.partition("\n")[0]
            yield lookup.transparent(name), key.removeprefix(name)

    def gained_deleted(self, name: str, target: str) -> bool:
        """Whether *target* has a deleted overload that *name* had not, so a
        call that converted its arguments to another one is refused."""
        scopes = name.rpartition("::")[0], target.rpartition("::")[0]
        return any(
            declared == target
            and not any(
                known == name and self.sides.same_spelling(was, now, *scopes)
                for known, was in self._deleted(0)
            )
            for declared, now in self._deleted(1)
        )

    def _members_deleted(self, name: str, target: str) -> bool:
        old = self.sides.old
        for declared, parameters in self._deleted(1):
            owner, _, leaf = declared.rpartition("::")
            member = f"{name}::{leaf}"
            if owner != target or not self.gained_deleted(member, declared):
                continue
            if (
                predefined_operator(leaf, parameters)
                or member in old.template_functions
                or any(not f.is_deleted for f in old.functions.get(member, ()))
            ):
                return True
        return False

    # -- members of the bases

    def _same_member(self, before: Member, after: Member) -> bool:
        return (
            before[0] == after[0]
            and before[2] == after[2]
            and self.sides.same_spelling(before[1], after[1], "", "")
            and self.sides.same_spelling(before[3], after[3], before[1], after[1])
        )

    def _loses_base_member(self, name: str, target: str) -> bool:
        """Whether a using-declaration that offered a base member is gone and
        plain lookup through the class does not find it."""
        using = {
            k: keys.decode_members(v) for k, v in self._rows(1, keys.USING, target)
        }
        own = {k: keys.decode_strings(v) for k, v in self._rows(1, keys.OWN, target)}
        hidden = {
            k: keys.decode_members(v) for k, v in self._rows(1, keys.HIDDEN, target)
        }
        nonpublic = self._row(1, keys.NONPUBLIC_BASES, target) is not None
        for leaf, value in self._rows(0, keys.USING, name):
            for member in keys.decode_members(value):
                if any(self._same_member(member, m) for m in using.get(leaf, ())) or (
                    member[0] == "function"
                    and any(
                        self.sides.same_spelling(member[3], params, member[1], target)
                        for params in own.get(leaf, ())
                    )
                ):
                    continue
                if (
                    leaf == CONSTRUCTOR
                    or nonpublic
                    or member[5] != "public"
                    or any(self._same_member(member, m) for m in hidden.get(leaf, ()))
                ):
                    return True
        return False

    def _hides_base_member(self, name: str, target: str) -> bool:
        """Whether the class now hides a base member a caller found in it."""
        before = {
            k: keys.decode_members(v) for k, v in self._rows(0, keys.HIDDEN, name)
        }
        own = {k: keys.decode_strings(v) for k, v in self._rows(0, keys.OWN, name)}
        now = {k: keys.decode_strings(v) for k, v in self._rows(1, keys.OWN, target)}
        old = self.sides.old
        for leaf, value in self._rows(1, keys.HIDDEN, target):
            for member in keys.decode_members(value):
                if (
                    member[0] == "function"
                    # The class answers the same call with its own function.
                    and member[3] not in now.get(leaf, ())
                    and not any(
                        self._same_member(m, member) for m in before.get(leaf, ())
                    )
                    and not any(
                        self.sides.same_spelling(params, member[3], name, member[1])
                        for params in own.get(leaf, ())
                    )
                    and any(
                        found.rpartition("::")[2] == leaf
                        and self.sides.same_spelling(
                            found.rpartition("::")[0], member[1], "", ""
                        )
                        for found in (*old.functions, *old.template_functions)
                        if "::" in found
                    )
                ):
                    return True
        return False

    def _loses_friend(self, name: str, target: str) -> bool:
        """Whether a class that a client may define lost its access.

        One that the old headers define is the library's own."""
        old = self.sides.old
        kept = keys.decode_strings(self._row(1, keys.FRIEND, target))
        return any(
            not any(self.sides.same_spelling(friend, now, "", "") for now in kept)
            and all(record.is_opaque for record in old.types.get(friend, ()))
            for friend in keys.decode_strings(self._row(0, keys.FRIEND, name))
        )

    def same_offers(self, name: str, target: str) -> bool:
        """Whether every member call and access of the class still works."""
        return not (
            self._members_deleted(name, target)
            or self._loses_base_member(name, target)
            or self._hides_base_member(name, target)
            or self._loses_friend(name, target)
        )
