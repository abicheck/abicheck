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
    from ....model import AbiSnapshot, RecordType

__all__ = ["LazyMembers"]

_WORD = re.compile(r"[A-Za-z_]\w*")
_LANGUAGE = frozenset(
    "const volatile struct class union enum void bool char wchar_t char8_t char16_t "
    "char32_t short int long signed unsigned float double __int128 std nullptr_t "
    "noexcept".split()
)


class LazyMembers:
    """Gives a laid out record the members its class template declares."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        declared = snapshot.declarations
        self._patterns = {
            t.qualified_name or t.name: t
            for t in declared.types
            if t.is_template_pattern
        }
        names = (
            *(t.qualified_name or t.name for t in declared.types),
            *(e.qualified_name or e.name for e in declared.enums),
            *declared.typedefs,
        )
        self._known = (
            _LANGUAGE.union(*map(_WORD.findall, names)) if names else _LANGUAGE
        )

    def __call__(self, record: RecordType, facts: Mapping[str, Any]) -> RecordType:
        name = record.qualified_name or record.name
        if not record.is_opaque or record.fields or "<" not in name:
            return record
        pattern = self._patterns.get(strip_template_args(name))
        if pattern is None or [f.name for f in pattern.fields] != [
            f.get("name") for f in facts.get("fields", ()) if isinstance(f, dict)
        ]:
            return record
        if any(set(_WORD.findall(f.type)) - self._known for f in pattern.fields):
            return record
        return replace_with_fact_sync(
            record, fields=[replace(f) for f in pattern.fields]
        )
