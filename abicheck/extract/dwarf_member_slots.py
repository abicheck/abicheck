# SPDX-License-Identifier: Apache-2.0
"""What debug info says about members and names the library may not export.

GCC writes every declared member of a class, used or not: an inline function's
result, a constant's type and value, a nested type's access. Clang writes the
members its unit uses, so a missing row proves nothing. Friends and member
templates are never written. ``using ::f``, ``using namespace n`` and
``namespace a = n`` are, with the file that says them; only a header's reaches
clients.

The rows join ``AbiSnapshot.resolved_slot_types`` under the slots that
``model/resolved_type`` names. Members are read for the classes that an exported
C++ symbol names, so the cost follows the library's interface.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..dwarf_utils import attr_bool, attr_int, attr_str
from ..model.elf_facts import ElfMetadata, SymbolBinding
from ..model.name_decoration.itanium_structors import locate, sibling_spellings
from ..model.resolved_type import (
    C_DEFINITION_SLOT,
    INLINE_NAMESPACE_SLOT,
    LIBRARY_BODIES_SLOT,
    MEMBER_CONSTANT_SLOT,
    MEMBER_RESULT_SLOT,
    MEMBER_VALUE_SLOT,
    MEMBER_VIRTUAL_SLOT,
    NAMESPACE_LINK_SLOT,
    OTHER_DEFINITION_SLOT,
    PRIVATE_TYPE_SLOT,
    SOURCE_TYPE_SLOT,
    TOOLCHAIN_ALIAS_SLOT,
    USING_SLOT,
    slot_key,
)
from .declaration_provenance import header_from_location
from .dwarf_decl_file import decl_file_path, declared_in_source
from .dwarf_member_functions import linkage_name
from .dwarf_refs import resolve_die_ref
from .toolchain_headers import is_toolchain_header

__all__ = ["MemberSlots", "of_exports"]

_PRIVATE = 3
_NESTED = frozenset(
    {
        "DW_TAG_structure_type",
        "DW_TAG_class_type",
        "DW_TAG_union_type",
        "DW_TAG_enumeration_type",
        "DW_TAG_typedef",
    }
)
_LENGTH = re.compile(r"\d{1,9}")
#: The standard names that a mangled name abbreviates.
_ABBREVIATED = {
    "Sa": ("std", "allocator"),
    "Sb": ("std", "basic_string"),
    "Ss": ("std", "basic_string", "string"),
    "Si": ("std", "basic_istream", "istream"),
    "So": ("std", "basic_ostream", "ostream"),
    "Sd": ("std", "basic_iostream", "iostream"),
    "St": ("std",),
}
_GNU = re.compile(r"\bGNU \S+ (\d+)")
#: The first release checked to write a nested type's access where it differs
#: from the class default, which is what gives a missing attribute a meaning.
_STATES_NESTED_ACCESS = 13

#: Spells the type a DIE's ``DW_AT_type`` gives, or ``None``.
Spell = Callable[[Any, Any], str | None]


def of_exports(elf: ElfMetadata, exported: Iterable[str]) -> MemberSlots:
    """A collector for the classes that the C++ symbols *exported* mention."""
    return MemberSlots(
        _ExportedNames.of(exported),
        frozenset(s.name for s in elf.symbols if s.binding is SymbolBinding.GLOBAL),
    )


@dataclass
class _ExportedNames:
    """The names inside mangled symbols, read without a demangler: a snapshot may
    not depend on which optional tools are installed."""

    #: Identifier -> the numbers of the symbols that spell it.
    _symbols: dict[str, set[int]] = field(default_factory=dict)

    @classmethod
    def of(cls, exported: Iterable[str]) -> _ExportedNames:
        names = cls()
        for number, symbol in enumerate(exported):
            if symbol.startswith("_Z"):
                for name in _identifiers(symbol):
                    names._symbols.setdefault(name, set()).add(number)
        return names

    def __contains__(self, qualified: object) -> bool:
        """Whether one symbol spells every part of the name *qualified*."""
        parts = [self._symbols.get(p, set()) for p in str(qualified).split("::")]
        return bool(set.intersection(*sorted(parts, key=len)))


def _identifiers(symbol: str) -> Iterable[str]:
    # A length starts where digits do, or right after a name: ``2v11X`` is v1, X.
    starts = {length.start() for length in _LENGTH.finditer(symbol)}
    pending = list(starts)
    while pending:
        if length := _LENGTH.match(symbol, pending.pop()):
            end = length.end() + int(length[0])
            yield symbol[length.end() : end]
            if end not in starts:
                starts.add(end)
                pending.append(end)
    for short, names in _ABBREVIATED.items():
        if short in symbol:
            yield from names


def _structor_exports(symbol: str) -> tuple[str, ...]:
    """The symbols of the constructor or destructor that *symbol* declares.

    GCC names the declaration ``C4`` or ``D4``, which no object file defines.
    """
    span = locate(symbol)
    if span is None:
        return ()
    complete = f"{symbol[: span[0]]}{symbol[span[0]]}1{symbol[span[1] :]}"
    return (complete, *sibling_spellings(complete))


def _without_arguments(name: str) -> str:
    depth, kept = 0, []
    for char in name:
        depth += char == "<"
        if not depth:
            kept.append(char)
        depth -= char == ">"
    return "".join(kept)


@dataclass
class MemberSlots:
    classes: _ExportedNames = field(default_factory=_ExportedNames)
    #: Exports that bind to one definition, which an inline function's do not.
    strong: frozenset[str] = frozenset()
    _rows: list[tuple[str, str | None]] = field(default_factory=list)
    #: Class -> whether every member function it declares is in *strong*.
    _library_bodies: dict[str, bool] = field(default_factory=dict)
    _toolchain_aliases: dict[str, bool] = field(default_factory=dict)
    _gnu: dict[int, int] = field(default_factory=dict)
    #: Class or nested type -> whether a source file defines it.
    _in_source: dict[str, bool | None] = field(default_factory=dict)
    #: DIE offset -> the namespace, or the alias of one, that it declares.
    _namespaces: dict[int, str] = field(default_factory=dict)
    _links: list[tuple[str, int]] = field(default_factory=list)

    def record(self, name: str, die: Any, children: Any, cu: Any, spell: Spell) -> None:
        """Note the members of the class *name* that *die* defines."""
        if _without_arguments(name) not in self.classes and not self._nested(name):
            return
        release = self._gnu_release(cu)
        bodies = release > 0
        self._defined(name, die, cu)
        for child in children:
            if child.tag == "DW_TAG_subprogram":
                bodies = self._function(name, die, child, cu, spell) and bodies
            elif child.tag in ("DW_TAG_variable", "DW_TAG_member"):
                self._constant(name, die, child, cu, spell)
            elif child.tag in _NESTED:
                leaf = attr_str(child, "DW_AT_name")
                if leaf and child.tag != "DW_TAG_typedef":
                    self._defined(f"{name}::{leaf}", child, cu)
                if leaf and _is_private(die, child):
                    stated = "DW_AT_accessibility" in child.attributes
                    known = stated or release >= _STATES_NESTED_ACCESS
                    key = slot_key(PRIVATE_TYPE_SLOT, f"{name}::{leaf}")
                    self._rows.append((key, "private" if known else "unknown"))
        self._library_bodies[name] = self._library_bodies.get(name, True) and bodies

    def _defined(self, name: str, die: Any, cu: Any) -> None:
        """Note the kind of file that defines the type *name*."""
        if "DW_AT_declaration" in die.attributes:
            return
        source = declared_in_source(die, cu)
        if self._in_source.setdefault(name, source) != source:
            self._in_source[name] = False

    def _source_only(self, name: str) -> bool:
        """Whether a source file defines *name* and a header a class around it."""
        if not self._in_source[name]:
            return False
        while name := name.rpartition("::")[0]:
            if self._in_source.get(name) is False:
                return True
        return False

    def _nested(self, name: str) -> bool:
        return name.rpartition("::")[0] in self._library_bodies

    def _gnu_release(self, cu: Any) -> int:
        """The GCC release that wrote *cu*; 0 for another compiler."""
        key = getattr(cu, "cu_offset", -1)
        if key not in self._gnu:
            producer = (
                "" if cu is None else attr_str(cu.get_top_DIE(), "DW_AT_producer")
            )
            found = _GNU.search(producer)
            self._gnu[key] = int(found[1]) if found else 0
        return self._gnu[key]

    def _function(self, name: str, die: Any, child: Any, cu: Any, spell: Spell) -> bool:
        """Note one member function; whether only the library holds its body."""
        if attr_bool(child, "DW_AT_artificial") or attr_bool(child, "DW_AT_deleted"):
            return True
        symbol = linkage_name(child)
        if not symbol:
            return False
        variants = _structor_exports(symbol)
        if symbol in self.strong or any(v in self.strong for v in variants):
            return True
        # A client may override a private virtual function.
        virtual = attr_int(child, "DW_AT_virtuality") > 0
        if not variants and (virtual or not _is_private(die, child)):
            key = slot_key(MEMBER_RESULT_SLOT, name, symbol)
            self._rows.append((key, spell(child, cu)))
            if virtual and self._in_source.get(name) is False:
                self._rows.append((slot_key(MEMBER_VIRTUAL_SLOT, name, symbol), ""))
        return False

    def _constant(self, name: str, die: Any, child: Any, cu: Any, spell: Spell) -> None:
        # GCC leaves the access of a constexpr member out, public in a ``class``
        # and private in a ``struct`` alike. The class's own default decides, so
        # a constant of a ``class`` that may be public is not recorded.
        symbol = linkage_name(child)
        if not symbol or symbol in self.strong or _is_private(die, child):
            return
        text = spell(child, cu)
        self._rows.append((slot_key(MEMBER_CONSTANT_SLOT, name, symbol), text))
        value = child.attributes.get("DW_AT_const_value")
        if value is not None:
            written = value.value
            if isinstance(written, (bytes, list)):
                written = bytes(written).hex()
            self._rows.append((slot_key(MEMBER_VALUE_SLOT, name, symbol), str(written)))

    def typedef(self, name: str, die: Any, cu: Any) -> None:
        """Note whether each declaration of the alias *name* is a toolchain's."""
        if self._toolchain_aliases.get(name, True):
            path = header_from_location(decl_file_path(die, cu))
            owned = path is not None and is_toolchain_header(path)
            self._toolchain_aliases[name] = owned

    def namespace(self, die: Any, name: str) -> None:
        """Note the namespace *name*, and that it is inline (DWARF 5 says so)."""
        self._namespaces[die.offset] = name
        if attr_bool(die, "DW_AT_export_symbols"):
            self._rows.append((slot_key(INLINE_NAMESPACE_SLOT, name), ""))

    def imported(self, die: Any, cu: Any, scope: str) -> None:
        """Note what a header's declaration *die* makes visible in *scope*: a
        using-declaration of a C function, a using-directive or an alias of a
        namespace."""
        if declared_in_source(die, cu) is not False:
            return
        try:
            target = resolve_die_ref(die, "DW_AT_import", cu)
        except Exception:  # noqa: BLE001 - an unreadable link names nothing
            return
        alias = attr_str(die, "DW_AT_name")
        if alias or die.tag == "DW_TAG_imported_module":
            inside = "::".join(part for part in (scope, alias) if part)
            if alias:
                self._namespaces[die.offset] = inside
            self._links.append((inside, target.offset))
            return
        name = attr_str(target, "DW_AT_name")
        if target.tag != "DW_TAG_subprogram" or not name or linkage_name(target):
            return
        spelled = f"{scope}::{name}" if scope else name
        self._rows.append((slot_key(USING_SLOT, spelled), name))

    def defined_as(self, definitions: Iterable[tuple[str, str, bool]]) -> None:
        """Note each ``(export, name of the function that has its code, whether
        that function is C)``."""
        for export, own, is_c in definitions:
            self._rows.append((slot_key(OTHER_DEFINITION_SLOT, export), own))
            if is_c:
                self._rows.append((slot_key(C_DEFINITION_SLOT, export), ""))

    def rows(self) -> list[tuple[str, str | None]]:
        """The rows of ``AbiSnapshot.resolved_slot_types`` this walk found."""
        rows = list(self._rows)
        open_classes = {n for n, bodies in self._library_bodies.items() if not bodies}
        for name in tuple(open_classes):  # a nested class may use its owners
            while name := name.rpartition("::")[0]:
                open_classes.add(name)
        rows += [
            (slot_key(LIBRARY_BODIES_SLOT, name), "")
            for name in self._library_bodies
            if name not in open_classes
        ]
        rows += [
            (slot_key(SOURCE_TYPE_SLOT, name), "")
            for name in self._in_source
            if self._source_only(name)
        ]
        rows += [
            (slot_key(NAMESPACE_LINK_SLOT, scope, self._namespaces[target]), "")
            for scope, target in self._links
            if target in self._namespaces
        ]
        rows += [
            (slot_key(TOOLCHAIN_ALIAS_SLOT, alias), "")
            for alias, owned in self._toolchain_aliases.items()
            if owned
        ]
        return rows


def _is_private(owner: Any, member: Any) -> bool:
    access = attr_int(member, "DW_AT_accessibility")
    if access:
        return access == _PRIVATE
    return bool(owner.tag == "DW_TAG_class_type")
