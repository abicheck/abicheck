# SPDX-License-Identifier: Apache-2.0
"""Compare class templates by their written pattern.

CastXML writes no record for a template nothing instantiates, and the clang
backend's pattern record has no offsets, nested classes or alignment. The rows
``TEMPLATE_CLASS`` and ``PATTERN_FACTS`` carry the pattern for both, with
the template's parameters spelled by position, so they decide what changed in a
pattern; ``compare/template_pattern_rows`` drops what a record comparison said
about it. The layout of a template both sides instantiate with the same
arguments is left to those instances.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.export_entity_name import entity_name_components
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import family_rows
from .pattern_types import PatternTypes
from .template_layouts import template_pattern
from .template_surface import strip_template_args

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.entities import RecordType

__all__ = ["PatternSide", "class_pattern_changes"]

SameType = Callable[[str, str], bool]


def _compact(name: str) -> str:
    return "".join(name.split())


@dataclass(frozen=True)
class PatternSide:
    """One snapshot's template rows and the records it holds."""

    table: Mapping[str, str]
    types: Mapping[str, RecordType]
    #: Whether a name is still declared in another form (an alias, a type).
    declares: Callable[[str], bool]
    aliases: PatternTypes = PatternTypes({}, frozenset(), {})
    exports: frozenset[str] = frozenset()

    def rows(self, family: str) -> dict[str, str]:
        return family_rows(self.table, family)

    def instances(self) -> set[str]:
        """The records laid out from a primary template: a written explicit
        specialization is a class of its own and says nothing about it, nor does
        a record that lists none of the members its template declares, as clang's
        of ``H<int>::R`` that the header names in a declaration only."""
        own = {_compact(name) for name in self.rows(keys.TEMPLATE_SPECIALIZATION)}
        return {
            name
            for name, record in self.types.items()
            if "<" in name
            and not record.is_template_pattern
            and not record.is_opaque
            and _compact(name) not in own
            and (
                record.fields
                or (record.bases_fact is not None and record.bases_fact.value)
                or not self._declares_members(name)
            )
        }

    def _declares_members(self, instance: str) -> bool:
        row = self.table.get(keys.TEMPLATE_CLASS + strip_template_args(instance))
        return row is not None and any(json.loads(row))

    def exports_member(self, member: str) -> bool:
        """Whether the library exports an instantiation of *member*."""
        path = tuple(member.split("::"))
        return any(
            path[-1] in symbol
            and (name := entity_name_components(symbol)) is not None
            and name.components == path
            and bool(name.template_positions)
            for symbol in self.exports
        )

    def pattern_record(self, name: str) -> RecordType | None:
        """*name*'s pattern record, unless it is nested in another pattern: no
        export reaches such a record, so scoping drops what is said about it."""
        owner = name.rpartition("::")[0]
        if owner and keys.TEMPLATE_CLASS + owner in self.table:
            return None
        record = self.types.get(name)
        return record if record is not None and record.is_template_pattern else None


def _finding(
    kind: ChangeKind,
    symbol: str,
    description: str,
    old: str | None,
    new: str | None,
) -> Change:
    return make_change(
        kind,
        symbol=symbol,
        name=symbol,
        description=description,
        old_value=old,
        new_value=new,
        **public_reachability(True),
    )


def _grade_member(change: Change, side: PatternSide) -> Change:
    """Grade a break of a pattern's member by who holds its definition.

    Every caller compiles its own instantiation, so an old program calls the
    copy it was built with, and only source that uses the member fails. An
    instantiation the library exports is called there."""
    if not side.exports_member(change.symbol.partition("(")[0]):
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = f"{change.kind.value}.template_pattern"
        change.modulation_reason = (
            "The library exports no instantiation of this class template's "
            "member; source that uses it no longer compiles."
        )
    return change


def _enclosing(name: str) -> list[str]:
    """Each class template a pattern's own finding would follow from."""
    owners = []
    if name.endswith(">"):
        name = strip_template_args(name)
        owners.append(name)
    while "::" in name:
        name = name.rpartition("::")[0]
        owners.append(name)
    return owners


_PARAMETER = re.compile(r"\btype-param-\d+(?:-\d+)?")


