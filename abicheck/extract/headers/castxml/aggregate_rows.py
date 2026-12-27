# SPDX-License-Identifier: Apache-2.0
"""Which classes are aggregates, read from CastXML's own output.

The clang join answers this for any header it parses. A header of plain
structs asks for no join, and there CastXML's elements decide it: it states
each member's access and which functions are implicit. Only an inline
constructor is ambiguous (``W() = default`` leaves a C++17 class an aggregate
and CastXML does not mark it), and an inline function requests the join.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from xml.etree.ElementTree import Element  # nosec B405 - type only

from ....model import source_name_table as keys

__all__ = ["castxml_aggregate_rows"]

_RECORDS = {"Struct", "Class", "Union"}


def _qualified(element: Element, by_id: dict[str, Element]) -> str | None:
    """The scoped name, or ``None`` when no caller can write it: inside an
    unnamed scope or a function, or not public."""
    names: list[str] = []
    current: Element | None = element
    while current is not None and current.get("name") != "::":
        name = current.get("name")
        if (
            not name
            or current.tag not in {*_RECORDS, "Namespace"}
            or current.get("access", "public") != "public"
        ):
            return None
        names.append(name)
        current = by_id.get(current.get("context") or "")
    return "::".join(reversed(names))


def _facts(members: list[Element], *, union: bool) -> dict[str, object] | None:
    fields = [m for m in members if m.tag == "Field"]
    written = [
        m for m in members if m.tag == "Constructor" and m.get("artificial") != "1"
    ]
    if any(m.get("inline") == "1" for m in written):
        return None
    if written:
        return {"constructors": True}
    if (
        not fields
        or any(m.get("virtual") == "1" for m in members)
        or any(f.get("access", "public") != "public" for f in fields)
    ):
        return None
    names = [f.get("name") or "" for f in fields if f.get("name") or not f.get("bits")]
    return {"members": names[:1] if union else names}


def castxml_aggregate_rows(
    root: Element, file_ids: Collection[str | None]
) -> list[tuple[str, str, str]]:
    """``(key, value, declaring header)`` of the classes in *file_ids*."""
    by_id = {el.get("id") or "": el for el in root}
    files = {el.get("id"): el.get("name") or "" for el in root.iter("File")}
    rows = []
    for element in root:
        if (
            element.tag not in _RECORDS
            or element.get("file") not in file_ids
            or element.get("incomplete") == "1"
            or element.get("bases")
        ):
            continue
        name = _qualified(element, by_id)
        members = [
            by_id[m] for m in (element.get("members") or "").split() if m in by_id
        ]
        facts = _facts(members, union=element.tag == "Union")
        if name and facts:
            value = json.dumps(facts, sort_keys=True)
            rows.append((keys.AGGREGATE + name, value, files[element.get("file")]))
    return rows
