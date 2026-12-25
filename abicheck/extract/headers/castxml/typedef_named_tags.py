# SPDX-License-Identifier: Apache-2.0
"""``typedef struct { ... } T;`` declares a type that every reference calls ``T``.

CastXML leaves the record and its implicit members without a name, while clang
and DWARF use the typedef's: in C++ that is the type's name for linkage
([dcl.typedef]). Without it, giving the same record the tag ``T`` changed the
spelling of every declaration that mentions it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from xml.etree.ElementTree import Element

_RECORDS = ("Struct", "Class", "Union")
_NAMED_AFTER_CLASS = ("Constructor", "Destructor")


def name_typedef_owned_records(
    typedefs: Iterable[Element], id_map: Mapping[str, Element]
) -> None:
    """Name each unnamed record after the first typedef that declares it."""
    named = set()
    for typedef in typedefs:
        name = typedef.get("name")
        target = id_map.get(typedef.get("type", ""))
        for _ in range(16):
            if target is None or target.tag not in (
                "ElaboratedType",
                "CvQualifiedType",
            ):
                break
            target = id_map.get(target.get("type", ""))
        if (
            name
            and target is not None
            and target.tag in _RECORDS
            and target.get("name") == ""
            and target.get("context") == typedef.get("context")
        ):
            target.set("name", name)
            named.add(target.get("id", ""))
    if not named:
        return
    for element in id_map.values():
        if (
            element.tag in _NAMED_AFTER_CLASS
            and not element.get("name")
            and element.get("context") in named
        ):
            element.set("name", id_map[element.get("context", "")].get("name", ""))
