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
#: Marks a record whose ``name`` is a typedef's, not a tag of its own.
UNTAGGED = "abicheck-untagged"
_NAMED_AFTER_CLASS = ("Constructor", "Destructor")


def name_typedef_owned_records(
    typedefs: Iterable[Element], id_map: Mapping[str, Element]
) -> None:
    """Name each unnamed record after the first typedef that declares it.

    Not where C, whose tags have a name space of their own (C17 6.2.3), gives
    that name to another tag: the two types would share it."""
    named = set()
    tags = {
        (element.get("context"), element.get("name"))
        for element in id_map.values()
        if element.tag in (*_RECORDS, "Enumeration") and element.get("name")
    }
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
            and (typedef.get("context"), name) not in tags
            and target is not None
            and target.tag in _RECORDS
            and target.get("name") == ""
            and target.get("context") == typedef.get("context")
        ):
            target.set("name", name)
            target.set(UNTAGGED, "1")
            named.add(target.get("id", ""))
    if not named:
        return
    # Only elements with an id are in the map: a record or its constructor belongs
    # to one place, unlike an ``Argument``, which several functions share.
    for structor in id_map.values():
        if (
            structor.tag in _NAMED_AFTER_CLASS
            and not structor.get("name")
            and structor.get("context") in named
        ):
            structor.set("name", id_map[structor.get("context", "")].get("name", ""))