def _dependence_changed(before: str, after: str) -> bool:
    """Whether a base or member of both sides names other template parameters."""
    (old_bases, old_fields), (new_bases, new_fields) = (
        json.loads(before),
        json.loads(after),
    )
    now = dict(new_fields)
    pairs = [
        *zip(old_bases, new_bases, strict=False),
        *((kind, now[name]) for name, kind in old_fields if name in now),
    ]
    return any(
        set(_PARAMETER.findall(was)) != set(_PARAMETER.findall(new))
        for was, new in pairs
    )


def _all_same(old: list[str], new: list[str], same: SameType) -> bool:
    return len(old) == len(new) and all(map(same, old, new))


def _renamed(old: list[Any], new: list[Any], same: SameType) -> list[tuple[str, str]]:
    """``(old name, new name)`` when only members' names changed. A name that
    moved to another member is a new offset for it, not a rename."""
    before, after = {name for name, _ in old}, {name for name, _ in new}
    pairs = [(a, b) for (a, _), (b, _) in zip(old, new, strict=False) if a != b]
    if (
        not pairs
        or not _all_same([t for _, t in old], [t for _, t in new], same)
        or any(a in after or b in before or not a or not b for a, b in pairs)
    ):
        return []
    return pairs


def _layout(name: str, before: str, after: str, same: SameType) -> Iterator[Change]:
    (old_bases, old_fields), (new_bases, new_fields) = (
        json.loads(before),
        json.loads(after),
    )
    if not _all_same(old_bases, new_bases, same):
        yield _finding(
            ChangeKind.TYPE_BASE_CHANGED,
            name,
            f"Base classes of class template {name} changed",
            ", ".join(old_bases) or None,
            ", ".join(new_bases) or None,
        )
    if renamed := _renamed(old_fields, new_fields, same):
        for was, now in renamed:
            yield _finding(
                ChangeKind.FIELD_RENAMED,
                name,
                f"Data member of class template {name} was renamed: {was} -> {now}",
                was,
                now,
            )
        return
    before_types, after_types = dict(old_fields), dict(new_fields)
    retyped = any(
        not same(kind, after_types[field])
        for field, kind in before_types.items()
        if field in after_types
    )
    if not retyped and [field for field, _ in old_fields] == [
        field for field, _ in new_fields
    ]:
        return
    kind = (
        ChangeKind.TYPE_FIELD_REMOVED
        if before_types.keys() - after_types.keys()
        else ChangeKind.TYPE_FIELD_ADDED
        if after_types.keys() - before_types.keys()
        else ChangeKind.TYPE_FIELD_TYPE_CHANGED
        if retyped
        else ChangeKind.TYPE_FIELD_OFFSET_CHANGED
    )
    yield _finding(
        kind,
        name,
        f"Data members of class template {name} changed, so every "
        "specialization a caller instantiates has a new layout",
        "; ".join(f"{t} {f}" for f, t in old_fields),
        "; ".join(f"{t} {f}" for f, t in new_fields),
    )


def _virtual_functions(
    name: str, old: Mapping[str, Any], new: Mapping[str, Any], *, derived: bool
) -> Iterator[Change]:
    before, after = list(old.get("virtual", ())), list(new.get("virtual", ()))
    pure = [slot for slot in after if slot.endswith(" = 0") and slot not in before]
    # Which slot an override takes is its base's fact, so a class with bases is
    # compared only by the functions a derived class must newly implement.
    if before != after and (not derived or pure):
        yield _finding(
            ChangeKind.TYPE_VTABLE_CHANGED,
            name,
            f"Virtual functions of class template {name} changed, so every "
            "specialization a caller instantiates has a new vtable",
            "; ".join(before) or None,
            "; ".join(after) or None,
        )
    if new.get("abstract") and not old.get("abstract"):
        yield _finding(
            ChangeKind.TYPE_BECAME_ABSTRACT,
            name,
            f"Class template {name} became abstract",
            "concrete",
            "abstract",
        )


