# SPDX-License-Identifier: Apache-2.0
"""Compilation units whose producer was told to leave declarations out.

``-g1``, ``-gline-tables-only`` and ``-gmlt`` keep line numbers and, in GCC,
bare function and variable names. Read as declarations, ``int f(S *)`` becomes
``void f()``. Such a unit is not walked: its exports stay known from the symbol
table alone, and the snapshot says what was not assessed.

``-femit-struct-debug-*`` keeps the declarations and drops the members of
records defined in other files; those units are walked and disclosed.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterator, Sequence, Set
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from ..dwarf_utils import unit_producer
from ..model import Variable
from ..model.debug_vocabulary import (
    ATOMIC,
    DEFINITIONS,
    FRONT_END,
    NAMESPACE,
    RVALUE_REFERENCE,
)
from ..model.producer_switches import producer_words
from .dwarf_optimizer_units import is_optimizer_producer
from .dwarf_producer import unit_ranges
from .elf_bulk_entries import symbols_of
from .extraction_limitations import record_debug_limitation, record_vocabulary_gap

__all__ = [
    "described_units",
    "disclose_undescribed_code",
    "omits_declarations",
    "record_undescribed_code",
    "record_vocabulary",
]

REDUCED_UNITS = (
    "reduced debug info: {count} of {total} compilation units were built with "
    "-g1 or -gline-tables-only, which records no types, parameters or return "
    "types, so changes in them are not assessed"
)
REDUCED_RECORDS = (
    "reduced debug info: compilation units were built with {flag}, which omits "
    "the members of records defined in other files, so changes in them are not "
    "assessed"
)
UNDESCRIBED_CODE = (
    "partial debug info: {count} exported functions lie in code built without "
    "debug info, so their signatures and the types only they use are not assessed"
)
OLD_REFERENCES = (
    "DWARF 2 and 3 have no rvalue reference: a compiler may write T && as T &, "
    "so a change between the two is not assessed"
)
UNSCOPED_NAMES = (
    "GCC's strict DWARF 2 records no namespaces: types that differ only in "
    "their namespace are not told apart"
)
OPTIMIZER_TYPES = (
    "reduced debug info: GCC before 8 wrote this library's -flto debug info at "
    "link time, without base classes, template arguments, _Atomic and variable "
    "argument lists, so changes in them are not assessed"
)

_LEVEL = re.compile(r"-g(?:gdb|stabs|dwarf)?(\d?)")
#: What Clang records for ``-g1`` and its own names of the level.
_LINES_ONLY = ("-gline-tables-only", "-gmlt", "-gline-directives-only")
_STRUCT_DEBUG = re.compile(r"-femit-struct-debug-(?!detailed=any\b)\S+")
_ASSEMBLER = {0x8001, 0x0031}  # DW_LANG_Mips_Assembler, DW_LANG_Assembly
_RUST = 0x1C  # DW_LANG_Rust
_VTABLE_SCOPES = (
    "DW_TAG_namespace",
    "DW_TAG_structure_type",
    "DW_TAG_class_type",
)
_ELSEWHERE = ("DW_AT_abstract_origin", "DW_AT_specification")


def _producer(top: Any) -> str:
    return unit_producer(top)


def _debug_level(producer: str) -> int | None:
    """The ``-g`` level *producer* records, options applied in order; ``None``:
    none.

    An option without a level raises the level to 2 and never lowers it.
    """
    level: int | None = None
    for option in producer_words(producer):
        found = _LEVEL.fullmatch(option)
        if found is not None:
            level = int(found[1]) if found[1] else max(level or 0, 2)
        elif re.fullmatch(r"-gdwarf-\d", option):
            level = max(level or 0, 2)
        elif option in _LINES_ONLY:
            level = 1
    return level


def _refers_to_types(top: Any) -> bool:
    table = top.cu.get_abbrev_table()._abbrev_map.values()
    return any(
        spec.name == "DW_AT_type" for entry in table for spec in entry["attr_spec"]
    )


def _marks_vtable(die: Any) -> bool:
    """Whether *die* only leads a debugger to a virtual table.

    Clang 21 writes the table, and a ``_vtable$`` variable of type ``void *`` in
    its class and namespaces, at every ``-g`` level.
    """
    name = die.attributes.get("DW_AT_linkage_name")
    if die.tag == "DW_TAG_variable":
        return name is not None and name.value.startswith(b"_ZTV")
    if die.tag not in _VTABLE_SCOPES or "DW_AT_byte_size" in die.attributes:
        return False
    inside = list(die.iter_children())
    return bool(inside) and all(
        _marks_vtable(child) or _declared(child) == b"_vtable$" for child in inside
    )


def _declared(die: Any) -> bytes | None:
    name = die.attributes.get("DW_AT_name")
    return None if name is None else bytes(name.value)


def omits_declarations(top: Any) -> bool:
    """Whether the unit under *top* lists code without its types."""
    attributes = top.attributes
    language = attributes.get("DW_AT_language")
    if language is not None and language.value in _ASSEMBLER:
        return False
    producer = _producer(top)
    if language is not None and language.value == _RUST:
        # rustc writes no level; debug = 1 keeps functions and drops all types.
        return not _refers_to_types(top)
    level = _debug_level(producer)
    if level is not None:
        return level == 1
    declared = marked = untyped = False
    for child in top.iter_children():
        own = child.attributes
        if _marks_vtable(child):
            marked = True
            continue
        if child.tag == "DW_TAG_pointer_type" and "DW_AT_type" not in own:
            untyped = True  # the marker's void *, or a parameter's
            continue
        if "DW_AT_type" in own or child.tag.endswith("_type"):
            return False
        if any(name in own for name in _ELSEWHERE) or child.tag in (
            "DW_TAG_imported_unit",
            "DW_TAG_namespace",
        ):
            return False
        if child.tag == "DW_TAG_variable":
            return True  # every C and C++ variable has a type
        declared = declared or "DW_AT_decl_line" in own
    if untyped and not marked:
        return False
    if declared:
        # Only functions that take and return nothing, unless GCC was asked not
        # to record its options: then nothing says the types were not dropped.
        return producer.startswith("GNU ") and " -" not in producer
    return any(name in attributes for name in ("DW_AT_ranges", "DW_AT_high_pc"))


def missing_words(unit: Any) -> dict[str, str]:
    """What *unit*'s DWARF cannot express (``model/debug_vocabulary.py``), each
    with the limitation it puts on a view that has no other source."""
    top = unit.get_top_DIE()
    language = top.attributes.get("DW_AT_language")
    if language is not None and language.value in _ASSEMBLER:
        return {}
    version = unit.header["version"]
    options = producer_words(_producer(top))
    found = {}
    if is_optimizer_producer(_producer(top)):
        found = {DEFINITIONS: "", FRONT_END: OPTIMIZER_TYPES}
        version = min(version, 4)  # no DW_TAG_atomic_type either
    if version < 5:
        found[ATOMIC] = ""
    if version < 4:
        found[RVALUE_REFERENCE] = OLD_REFERENCES
    if version < 3 and options[:1] == ["GNU"] and "-gstrict-dwarf" in options:
        found[NAMESPACE] = UNSCOPED_NAMES
    return found


def record_vocabulary(unit: Any) -> None:
    """Record the words *unit*'s DWARF lacks for the snapshot being built."""
    for gap in missing_words(unit):
        record_vocabulary_gap(gap)


