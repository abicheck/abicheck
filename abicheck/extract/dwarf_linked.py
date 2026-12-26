# SPDX-License-Identifier: Apache-2.0
"""One DWARF view over every place a producer may put a library's DWARF.

``.debug_info`` of the library is only one of them. ``-fdebug-types-section``
moves each class and enum into a type unit (``.debug_types`` in DWARF 4);
``-gsplit-dwarf`` leaves a skeleton behind and writes the real unit to a
``.dwo`` file, later packed into one ``.dwp``; ``dwz -m`` moves shared units to
a supplementary file. pyelftools reads the first place only, and a reader that
stops there sees a library with no types and calls it unchanged.

:func:`link_dwarf` joins them: all units become one contiguous stream, so
every DIE keeps a unique offset, ``DW_FORM_ref_addr`` crosses units, and each
reader keeps its ordinary ``iter_CUs`` walk. A split unit takes its skeleton's
place, and only the supplementary units the library imports are walked. Strings, addresses and
supplementary references are resolved while a DIE is parsed, against the
sections of the file its unit came from.

A library with none of these keeps pyelftools' own objects untouched. A part
that is named but not found, or whose id does not match, is reported in
:attr:`LinkedDwarf.lost`, never read as an empty surface.
"""

from __future__ import annotations

import io
import logging
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from elftools.construct.lib.container import Container
from elftools.dwarf.compileunit import CompileUnit
from elftools.dwarf.dwarfinfo import DebugSectionDescriptor, DWARFInfo
from elftools.dwarf.structs import DWARFStructs
from elftools.elf.elffile import ELFFile

from ..model.debug_vocabulary import DEFINITIONS
from .dwarf_address_base import AddressIndex, Table, install_address_bases, tops_bases
from .dwarf_companion_files import (
    build_id,
    in_roots,
    parse_debug_sup,
    split_sections,
    supplementary_id,
    text,
)
from .dwarf_linked_forms import (
    ADDRESS_INDEX_FORMS,
    ALT_REFERENCE_FORMS,
    ALT_STRING_FORMS,
    LINKED_FORM_PREFIX,
    LINKED_FORMS,
    STRING_INDEX_FORMS,
    FixedWidth,
    LinkedAbbrevs,
    ResolvedForm,
)
from .dwarf_sections import section_bytes
from .dwarf_units import (
    SECT_ABBREV,
    SECT_INFO,
    SECT_LINE,
    SECT_STR_OFFSETS,
    SECT_TYPES,
    TYPE_UNITS,
    UNIT_TYPE_NAMES,
    UT_COMPILE,
    UT_PARTIAL,
    UT_SKELETON,
    Contribution,
    UnitHeader,
    read_package_index,
    read_units,
)
from .extraction_limitations import record_debug_limitation, record_vocabulary_gap

log = logging.getLogger(__name__)

__all__ = ["LinkedDwarf", "link_dwarf"]

_GNU_DWO_NAME_ULEB = b"\xb0\x42"  # DW_AT_GNU_dwo_name (0x2130)
_DWO_NAMES = ("DW_AT_dwo_name", "DW_AT_GNU_dwo_name")
_ADDR_BASES = ("DW_AT_addr_base", "DW_AT_GNU_addr_base")

LOST_SPLIT = (
    "split DWARF: {lost} of {total} compilation units keep their types and "
    "declarations in .dwo/.dwp files that were not found or do not match this "
    "build, so changes in them are not assessed"
)
LOST_SUPPLEMENTARY = (
    "supplementary DWARF: the dwz file this library's debug info refers to was "
    "not found or does not match its build id, so its debug info is not assessed"
)


_Order = Literal["little", "big"]


def _string_table_header(table: bytes, base: int, order: _Order) -> int:
    """The size of the header of the DWARF 5 string offsets table at *base*.

    ``0`` where there is none: GCC 7 and 8 write the bare table of the DWARF 4
    extension into a DWARF 5 ``.dwo``. A header is a length that fits the
    section, the version and two bytes of padding.
    """
    wide = table[base : base + 4] == b"\xff" * 4
    at, width = (base + 4, 8) if wide else (base, 4)
    length = int.from_bytes(table[at : at + width], order)
    tag = table[at + width : at + width + 4]
    fits = 4 <= length <= len(table) - at - width
    if fits and tag == (5).to_bytes(2, order) + b"\0\0":
        return at + width + 4 - base
    return 0