def _static_data(
    name: str,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    taken: set[str],
    same: SameType,
    side: PatternSide,
) -> Iterator[Change]:
    after = new.get("variables", {})
    for variable, (kind, value) in sorted(old.get("variables", {}).items()):
        member = f"{name}::{variable}"
        if variable not in after:
            if variable not in taken:
                change = _finding(
                    ChangeKind.VAR_REMOVED,
                    member,
                    f"Static data member {member} was removed",
                    kind,
                    None,
                )
                # Every caller's own instantiation defines it: nothing to link.
                change.effective_verdict = Verdict.API_BREAK
                change.modulation_rule = "var_removed.template_pattern"
                change.modulation_reason = (
                    "A member of an uninstantiated class template has no "
                    "library export; source that names it no longer compiles."
                )
                yield change
            continue
        new_kind, new_value = after[variable]
        if not same(kind, new_kind):
            yield _grade_member(
                _finding(
                    ChangeKind.VAR_TYPE_CHANGED,
                    member,
                    f"Static data member {member} changed type: {kind} -> {new_kind}",
                    kind,
                    new_kind,
                ),
                side,
            )
        elif value != new_value and value and new_value:
            yield _finding(
                ChangeKind.CONSTANT_CHANGED,
                member,
                f"Constant {member} changed value: {value} -> {new_value}",
                value,
                new_value,
            )


def _enumerators(
    name: str, old: Mapping[str, Any], new: Mapping[str, Any], taken: set[str]
) -> Iterator[Change]:
    after = new.get("enums", {})
    for enum, values in sorted(old.get("enums", {}).items()):
        if enum and enum not in after and enum in taken:
            continue
        now = after.get(enum, {})
        owner = f"{name}::{enum}" if enum else name
        for constant, value in sorted(values.items()):
            if constant not in now:
                if constant in taken:
                    continue
                yield _finding(
                    ChangeKind.ENUM_MEMBER_REMOVED,
                    f"{owner}::{constant}",
                    f"Enumerator {owner}::{constant} was removed",
                    value,
                    None,
                )
            elif now[constant] != value:
                yield _finding(
                    ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
                    f"{owner}::{constant}",
                    f"Enumerator {owner}::{constant} changed value: "
                    f"{value} -> {now[constant]}",
                    value,
                    now[constant],
                )


def _functions(
    name: str,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    old_side: PatternSide,
    side: PatternSide,
    same: SameType,
) -> Iterator[Change]:
    static, now = old.get("static", {}), new.get("static", {})
    for method in sorted(static.keys() & now.keys()):
        if static[method] != now[method]:
            yield _grade_member(
                _finding(
                    ChangeKind.FUNC_STATIC_CHANGED,
                    f"{name}::{method}",
                    f"{name}::{method} "
                    + ("became static" if now[method] else "is no longer static"),
                    "static" if static[method] else "non-static",
                    "static" if now[method] else "non-static",
                ),
                old_side,
            )
    explicit, now = old.get("explicit", {}), new.get("explicit", {})
    leaf = strip_template_args(name).rpartition("::")[2]
    for parameters in sorted(explicit.keys() & now.keys()):
        if now[parameters] and not explicit[parameters]:
            yield _finding(
                ChangeKind.CTOR_EXPLICIT_ADDED,
                f"{name}::{leaf}{parameters}",
                f"Constructor {name}::{leaf}{parameters} became explicit: "
                "copy-initialization from its argument no longer compiles",
                "implicit",
                "explicit",
            )
    scope = strip_template_args(name).rpartition("::")[0]
    kept = set(new.get("friends", ()))
    for friend in sorted(set(old.get("friends", ())) - kept):
        function = friend.partition("(")[0]
        free = f"{scope}::{function}" if scope else function
        if keys.TEMPLATE_FUNCTION + free in side.table or side.declares(free):
            continue  # a namespace-scope function took its place
        yield _finding(
            ChangeKind.HIDDEN_FRIEND_REMOVED,
            f"{name}::{function}",
            f"Friend {friend} of class template {name} was removed",
            friend,
            None,
        )
    returns, now = old.get("friend_returns", {}), new.get("friend_returns", {})
    for friend in sorted(returns.keys() & now.keys()):
        if not same(returns[friend], now[friend]):
            change = _finding(
                ChangeKind.FUNC_RETURN_CHANGED,
                f"{name}::{friend.partition('(')[0]}",
                f"Friend {friend} of class template {name} changed its return "
                f"type: {returns[friend]} -> {now[friend]}",
                returns[friend],
                now[friend],
            )
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "func_return_changed.template_pattern"
            change.modulation_reason = (
                "Every caller compiles its own copy of a friend a class "
                "template defines; source that uses the result may not compile."
            )
            yield change