def described_units(
    dwarf: Any,
    library: Path | None = None,
    variables: Sequence[Variable] = (),
) -> Iterator[Any]:
    """*dwarf*'s units that carry declarations; the others are disclosed.

    A unit is worth disclosing when it defines something *library* exports: the
    code of an exported function lies in it, or some exported object is not among
    *variables*, which the caller has filled once every unit was read.
    """
    total = 0
    reduced: list[tuple[Any, Any]] = []
    flags: set[str] = set()
    unsaid: set[str] = set()
    for unit in dwarf.iter_CUs():
        total += 1
        try:
            top = unit.get_top_DIE()
            omitted = omits_declarations(top)
            flags.update(_STRUCT_DEBUG.findall(_producer(top)))
            if not omitted:
                unsaid.update(filter(None, missing_words(unit).values()))
        except Exception:  # noqa: BLE001 - the walk meets and reports the defect
            omitted = False
        if omitted:
            reduced.append((unit, top))
        else:
            yield unit
    for reason in sorted(unsaid):
        record_debug_limitation(reason)
    if reduced:
        exports = _Exports.of(library, {v.mangled for v in variables})
        reduced = [r for r in reduced if exports.defined_in(dwarf, *r)]
    if reduced:
        record_vocabulary_gap(DEFINITIONS)
        record_debug_limitation(REDUCED_UNITS.format(count=len(reduced), total=total))
    for flag in sorted(flags):
        record_debug_limitation(REDUCED_RECORDS.format(flag=flag))