@dataclass
class _Region:
    """The units of one section of one file, placed in the joined stream."""

    data: bytes
    info: Any
    strings: bytes
    str_offsets: bytes
    units: list[UnitHeader]
    #: Sections of a ``.dwo``/``.dwp``: string offsets have an implied base.
    split: bool = False
    base: int = 0
    package: list[tuple[int, Contribution]] = field(default_factory=list)
    abbrevs: dict[int, LinkedAbbrevs] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._by_offset = {unit.offset: unit for unit in self.units}

    def unit_at(self, joined: int) -> UnitHeader:
        unit = self._by_offset.get(joined - self.base)
        if unit is None:
            raise ValueError(f"no DWARF unit starts at {joined}")
        return unit

    def contribution(self, unit: UnitHeader) -> dict[int, int]:
        """The package offsets of *unit*'s sections; empty outside a package."""
        at = bisect_right([start for start, _ in self.package], unit.offset)
        return self.package[at - 1][1].offsets if at else {}

    def abbrev_offset(self, unit: UnitHeader) -> int:
        return unit.abbrev_offset + self.contribution(unit).get(SECT_ABBREV, 0)

    def string(self, offset: int) -> bytes:
        return _cstring(self.strings, offset)


def _cstring(data: bytes, offset: int) -> bytes:
    if not 0 <= offset < len(data):
        raise ValueError(f"string offset {offset} is outside its section")
    return data[offset : data.index(b"\0", offset)]


def _descriptor(data: bytes, name: str) -> Any:
    return DebugSectionDescriptor(
        stream=io.BytesIO(data), name=name, global_offset=0, size=len(data), address=0
    )


def _stream_bytes(section: Any) -> bytes:
    return b"" if section is None else bytes(section.stream.getvalue())


