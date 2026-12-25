# SPDX-License-Identifier: Apache-2.0
"""Compare class templates by their written pattern.

CastXML writes no record for a template nothing instantiates, and the clang
backend's pattern record has no offsets, nested classes or alignment. The rows
``TEMPLATE_CLASS`` and ``TEMPLATE_MEMBERS`` carry the pattern for both, with
the template's parameters spelled by position. What the record comparison
already sees is left to it: a template both sides instantiate with the same
arguments, and the facts a pattern record states.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import family_rows
from .template_surface import strip_template_args

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.entities import RecordType

__all__ = ["PatternSide", "class_pattern_changes", "pattern_bases"]


def _compact(name: str) -> str:
    return "".join(name.split())


@dataclass(frozen=True)
class PatternSide:
    """One snapshot's template rows and the records it holds."""

    table: Mapping[str, str]
    types: Mapping[str, RecordType]
    #: Whether a name is still declared in another form (an alias, a type).
    declares: Callable[[str], bool]

    def rows(self, family: str) -> dict[str, str]:
        return family_rows(self.table, family)

    def instances(self) -> set[str]:
        """The records laid out from a primary template: a written explicit
        specialization is a class of its own and says nothing about it."""
        own = {_compact(name) for name in self.rows(keys.TEMPLATE_SPECIALIZATION)}
        return {
            name
            for name, record in self.types.items()
            if "<" in name
            and not record.is_template_pattern
            and not record.is_opaque
            and _compact(name) not in own
        }

    def pattern_record(self, name: str) -> RecordType | None:
        """*name*'s pattern record, unless it is nested in another pattern: no
        export reaches such a record, so scoping drops what is said about it."""
        owner = name.rpartition("::")[0]
        if owner and keys.TEMPLATE_CLASS + owner in self.table:
            return None
        record = self.types.get(name)
        return record if record is not None and record.is_template_pattern else None


def pattern_bases(value: str) -> list[str]:
    return [str(base) for base in json.loads(value)[0]]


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


def _record_differs(old: RecordType, new: RecordType) -> bool:
    """Whether the record comparison has a field or base to report."""

    def written(record: RecordType) -> tuple[dict[str, str], list[str]]:
        bases = record.bases_fact.value if record.bases_fact is not None else None
        return {f.name: f.type for f in record.fields}, list(bases or ())

    return written(old) != written(new)


def _layout(name: str, before: str, after: str) -> Iterator[Change]:
    (old_bases, old_fields), (new_bases, new_fields) = (
        json.loads(before),
        json.loads(after),
    )
    if old_bases != new_bases:
        yield _finding(
            ChangeKind.TYPE_BASE_CHANGED,
            name,
            f"Base classes of class template {name} changed",
            ", ".join(old_bases) or None,
            ", ".join(new_bases) or None,
        )
    if old_fields == new_fields:
        return
    before_types, after_types = dict(old_fields), dict(new_fields)
    kind = (
        ChangeKind.TYPE_FIELD_REMOVED
        if before_types.keys() - after_types.keys()
        else ChangeKind.TYPE_FIELD_ADDED
        if after_types.keys() - before_types.keys()
        else ChangeKind.TYPE_FIELD_TYPE_CHANGED
        if before_types != after_types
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
    name: str, old: Mapping[str, Any], new: Mapping[str, Any], taken: set[str]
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
        if new_kind != kind:
            yield _finding(
                ChangeKind.VAR_TYPE_CHANGED,
                member,
                f"Static data member {member} changed type: {kind} -> {new_kind}",
                kind,
                new_kind,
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
    name: str, old: Mapping[str, Any], new: Mapping[str, Any], side: PatternSide
) -> Iterator[Change]:
    static, now = old.get("static", {}), new.get("static", {})
    for method in sorted(static.keys() & now.keys()):
        if static[method] != now[method]:
            yield _finding(
                ChangeKind.FUNC_STATIC_CHANGED,
                f"{name}::{method}",
                f"{name}::{method} "
                + ("became static" if now[method] else "is no longer static"),
                "static" if static[method] else "non-static",
                "static" if now[method] else "non-static",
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


def _offered(value: str | None) -> set[str]:
    """The static members and enumerators one members row names."""
    facts = json.loads(value) if value is not None else {}
    enums = facts.get("enums", {})
    constants = (constant for values in enums.values() for constant in values)
    return {*facts.get("variables", {}), *enums, *constants}


def _members(name: str, before: str, after: str, new: PatternSide) -> Iterator[Change]:
    old_facts, new_facts = json.loads(before), json.loads(after)
    bases = pattern_bases(new.table.get(keys.TEMPLATE_CLASS + name, "[[], []]"))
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
        taken |= _offered(new.table.get(keys.TEMPLATE_MEMBERS + stem))
    if new_facts.get("final") and not old_facts.get("final"):
        yield _finding(
            ChangeKind.TYPE_BECAME_FINAL,
            name,
            f"Class template {name} became final: nothing can derive from it",
            "non-final",
            "final",
        )
    yield from _virtual_functions(name, old_facts, new_facts, derived=bool(bases))
    yield from _static_data(name, old_facts, new_facts, taken)
    yield from _enumerators(name, old_facts, new_facts, taken)
    yield from _functions(name, old_facts, new_facts, new)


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
    facts = [side.rows(keys.TEMPLATE_MEMBERS) for side in (old, new)]
    for name, value in sorted(before.items()):
        if name in compared:
            continue
        old_record, new_record = old.pattern_record(name), new.pattern_record(name)
        if name not in after:
            if old_record is None and not (
                any(o in before and o not in after for o in _enclosing(name))
                # Still there: type_access_changed reports it.
                or keys.NONPUBLIC_TYPE + name in new.table
                or survives(name)
            ):
                yield _finding(
                    ChangeKind.TYPE_REMOVED,
                    name,
                    f"Class template {name} was removed",
                    name,
                    None,
                )
            continue
        recorded = old_record is not None and new_record is not None
        if value != after[name] and not (
            old_record is not None
            and new_record is not None
            and _record_differs(old_record, new_record)
        ):
            yield from _layout(name, value, after[name])
        rows = facts[0].get(name), facts[1].get(name)
        if rows[0] is None or rows[1] is None or rows[0] == rows[1]:
            continue
        yield from _alignment(name, rows[0], rows[1])
        if not recorded:
            yield from _members(name, rows[0], rows[1], new)