def record_undescribed_code(dwarf: Any, library: Path, names: Set[str]) -> None:
    """Disclose the exports among *names* that no unit of *dwarf* compiled.

    An alias or an IFUNC has no entry under its own name either, but its code
    lies in a described unit.
    """
    try:
        with library.open("rb") as stream:
            elf = ELFFile(stream)  # type: ignore[no-untyped-call]
            code = {
                symbol["st_value"]
                for symbol in symbols_of(elf.get_section_by_name(".dynsym"))
                if symbol["st_shndx"] != "SHN_UNDEF"
                and symbol["st_value"]
                and symbol.name.partition("@")[0] in names
            }
        range_lists = dwarf.range_lists()
        for unit in dwarf.iter_CUs():
            if not code:
                return
            for low, high in unit_ranges(unit, unit.get_top_DIE(), range_lists):
                code = {at for at in code if not low <= at < high}
    except Exception:  # noqa: BLE001 - the walk meets and reports the defect
        return
    disclose_undescribed_code(len(code))


def disclose_undescribed_code(count: int) -> None:
    """State that *count* exported functions have code no unit describes."""
    if count:
        record_vocabulary_gap(DEFINITIONS)
        record_debug_limitation(UNDESCRIBED_CODE.format(count=count))


@dataclass(frozen=True)
class _Exports:
    """What a library exports, for telling which reduced units matter."""

    #: Exported functions' addresses in order; ``None``: nothing rules a unit out.
    code: tuple[int, ...] | None

    @classmethod
    def of(cls, library: Path | None, described: set[str]) -> _Exports:
        if library is None:
            return cls(None)
        code = []
        try:
            with library.open("rb") as stream:
                elf = ELFFile(stream)  # type: ignore[no-untyped-call]
                for symbol in symbols_of(elf.get_section_by_name(".dynsym")):
                    kind = symbol["st_info"]["type"]
                    if symbol["st_shndx"] == "SHN_UNDEF" or not symbol["st_value"]:
                        continue
                    if kind in ("STT_FUNC", "STT_GNU_IFUNC", "STT_LOOS"):
                        code.append(symbol["st_value"])
                    elif kind == "STT_OBJECT" and not (
                        symbol.name.startswith("_ZT") or symbol.name in described
                    ):
                        return cls(None)
        except Exception:  # noqa: BLE001 - an unreadable table rules nothing out
            return cls(None)
        return cls(tuple(sorted(code)))

    def defined_in(self, dwarf: Any, unit: Any, top: Any) -> bool:
        if self.code is None:
            return True
        try:
            ranges = unit_ranges(unit, top, dwarf.range_lists())
        except Exception:  # noqa: BLE001 - its code may be exported
            return True
        code = self.code
        return any(bisect_left(code, lo) < bisect_left(code, hi) for lo, hi in ranges)