class LinkedDwarf:
    """The joined view; :attr:`main` is the ``DWARFInfo`` readers keep using."""

    def __init__(self, main: Any, path: Path | None) -> None:
        self.main = main
        self.path = path
        self.little = bool(main.config.little_endian)
        self.order: _Order = "little" if self.little else "big"
        self.lost: list[str] = []
        #: Every other file whose bytes the view depends on.
        self.companions: list[Path] = []
        self._regions: list[_Region] = []
        self._addresses = _stream_bytes(main.debug_addr_sec)
        self._signatures: dict[int, int] = {}
        # Split unit -> (its skeleton, the skeleton's address base).
        self._skeletons: dict[int, tuple[int, int]] = {}
        self._replacements: dict[int, int | None] = {}
        self._alt: _Region | None = None
        # Units that name types and strings of a missing file say nothing true.
        self._withheld = False
        self._order: list[int] | None = None
        self._unnamed: dict[int, Table] | None = None
        self._starts: list[int] = []

    # --- construction --------------------------------------------------------

    def build(self) -> bool:
        """Collect every region; ``False`` when the library is self-contained."""
        info = _stream_bytes(self.main.debug_info_sec)
        units = list(read_units(info, little_endian=self.little))
        types = _stream_bytes(self.main.debug_types_sec)
        gnu_split = _GNU_DWO_NAME_ULEB in _stream_bytes(self.main.debug_abbrev_sec)
        supplementary = self.main.gnu_debugaltlink_sec or self.main.debug_sup_sec
        ordinary = {UT_COMPILE, UT_PARTIAL}
        if (
            not types
            and not gnu_split
            and not supplementary
            and all(u.unit_type in ordinary for u in units)
        ):
            return False
        main = self._add(info, self.main, units)
        if types:
            self._add(
                types,
                self.main,
                list(read_units(types, little_endian=self.little, types_section=True)),
            )
        if supplementary:
            self._add_supplementary()
        self._add_split(main)
        self._install()
        return True

    def _add(
        self,
        data: bytes,
        info: Any,
        units: list[UnitHeader],
        *,
        strings: bytes | None = None,
        str_offsets: bytes | None = None,
        split: bool = False,
    ) -> _Region:
        last = self._regions[-1] if self._regions else None
        region = _Region(
            data,
            info,
            _stream_bytes(info.debug_str_sec) if strings is None else strings,
            _stream_bytes(info.debug_str_offsets_sec)
            if str_offsets is None
            else str_offsets,
            units,
            split,
            last.base + len(last.data) if last else 0,
        )
        self._regions.append(region)
        for unit in units:
            if unit.unit_type in TYPE_UNITS and unit.signature is not None:
                target = region.base + unit.offset + (unit.type_offset or 0)
                self._signatures.setdefault(unit.signature, target)
        return region

    def _satellite(self, sections: dict[str, bytes]) -> Any:
        """A ``DWARFInfo`` over another file's sections, sharing this unit space."""
        info = object.__new__(DWARFInfo)
        info.__dict__.update(self.main.__dict__)
        info.__dict__.pop("_type_units_by_sig", None)
        info._abbrevtable_cache = {}
        info._linetable_cache = {}
        for name in (
            "debug_abbrev",
            "debug_str",
            "debug_line",
            "debug_line_str",
            "debug_str_offsets",
        ):
            data = sections.get(name, b"")
            setattr(info, f"{name}_sec", _descriptor(data, name) if data else None)
        return info

    # --- split DWARF ---------------------------------------------------------

    def _add_split(self, main: _Region) -> None:
        wanted: dict[int, tuple[int, int]] = {}  # dwo id -> (skeleton, addr base)
        names: dict[int, list[Path]] = {}
        for unit in main.units:
            if unit.unit_type not in (UT_SKELETON, UT_COMPILE):
                continue
            if unit.version >= 5 and unit.unit_type != UT_SKELETON:
                continue
            top = self._top_attributes(main, unit)
            name = next((top[n] for n in _DWO_NAMES if n in top), None)
            if name is None:
                continue
            dwo_id = (
                unit.signature
                if unit.signature is not None
                else top.get("DW_AT_GNU_dwo_id")
            )
            if not isinstance(dwo_id, int):
                self._replacements[unit.offset] = None
                continue
            base = next((top[n] for n in _ADDR_BASES if n in top), 0)
            wanted[dwo_id] = (unit.offset, int(base))
            names[dwo_id] = self._dwo_candidates(name, top.get("DW_AT_comp_dir"))
            self._replacements[unit.offset] = None
        if not self._replacements:
            return
        self._link_packages(wanted)
        for dwo_id, paths in names.items():
            for path in paths:
                if dwo_id not in wanted:
                    break
                self._link_split_file(path, wanted)
        lost = sum(1 for split in self._replacements.values() if split is None)
        if lost:
            self.lost.append(
                LOST_SPLIT.format(lost=lost, total=len(self._replacements))
            )

    def _dwo_candidates(self, name: Any, comp_dir: Any) -> list[Path]:
        dwo = Path(text(name))
        found = [dwo] if dwo.is_absolute() else []
        if comp_dir is not None and not dwo.is_absolute():
            found.append(Path(text(comp_dir)) / dwo)
        if self.path is not None:
            home = self.path.parent
            found += [home / dwo, home / dwo.name]
        found += in_roots(*([] if dwo.is_absolute() else [dwo]), dwo.name)
        return list(dict.fromkeys(p for p in found if p.is_absolute() or self.path))

    def _link_packages(self, wanted: dict[int, tuple[int, int]]) -> None:
        if self.path is None:
            return
        named = [self.path, self.path.resolve()]
        bare = [p.with_suffix("") for p in named if p.suffix == ".debug"]
        packages = dict.fromkeys(p.parent / f"{p.name}.dwp" for p in named + bare)
        packages |= dict.fromkeys(in_roots(*(p.name for p in packages)))
        for path in packages:
            if wanted:
                self._link_split_file(path, wanted)

    def _link_split_file(self, path: Path, wanted: dict[int, tuple[int, int]]) -> None:
        """Join *path*'s split units when it holds at least one wanted dwo id."""
        try:
            if not path.is_file():
                return
            with open(path, "rb") as stream:
                sections = split_sections(ELFFile(stream))  # type: ignore[no-untyped-call]
            if not (sections["debug_info"] or sections["debug_types"]):
                return
            joined = self._join_split(sections, wanted)
        except Exception as exc:  # noqa: BLE001 - an unreadable file stays "lost"
            log.warning("split DWARF %s not used: %s", path, exc)
            return
        if joined:
            self.companions.append(path)
        else:
            log.warning("split DWARF %s belongs to another build; ignored", path)

    def _join_split(
        self, sections: dict[str, bytes], wanted: dict[int, tuple[int, int]]
    ) -> bool:
        satellite = self._satellite(sections)
        before = len(self._regions)
        cu_rows = read_package_index(sections["cu_index"], little_endian=self.little)
        tu_rows = read_package_index(sections["tu_index"], little_endian=self.little)
        matched = False
        for name, column in (("debug_info", SECT_INFO), ("debug_types", SECT_TYPES)):
            data = sections[name]
            if not data:
                continue
            units = list(
                read_units(
                    data,
                    little_endian=self.little,
                    types_section=name == "debug_types",
                )
            )
            region = self._add(
                data,
                satellite,
                units,
                strings=sections["debug_str"],
                str_offsets=sections["debug_str_offsets"],
                split=True,
            )
            region.package = sorted(
                (
                    (row.offsets[column], row)
                    for row in (*cu_rows, *tu_rows)
                    if column in row.offsets
                    and (name == "debug_types") == (column == SECT_TYPES)
                ),
                key=lambda pair: pair[0],
            )
            for unit in units:
                if unit.unit_type in TYPE_UNITS:
                    continue
                dwo_id = unit.signature
                if dwo_id is None:
                    dwo_id = self._top_attributes(region, unit).get("DW_AT_GNU_dwo_id")
                skeleton = wanted.pop(dwo_id, None) if dwo_id is not None else None
                if skeleton is not None:
                    matched = True
                    split = region.base + unit.offset
                    self._skeletons[split] = skeleton
                    self._replacements[skeleton[0]] = split
        if not matched:
            for region in self._regions[before:]:
                end = region.base + len(region.data)
                self._signatures = {
                    s: at
                    for s, at in self._signatures.items()
                    if not region.base <= at < end
                }
            del self._regions[before:]
        return matched

    # --- supplementary file --------------------------------------------------

    def _add_supplementary(self) -> None:
        name, digest_id = self._supplementary_link()
        candidates = [Path(name)] if Path(name).is_absolute() else []
        if self.path is not None:
            for home in dict.fromkeys((self.path.parent, self.path.resolve().parent)):
                candidates += [home / name, home / Path(name).name]
        candidates += in_roots(
            *([] if Path(name).is_absolute() else [name]), Path(name).name
        )
        if digest_id:
            digest = digest_id.hex()
            candidates += in_roots(
                Path(".build-id") / digest[:2] / f"{digest[2:]}.debug"
            )
            candidates.append(
                Path("/usr/lib/debug/.build-id") / digest[:2] / f"{digest[2:]}.debug"
            )
        for path in dict.fromkeys(candidates):
            try:
                if not path.is_file():
                    continue
                with open(path, "rb") as stream:
                    elf = ELFFile(stream)  # type: ignore[no-untyped-call]
                    if digest_id and digest_id not in (
                        build_id(elf),
                        supplementary_id(elf),
                    ):
                        log.warning("supplementary DWARF %s has another id", path)
                        continue
                    sections = {
                        n: section_bytes(elf, f".{n}")
                        for n in (
                            "debug_info",
                            "debug_abbrev",
                            "debug_str",
                            "debug_line",
                            "debug_line_str",
                            "debug_str_offsets",
                        )
                    }
                units = list(
                    read_units(sections["debug_info"], little_endian=self.little)
                )
            except Exception as exc:  # noqa: BLE001 - an unreadable file stays "lost"
                log.warning("supplementary DWARF %s not used: %s", path, exc)
                continue
            self._alt = self._add(
                sections["debug_info"], self._satellite(sections), units
            )
            self.companions.append(path)
            return
        self.lost.append(LOST_SUPPLEMENTARY)
        self._withheld = True

    def _supplementary_link(self) -> tuple[str, bytes]:
        data = _stream_bytes(self.main.gnu_debugaltlink_sec)
        if data:
            name, _, digest = data.partition(b"\0")
            return text(name), digest
        return parse_debug_sup(_stream_bytes(self.main.debug_sup_sec), self.order)

    # --- unit parsing --------------------------------------------------------

    def _structs(self, unit: UnitHeader) -> Any:
        """A private copy: pyelftools shares one instance per parameter set."""
        shared = DWARFStructs(
            little_endian=self.little,
            dwarf_format=64 if unit.offset_size == 8 else 32,
            address_size=unit.address_size,
            dwarf_version=unit.version,
        )
        structs = object.__new__(DWARFStructs)
        structs.__dict__.update(shared.__dict__)
        uleb = shared.Dwarf_dw_form["DW_FORM_udata"]
        # pyelftools reads DW_FORM_strx4 as eight bytes and knows no GNU index.
        forms: dict[str, Any] = {
            **shared.Dwarf_dw_form,
            "DW_FORM_strx3": FixedWidth(3, self.order),
            "DW_FORM_strx4": FixedWidth(4, self.order),
            "DW_FORM_addrx3": FixedWidth(3, self.order),
            "DW_FORM_addrx4": FixedWidth(4, self.order),
            "DW_FORM_ref_sup4": FixedWidth(4, self.order),
            "DW_FORM_ref_sup8": FixedWidth(8, self.order),
            "DW_FORM_GNU_str_index": uleb,
            "DW_FORM_GNU_addr_index": uleb,
        }
        structs.Dwarf_dw_form = forms
        return structs

    def _top_attributes(self, region: _Region, unit: UnitHeader) -> dict[str, Any]:
        """The top DIE's attributes, strings resolved, without building a unit."""
        forms = self._structs(unit).Dwarf_dw_form
        stream = io.BytesIO(region.data)
        stream.seek(unit.die_offset)
        table = region.info.get_abbrev_table(region.abbrev_offset(unit))
        code = forms["DW_FORM_udata"].parse_stream(stream)
        raw: dict[str, tuple[str, Any]] = {}
        for spec in table.get_abbrev(code)["attr_spec"]:
            value = (
                spec.value
                if spec.form == "DW_FORM_implicit_const"
                else forms[spec.form].parse_stream(stream)
            )
            raw[spec.name] = (spec.form, value)
        stated = raw.get("DW_AT_str_offsets_base")
        strings = self._string_resolver(region, unit, stated and stated[1])
        resolved: dict[str, Any] = {}
        for name, (form, value) in raw.items():
            if form in STRING_INDEX_FORMS:
                value = strings(value)
            elif form == "DW_FORM_strp":
                value = region.string(value)
            elif form == "DW_FORM_line_strp":
                value = _cstring(_stream_bytes(region.info.debug_line_str_sec), value)
            elif form in ALT_STRING_FORMS:
                value = self._alt.string(value) if self._alt else None
            elif form in ADDRESS_INDEX_FORMS:
                value = AddressIndex(value)
            resolved[name] = value
        return resolved

    def _string_resolver(
        self, region: _Region, unit: UnitHeader, stated: int | None
    ) -> Callable[[int], bytes]:
        width, table, order = unit.offset_size, region.str_offsets, self.order
        base = region.contribution(unit).get(SECT_STR_OFFSETS, 0)
        if stated is not None:
            base += int(stated)
        elif region.split and unit.version >= 5:
            base += _string_table_header(table, base, order)

        def resolve(index: int) -> bytes:
            at = base + index * width
            entry = table[at : at + width]
            if len(entry) != width:
                raise ValueError(f"string index {index} is outside .debug_str_offsets")
            return region.string(int.from_bytes(entry, order))  # type: ignore[arg-type]

        return resolve

    def _address_resolver(
        self, offset: int, unit: UnitHeader, top: dict[str, Any]
    ) -> Callable[[int], int]:
        skeleton = self._skeletons.get(offset)
        stated = next((int(top[n]) for n in _ADDR_BASES if n in top), None)
        if skeleton is not None:
            stated = skeleton[1]
        elif stated is None and unit.version < 5:
            stated = 0
        width = unit.address_size

        def resolve(index: int) -> int:
            if stated is None:
                entry = self._unnamed_base(offset).entry(self._addresses, index, width)
            else:
                at = stated + index * width
                entry = self._addresses[at : at + width]
            if len(entry) != width:
                raise ValueError(f"address index {index} is outside .debug_addr")
            return int.from_bytes(entry, self.order)  # type: ignore[arg-type]

        return resolve

    def _unnamed_base(self, offset: int) -> Table:
        if self._unnamed is None:
            region = self._regions[0]
            tops = (
                (region.base + u.offset, self._top_attributes(region, u))
                for u in region.units
                if u.version >= 5
            )
            self._unnamed = tops_bases(self._addresses, self.order, tops)
        if offset not in self._unnamed:
            raise ValueError(f"unit {offset} does not name its address table")
        return self._unnamed[offset]

    def _parse_unit(self, offset: int) -> Any:
        """The ``CompileUnit`` whose header is at joined *offset*."""
        region = self._region_at(offset)
        unit = region.unit_at(offset)
        structs = self._structs(unit)
        forms = structs.Dwarf_dw_form
        top = self._top_attributes(region, unit)
        strings = self._string_resolver(region, unit, top.get("DW_AT_str_offsets_base"))
        addresses = self._address_resolver(offset, unit, top)
        alt = self._alt
        for form in LINKED_FORMS:
            reader = forms.get(form)
            if reader is None:
                continue
            resolve: Callable[[int], Any]
            if form in STRING_INDEX_FORMS:
                resolve = strings
            elif form in ADDRESS_INDEX_FORMS:
                resolve = addresses
            elif form in ALT_STRING_FORMS:
                resolve = alt.string if alt else _lost_supplementary
            elif form in ALT_REFERENCE_FORMS:
                resolve = _rebase(alt.base) if alt else _lost_supplementary
            elif form == "DW_FORM_ref_addr":
                # DW_FORM_ref_addr is relative to its own file's .debug_info.
                resolve = _rebase(0 if region.info is self.main else region.base)
            else:
                resolve = _rebase(0)
            forms[LINKED_FORM_PREFIX + form] = ResolvedForm(reader, resolve)
        header = Container(
            unit_length=unit.unit_length,
            version=unit.version,
            unit_type=UNIT_TYPE_NAMES.get(unit.unit_type, unit.unit_type),
            debug_abbrev_offset=region.abbrev_offset(unit),
            address_size=unit.address_size,
        )
        cu = CompileUnit(
            header=header,
            dwarfinfo=region.info,
            structs=structs,
            cu_offset=offset,
            cu_die_offset=region.base + unit.die_offset,
        )
        table = region.abbrevs.get(header["debug_abbrev_offset"])
        if table is None:
            table = LinkedAbbrevs(
                region.info.get_abbrev_table(header["debug_abbrev_offset"])
            )
            region.abbrevs[header["debug_abbrev_offset"]] = table
        setattr(cu, "get_abbrev_table", lambda: table)  # noqa: B010 - per unit
        return cu

    def _region_at(self, offset: int) -> _Region:
        at = bisect_right([r.base for r in self._regions], offset)
        region = self._regions[at - 1] if at else None
        if region is None or offset >= region.base + len(region.data):
            raise ValueError(f"offset {offset} is outside every DWARF section")
        return region

    # --- installation --------------------------------------------------------

    def _install(self) -> None:
        joined = _descriptor(b"".join(r.data for r in self._regions), ".debug_info")
        self._starts = [r.base + u.offset for r in self._regions for u in r.units]
        main = self.main
        main._parse_CU_at_offset = self._parse_unit
        main.iter_CUs = self.iter_units
        main.get_CU_containing = self._unit_containing
        main.get_DIE_by_sig8 = self._die_by_signature
        stock_lines = main.line_program_for_CU
        main.line_program_for_CU = lambda cu: self._line_program(cu, main, stock_lines)
        for info in {id(r.info): r.info for r in self._regions}.values():
            info.debug_info_sec = joined
            info._abicheck_linked = self
            if info is main:
                continue
            for hook in ("iter_CUs", "get_CU_containing", "get_DIE_by_sig8"):
                setattr(info, hook, getattr(main, hook))
            info._cached_CU_at_offset = main._cached_CU_at_offset
            info.get_DIE_from_refaddr = main.get_DIE_from_refaddr
            stock = info.line_program_for_CU
            info.line_program_for_CU = lambda cu, i=info, s=stock: self._line_program(
                cu, i, s
            )

    def _unit_containing(self, refaddr: int) -> Any:
        at = bisect_right(self._starts, refaddr)
        if not at:
            raise ValueError(f"no DWARF unit contains {refaddr}")
        return self.main._cached_CU_at_offset(self._starts[at - 1])

    def _die_by_signature(self, signature: int) -> Any:
        offset = self._signatures.get(signature)
        if offset is None:
            raise KeyError(f"type signature {signature:016x} has no type unit")
        return self._unit_containing(offset).get_DIE_from_refaddr(offset)

    def _line_program(self, cu: Any, info: Any, stock: Callable[[Any], Any]) -> Any:
        """The line program naming *cu*'s files: a split unit's is its skeleton's."""
        skeleton = self._skeletons.get(cu.cu_offset)
        if skeleton is not None:
            owner = self.main._cached_CU_at_offset(skeleton[0])
            return self.main.line_program_for_CU(owner)
        region = self._region_at(cu.cu_offset)
        if not region.split:
            return stock(cu)
        attr = cu.get_top_DIE().attributes.get("DW_AT_stmt_list")
        if attr is None or info.debug_line_sec is None:
            return None
        unit = region.unit_at(cu.cu_offset)
        base = region.contribution(unit).get(SECT_LINE, 0)
        return info._parse_line_program_at_offset(attr.value + base, cu.structs)

    # --- iteration -----------------------------------------------------------

    def iter_units(self) -> Iterator[Any]:
        """The library's units: one per signature, split units for skeletons."""
        if self._withheld:
            return
        if self._order is not None:
            for offset in self._order:
                yield self.main._cached_CU_at_offset(offset)
            return
        order: list[int] = []
        for offset in self._own_units():
            order.append(offset)
            yield self.main._cached_CU_at_offset(offset)
        for offset in self._imported_units(order):
            order.append(offset)
            yield self.main._cached_CU_at_offset(offset)
        self._order = order

    def _own_units(self) -> Iterator[int]:
        for region in self._regions:
            if region is self._alt:
                continue
            for unit in region.units:
                offset = region.base + unit.offset
                if unit.unit_type in TYPE_UNITS:
                    # A linker keeps one copy per signature; a .dwo set does not.
                    kept = self._signatures.get(unit.signature or 0)
                    if kept == offset + (unit.type_offset or 0):
                        yield offset
                elif region.split:
                    continue  # yielded in its skeleton's place
                elif offset in self._replacements:
                    split = self._replacements[offset]
                    if split is not None:
                        yield split
                else:
                    yield offset

    def _imported_units(self, own: list[int]) -> Iterator[int]:
        """The supplementary units *own* reach through ``DW_TAG_imported_unit``."""
        if self._alt is None:
            return
        first, last = self._alt.base, self._alt.base + len(self._alt.data)
        pending, seen = list(own), set(own)
        while pending:
            unit = self.main._cached_CU_at_offset(pending.pop())
            for child in unit.get_top_DIE().iter_children():
                if child.tag != "DW_TAG_imported_unit":
                    continue
                attr = child.attributes.get("DW_AT_import")
                if attr is None or not attr.form.startswith(LINKED_FORM_PREFIX):
                    continue  # an import inside one file: walked with that file
                target = self._unit_containing(attr.value).cu_offset
                if first <= target < last and target not in seen:
                    seen.add(target)
                    pending.append(target)
                    yield target


def _rebase(base: int) -> Callable[[int], int]:
    return lambda value: value + base


def _lost_supplementary(value: int) -> Any:
    raise ValueError(f"supplementary DWARF is missing (offset {value})")


def link_dwarf(dwarf_info: Any, path: Path | None) -> Any:
    """Join *dwarf_info* with the units it keeps elsewhere; returns *dwarf_info*.

    The view is attached as ``_abicheck_linked`` when one was needed. Unit
    headers that cannot be read leave *dwarf_info* as it is: its own walk then
    meets the same defect and reports it.
    """
    link = LinkedDwarf(install_address_bases(dwarf_info), path)
    try:
        if link.build():
            log.debug("DWARF units of %s joined from %s", path, link.companions)
        for reason in link.lost:
            record_vocabulary_gap(DEFINITIONS)
            record_debug_limitation(reason)
    except Exception as exc:  # noqa: BLE001 - the ordinary walk reports the defect
        log.warning("DWARF units of %s not linked: %s", path, exc)
    return dwarf_info
