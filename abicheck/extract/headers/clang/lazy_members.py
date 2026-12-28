# SPDX-License-Identifier: Apache-2.0
"""The members of a class nobody has completed yet.

``template <class T> struct Host { struct Rec { long a; char b; }; };`` defines
``Host<int>::Rec``, and clang shows it as declared until something needs its
layout. The layout pass lays it out; its template says what lies there. A
member whose type names a template parameter leaves the record as it was: its
type is another one in every instance.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ....model.export_entity_name import strip_template_args
from ....model.fact import replace_with_fact_sync

if TYPE_CHECKING:
    from ....model import AbiSnapshot, RecordType, TypeField

__all__ = ["LazyMembers"]

_TAG = re.compile(r"\b(?:struct|class|union|enum)\s+")
_TOP_CV = re.compile(r"^(?:(?:const|volatile)\s+)+")


def _plain(spelling: str) -> str:
    """*spelling* without what clang prints in one place and not in another."""
    text = _TAG.sub("", spelling).replace("_Bool", "bool")
    text = re.sub(r"(?<![\w>])::", "", " ".join(text.split()))
    # A space matters between two words only.
    return re.sub(r"(?<!\w) | (?!\w)", "", text)


class LazyMembers:
    """Gives a laid out record the members its class template declares.

    The layout names the type each member has in this instance. A member whose
    declared type is another one leads to a template parameter, or belongs to
    another specialization: that template does not define this record."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        declared = snapshot.declarations
        self._patterns: dict[str, list[RecordType]] = {}
        for t in declared.types:
            if t.is_template_pattern:
                name = strip_template_args(t.qualified_name or t.name)
                self._patterns.setdefault(name, []).append(t)
        self._typedefs = {**declared.typedefs, **declared.typedefs_qualified}

    def _names(self, scope: str, declared: str) -> set[str]:
        """What *declared* can name inside *scope*, typedefs followed."""
        parts = scope.split("::")
        scopes = ["::".join(parts[:n]) for n in range(len(parts), 0, -1)]
        found: set[str] = set()
        todo = [_TOP_CV.sub("", declared)]
        while todo:
            name = _TAG.sub("", todo.pop()).strip()
            rooted = name.startswith("::")
            for full in (
                [name[2:]] if rooted else [*(f"{s}::{name}" for s in scopes), name]
            ):
                if full not in found:
                    found.add(full)
                    if full in self._typedefs:
                        todo.append(self._typedefs[full])
        return {_plain(name) for name in found}

    def _has_type(self, scope: str, declared: str, measured: object) -> bool:
        if not isinstance(measured, str):
            return False
        if _plain(declared) == _plain(measured):
            return True
        # Clang prints a member of class type by the full name of the class.
        by_value = _TAG.match(measured) is not None and "*" not in measured
        return by_value and _plain(measured) in self._names(scope, declared)

    def __call__(self, record: RecordType, facts: Mapping[str, Any]) -> RecordType:
        name = record.qualified_name or record.name
        if not record.is_opaque or record.fields or "<" not in name:
            return record
        scope = strip_template_args(name)
        measured = [f for f in facts.get("fields", ()) if isinstance(f, dict)]
        fitting = [
            pattern.fields
            for pattern in self._patterns.get(scope, ())
            if self._lies_there(scope, pattern.fields, measured)
        ]
        # Where two that fit differ, nothing says which one defines the record.
        if not fitting or any(fields != fitting[0] for fields in fitting):
            return record
        members = [replace(f) for f in fitting[0]]
        return replace_with_fact_sync(record, fields=members)

    def _lies_there(
        self, scope: str, members: list[TypeField], measured: list[dict[str, Any]]
    ) -> bool:
        return [f.name for f in members] == [m.get("name") for m in measured] and all(
            self._has_type(scope, f.type, m.get("type"))
            and m.get("bitfield_bits") == (f.bitfield_bits if f.is_bitfield else None)
            for f, m in zip(members, measured, strict=True)
        )
