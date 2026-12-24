# SPDX-License-Identifier: Apache-2.0
"""The DWARF forms whose value depends on where their unit came from.

A string or address index, an offset into another file and a section offset
mean nothing outside the file they were written in. ``dwarf_linked`` joins
units of several files, so it renames these forms in the abbreviation tables
it hands to pyelftools and resolves each value as it is parsed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from elftools.construct.lib.container import Container
from elftools.dwarf.abbrevtable import AbbrevDecl

__all__ = [
    "ADDRESS_INDEX_FORMS",
    "ALT_REFERENCE_FORMS",
    "ALT_STRING_FORMS",
    "FixedWidth",
    "LINKED_FORMS",
    "LINKED_FORM_PREFIX",
    "LIST_INDEX_FORMS",
    "LinkedAbbrevs",
    "ResolvedForm",
    "STRING_INDEX_FORMS",
]

#: Prefix of a form whose value :class:`_Unit` resolves while parsing. The
#: rest of the name is the form as written, which fixes its encoded size.
LINKED_FORM_PREFIX = "linked:"

STRING_INDEX_FORMS = (
    "DW_FORM_strx",
    "DW_FORM_strx1",
    "DW_FORM_strx2",
    "DW_FORM_strx3",
    "DW_FORM_strx4",
    "DW_FORM_GNU_str_index",
)
ADDRESS_INDEX_FORMS = (
    "DW_FORM_addrx",
    "DW_FORM_addrx1",
    "DW_FORM_addrx2",
    "DW_FORM_addrx3",
    "DW_FORM_addrx4",
    "DW_FORM_GNU_addr_index",
)
ALT_STRING_FORMS = ("DW_FORM_GNU_strp_alt", "DW_FORM_strp_sup")
ALT_REFERENCE_FORMS = ("DW_FORM_GNU_ref_alt", "DW_FORM_ref_sup4", "DW_FORM_ref_sup8")
LIST_INDEX_FORMS = ("DW_FORM_loclistx", "DW_FORM_rnglistx")
LINKED_FORMS = frozenset(
    (
        *STRING_INDEX_FORMS,
        *ADDRESS_INDEX_FORMS,
        *ALT_STRING_FORMS,
        *ALT_REFERENCE_FORMS,
        *LIST_INDEX_FORMS,
        "DW_FORM_ref_addr",
    )
)


@dataclass(frozen=True)
class FixedWidth:
    """Reader of an unsigned fixed-width value."""

    width: int
    order: str

    def parse_stream(self, stream: Any) -> int:
        return int.from_bytes(stream.read(self.width), self.order)  # type: ignore[arg-type]


@dataclass(frozen=True)
class ResolvedForm:
    """A form reader whose raw value is mapped to what it stands for."""

    reader: Any
    resolve: Callable[[int], Any]

    def parse_stream(self, stream: Any) -> Any:
        return self.resolve(self.reader.parse_stream(stream))


class LinkedAbbrevs:
    """An abbreviation table whose indirect forms carry the linked prefix."""

    def __init__(self, table: Any) -> None:
        self._table = table
        self._cache: dict[int, Any] = {}

    @property
    def _abbrev_map(self) -> Any:
        """The table's declarations by code, as pyelftools' own class has it."""
        return self._table._abbrev_map

    def get_abbrev(self, code: int) -> Any:
        found = self._cache.get(code)
        if found is None:
            found = self._cache[code] = self._renamed(self._table.get_abbrev(code))
        return found

    @staticmethod
    def _renamed(decl: Any) -> Any:
        specs = decl["attr_spec"]
        if not any(s.form in LINKED_FORMS for s in specs):
            return decl
        renamed = [
            Container(name=s.name, form=LINKED_FORM_PREFIX + s.form, value=None)
            if s.form in LINKED_FORMS
            else s
            for s in specs
        ]
        return AbbrevDecl(
            decl.code,
            Container(
                tag=decl["tag"],
                children_flag=decl["children_flag"],
                attr_spec=renamed,
            ),
        )