def _offered(value: str | None) -> set[str]:
    """The static members and enumerators one members row names."""
    facts = json.loads(value) if value is not None else {}
    enums = facts.get("enums", {})
    constants = (constant for values in enums.values() for constant in values)
    return {*facts.get("variables", {}), *enums, *constants}


def _members(
    name: str,
    before: str,
    after: str,
    old: PatternSide,
    new: PatternSide,
    same: SameType,
) -> Iterator[Change]:
    old_facts, new_facts = json.loads(before), json.loads(after)
    bases = template_pattern(new.table.get(keys.TEMPLATE_CLASS + name, "[[], []]"))[0]
    # Names the class still offers, in whatever form.
    taken = {
        *_offered(after),
        *(m.partition("(")[0] for m in new_facts.get("static", {})),
        *(
            row.removeprefix(f"{name}::")
            for family in (keys.TEMPLATE_ALIAS, keys.TEMPLATE_CLASS, keys.USING)
            for row in new.rows(family)
            if row.startswith(f"{name}::")
        ),
    }
    # A removed member may have moved to a base this table describes.
    for base in bases:
        stem = strip_template_args(base).removeprefix("typename ")
        taken |= _offered(new.table.get(keys.PATTERN_FACTS + stem))
    if new_facts.get("final") and not old_facts.get("final"):
        yield _finding(
            ChangeKind.TYPE_BECAME_FINAL,
            name,
            f"Class template {name} became final: nothing can derive from it",
            "non-final",
            "final",
        )
    yield from _virtual_functions(name, old_facts, new_facts, derived=bool(bases))
    yield from _static_data(name, old_facts, new_facts, taken, same, old)
    yield from _enumerators(name, old_facts, new_facts, taken)
    yield from _functions(name, old_facts, new_facts, old, new, same)


def _alignment(name: str, before: str, after: str) -> Iterator[Change]:
    old, new = json.loads(before).get("align"), json.loads(after).get("align")
    if old != new:
        yield _finding(
            ChangeKind.TYPE_ALIGNMENT_CHANGED,
            name,
            f"alignas of class template {name} changed, so every specialization "
            "a caller instantiates has a new layout",
            old or "natural",
            new or "natural",
        )


def class_pattern_changes(
    old: PatternSide, new: PatternSide, survives: Callable[[str], bool]
) -> Iterator[Change]:
    """What changed in a class template's pattern that no record comparison
    reports. *survives* tells whether a name that lost its row is still
    declared in another form."""
    compared = {strip_template_args(n) for n in old.instances() & new.instances()}
    before, after = (side.rows(keys.TEMPLATE_CLASS) for side in (old, new))
    facts = [side.rows(keys.PATTERN_FACTS) for side in (old, new)]
    for name, value in sorted(before.items()):
        if name not in after:
            if (
                name not in compared
                and old.pattern_record(name) is None
                and not (
                    any(o in before and o not in after for o in _enclosing(name))
                    # Still there: type_access_changed reports it.
                    or keys.NONPUBLIC_TYPE + name in new.table
                    or survives(name)
                )
            ):
                yield _finding(
                    ChangeKind.TYPE_REMOVED,
                    name,
                    f"Class template {name} was removed",
                    name,
                    None,
                )
            continue
        same = _same_types(old, new, name)
        # An instance both sides laid out answers for its template, unless a
        # member started or stopped depending on a parameter: the arguments
        # nobody wrote in the header then lay it out differently.
        if name not in compared or _dependence_changed(value, after[name]):
            yield from _layout(name, value, after[name], same)
        rows = facts[0].get(name), facts[1].get(name)
        if rows[0] is None or rows[1] is None or rows[0] == rows[1]:
            continue
        if name not in compared:
            yield from _alignment(name, rows[0], rows[1])
        yield from _members(name, rows[0], rows[1], old, new, same)


def _same_types(old: PatternSide, new: PatternSide, scope: str) -> SameType:
    return lambda before, after: old.aliases.same(before, new.aliases, after, scope)
