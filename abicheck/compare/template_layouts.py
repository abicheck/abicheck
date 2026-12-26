# SPDX-License-Identifier: Apache-2.0
"""Compare the layout two class templates give their instances.

A record comparison measures an instance both sides hold. Where there is none
(a header-only template, or an ``extern template`` the new header dropped), the
primary definitions are compared as they are written.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Protocol

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.template_argument_names import argument_names
from .scope_names import finding
from .template_declarations import incomparable_classes

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.entities import RecordType

__all__ = [
    "KeptLayouts",
    "same_layout_templates",
    "template_layout_changes",
    "template_pattern",
]


class LayoutSide(Protocol):
    @property
    def table(self) -> Mapping[str, str]: ...

    @property
    def types(self) -> Mapping[str, RecordType]: ...

    def rows(self, family: str) -> dict[str, str]: ...


def template_pattern(value: str) -> tuple[list[str], list[list[str]]]:
    """``(bases, [[field, type], ...])`` of a ``template-class`` row."""
    bases, fields = json.loads(value)
    return bases, fields


class KeptLayouts:
    """Which instances of a class template provably have one layout in two
    releases: the template states the same, and so does each argument."""

    def __init__(
        self, old: Mapping[str, str] | None, new: Mapping[str, str] | None
    ) -> None:
        self._templates = same_layout_templates(old, new)
        before, after = (
            keys.family_rows(table or {}, keys.TYPE_LAYOUT) for table in (old, new)
        )
        self._declared = before.keys() | after.keys()
        self._types = {
            name
            for name, digest in before.items()
            if digest and digest == after.get(name)
        }

    def keeps(self, specialization: str) -> bool:
        """Whether *specialization* is one."""
        template, _, arguments = specialization.partition("<")
        return template in self._templates and all(
            map(self._same_type, argument_names(arguments))
        )

    def _same_type(self, path: tuple[str, ...]) -> bool:
        if path[0] == "std":
            return True
        # A namespace in *path* has no row, and a member goes with its class.
        named = [part for part in path if part in self._declared]
        return bool(named) and self._types.issuperset(named)


def same_layout_templates(
    old: Mapping[str, str] | None, new: Mapping[str, str] | None
) -> frozenset[str]:
    """Class templates whose definitions provably give one layout for the same
    arguments.

    The digests of the primary definition and of each specialization the old
    header wrote are known and equal. An explicit specialization only the new
    header writes has a record of its own; a partial one could take over any
    instance.
    """
    before, after = (
        keys.family_rows(table or {}, keys.TEMPLATE_LAYOUT) for table in (old, new)
    )
    written, now_written = (
        keys.family_rows(table or {}, keys.TEMPLATE_SPECIALIZATIONS)
        for table in (old, new)
    )
    kept = set()
    for name in before.keys() & after.keys():
        was, now = keys.decode_mapping(before[name]), keys.decode_mapping(after[name])
        specialized = keys.decode_mapping(written.get(name)).keys()
        added = keys.decode_mapping(now_written.get(name)).keys() - specialized
        if all(
            was.get(arguments) is not None and was.get(arguments) == now.get(arguments)
            for arguments in ("", *specialized)
        ) and not any(map(keys.is_partial, added)):
            kept.add(name)
    return frozenset(kept)


def _instances(side: LayoutSide) -> dict[str, set[str]]:
    """Per class template, the instances *side* has a record of."""
    out: dict[str, set[str]] = {}
    for name, record in side.types.items():
        template, arguments, _ = name.partition("<")
        if arguments and not record.is_opaque:
            out.setdefault(template, set()).add("".join(name.split()))
    return out


def template_layout_changes(old: LayoutSide, new: LayoutSide) -> Iterator[Change]:
    before, after = _instances(old), _instances(new)
    measured = {t for t in before.keys() & after.keys() if before[t] & after[t]}
    patterns = {
        name
        for name, record in old.types.items()
        if record.is_template_pattern
        and (now := new.types.get(name)) is not None
        and now.is_template_pattern
    }
    skipped = measured | incomparable_classes(old.table, new.table)
    current = new.rows(keys.TEMPLATE_CLASS)
    for name, value in sorted(old.rows(keys.TEMPLATE_CLASS).items()):
        if name in skipped:
            continue
        if name not in current:
            # A record of the pattern or of an instance reports its removal.
            if name not in before.keys() | after.keys() and not any(
                (record := side.types.get(name)) is not None
                and record.is_template_pattern
                for side in (old, new)
            ):
                yield finding(
                    ChangeKind.TYPE_REMOVED,
                    name,
                    f"Class template {name} was removed",
                    name,
                    None,
                )
            continue
        recorded = name in patterns
        if value != current[name]:
            yield from _member_changes(name, value, current[name], recorded)
        yield from _stated_changes(name, old.table, new.table, recorded)


def _member_changes(
    name: str, before: str, after: str, recorded: bool
) -> Iterator[Change]:
    """Bases and data members. The record of a pattern (*recorded*) lists them
    too, but not where one moved."""
    (old_bases, old_fields), (new_bases, new_fields) = (
        template_pattern(before),
        template_pattern(after),
    )
    if old_bases != new_bases and not recorded:
        yield finding(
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
    if recorded and kind is not ChangeKind.TYPE_FIELD_OFFSET_CHANGED:
        return
    yield finding(
        kind,
        name,
        f"Data members of class template {name} changed, so every "
        "specialization a caller instantiates has a new layout",
        "; ".join(f"{t} {f}" for f, t in old_fields),
        "; ".join(f"{t} {f}" for f, t in new_fields),
    )


def _stated_changes(
    name: str, old: Mapping[str, str], new: Mapping[str, str], recorded: bool
) -> Iterator[Change]:
    """What a definition states besides the types of its members."""
    if any(keys.TEMPLATE_LAYOUT + name not in table for table in (old, new)):
        return  # not collected
    for family, kind, what in (
        (keys.TEMPLATE_ALIGNMENT, ChangeKind.TYPE_ALIGNMENT_CHANGED, "Alignment"),
        (keys.TEMPLATE_BIT_FIELDS, ChangeKind.FIELD_BITFIELD_CHANGED, "Bit-fields"),
        (keys.TEMPLATE_VIRTUAL, ChangeKind.TYPE_VTABLE_CHANGED, "Virtual interface"),
    ):
        before, after = old.get(family + name), new.get(family + name)
        if before == after or (
            recorded and kind is not ChangeKind.TYPE_ALIGNMENT_CHANGED
        ):
            continue
        was, now = (_listed(value) for value in (before, after))
        yield finding(
            kind,
            name,
            f"{what} of class template {name} changed: {was} -> {now}",
            was,
            now,
        )


def _listed(value: str | None) -> str:
    stated = json.loads(value or "[]")
    if isinstance(stated, dict):
        stated = [f"{k.partition(' ')[2]} : {width}" for k, width in stated.items()]
    return "; ".join(stated) or "none"
