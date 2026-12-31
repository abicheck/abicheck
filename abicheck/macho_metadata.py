# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Mach-O metadata for macOS/iOS dynamic libraries (.dylib / .framework).

Uses ``macholib`` for parsing Mach-O headers, load commands, exported symbols,
and dependency information from Apple shared libraries. Supports both
single-arch and fat/universal binaries (preferred arch slice is analyzed).
"""

from __future__ import annotations

import logging
import os
import platform
import stat
import struct
from collections import Counter
from pathlib import Path
from typing import Any

from macholib.mach_o import (  # type: ignore[import-untyped]
    CPU_TYPE_NAMES,
    LC_BUILD_VERSION,
    LC_DYLD_INFO,
    LC_DYLD_INFO_ONLY,
    LC_ID_DYLIB,
    LC_LOAD_DYLIB,
    LC_LOAD_WEAK_DYLIB,
    LC_REEXPORT_DYLIB,
    LC_RPATH,
    LC_SEGMENT,
    LC_SEGMENT_64,
    LC_SYMTAB,
    LC_VERSION_MIN_MACOSX,
    MH_CIGAM_64,
    MH_MAGIC_64,
    N_EXT,
    N_PEXT,
    N_SECT,
    N_STAB,
    N_TYPE,
    N_UNDF,
    N_WEAK_DEF,
)
from macholib.MachO import MachO  # type: ignore[import-untyped]
from macholib.SymbolTable import SymbolTable  # type: ignore[import-untyped]

from .extract.macho_fixups import decode_chained_fixup_addresses, fixup_addresses
from .extract.macho_object_sizes import corroborate_object_sizes, derive_object_sizes
from .extract.parse_failures import note_export_read_failure

# Fact dataclasses live in the model package (ADR-061 Phase 5): this module
# parses into them and re-exports them so the historical
# ``from abicheck.macho_metadata import MachoExport`` spelling keeps resolving.
from .model.fact import sync_present_facts
from .model.macho_facts import (
    MachoExport as MachoExport,
    MachoMetadata as MachoMetadata,
    MachoSymbolType as MachoSymbolType,
)

log = logging.getLogger(__name__)

# macholib uses lowercase short names ("dylib"); we use the traditional MH_* form.
_FILETYPE_NAMES: dict[int, str] = {
    1: "MH_OBJECT",
    2: "MH_EXECUTE",
    3: "MH_FVMLIB",
    4: "MH_CORE",
    5: "MH_PRELOAD",
    6: "MH_DYLIB",
    7: "MH_DYLINKER",
    8: "MH_BUNDLE",
    9: "MH_DYLIB_STUB",
    10: "MH_DSYM",
    11: "MH_KEXT_BUNDLE",
}


def _version_str(packed: int) -> str:
    """Convert packed Mach-O version (xxxx.yy.zz) to string."""
    major = (packed >> 16) & 0xFFFF
    minor = (packed >> 8) & 0xFF
    patch = packed & 0xFF
    return f"{major}.{minor}.{patch}"


def _version_field_to_str(value: Any) -> str:
    """Decode macholib version field to dotted string.

    Handles either:
    - raw packed integer-like values, or
    - ``mach_version_helper`` objects that store packed value in ``_version``.
    """
    packed = getattr(value, "_version", None)
    if packed is not None:
        return _version_str(int(packed))
    return _version_str(int(value))


# CPU_SUBTYPE_ARM64E (2) selects the pointer-authenticating arm64e ABI — a
# distinct, non-interchangeable ABI from plain arm64 for dylibs. The high bits
# of cpusubtype are capability flags (e.g. versioned-ABI markers), masked off.
_CPU_TYPE_ARM64 = 0x0100000C
_CPU_SUBTYPE_ARM64E = 2
_CPU_SUBTYPE_MASK = 0x00FFFFFF


def _cpu_slice_name(cputype: int, cpusubtype: int) -> str:
    """Human-readable architecture name for a slice, arm64e-aware."""
    if (
        cputype == _CPU_TYPE_ARM64
        and (cpusubtype & _CPU_SUBTYPE_MASK) == _CPU_SUBTYPE_ARM64E
    ):
        return "ARM64E"
    return str(CPU_TYPE_NAMES.get(cputype, f"0x{cputype:x}"))


def _dylib_name_from_cmd(data: bytes) -> str:
    """Extract the library name string from dylib load command data.

    In macholib's command tuple ``(lc, cmd, data)``, *data* contains the
    raw bytes that follow the typed command struct — for dylib commands
    this is exactly the null-terminated library path.
    """
    if not data:
        return ""
    end = data.find(b"\x00")
    if end < 0:
        end = len(data)
    return data[:end].decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# dyld export trie (LC_DYLD_INFO / LC_DYLD_EXPORTS_TRIE)
# ---------------------------------------------------------------------------

# linkedit_data_command holding just the export trie (modern linkers emit this
# instead of LC_DYLD_INFO). Defined locally — older macholib lacks the name.
_LC_DYLD_EXPORTS_TRIE = 0x80000033

_EXPORT_SYMBOL_FLAGS_WEAK_DEFINITION = 0x04
_EXPORT_SYMBOL_FLAGS_REEXPORT = 0x08
_EXPORT_SYMBOL_FLAGS_STUB_AND_RESOLVER = 0x10

_TRIE_MAX_DEPTH = 128
_TRIE_MAX_NODES = 100_000
_TRIE_MAX_CHILDREN = 200_000
_TRIE_MAX_RESULTS = 50_000
_TRIE_MAX_SYMBOL_LENGTH = 4_096
_TRIE_MAX_SYMBOL_BYTES = 1_000_000


def _read_uleb128(data: bytes, off: int) -> tuple[int, int]:
    """Read a ULEB128 value; returns (value, next_offset)."""
    result = 0
    shift = 0
    while off < len(data):
        byte = data[off]
        off += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, off
        shift += 7
        if shift > 63:
            break
    raise ValueError("malformed ULEB128 in export trie")


def _walk_export_trie(data: bytes) -> list[tuple[str, int]]:
    """Walk a dyld export trie, returning ``(symbol_name, flags)`` pairs.

    The classic symbol table misses trie-only facts (weak-def, re-export,
    stub-and-resolver flags on modern binaries whose nlist entries are
    stripped), so exports recovered here complement `_parse_macho_symbols`.
    Malformed input raises ValueError (caught by the caller).
    """
    results: list[tuple[str, int]] = []
    visited: set[int] = set()
    child_entries = 0
    symbol_bytes = 0

    def visit(off: int, prefix: str, depth: int) -> None:
        nonlocal child_entries, symbol_bytes
        if off >= len(data):
            raise ValueError(f"export trie node offset {off} past the trie's end")
        if depth > _TRIE_MAX_DEPTH or off in visited:
            return
        if len(visited) >= _TRIE_MAX_NODES:
            raise ValueError("export trie node budget exceeded")
        visited.add(off)
        terminal_size, pos = _read_uleb128(data, off)
        if terminal_size > 0:
            if len(results) >= _TRIE_MAX_RESULTS:
                raise ValueError("export trie result budget exceeded")
            flags, _ = _read_uleb128(data, pos)
            results.append((prefix, flags))
        # The terminal payload occupies exactly terminal_size bytes after the
        # size field; the child list starts right past it.
        pos += terminal_size
        if pos >= len(data):
            # Every node ends in a child count; a node cut before it is a
            # truncated trie, not a leaf.
            raise ValueError("export trie node has no child count")
        child_count = data[pos]
        if child_entries + child_count > _TRIE_MAX_CHILDREN:
            raise ValueError("export trie child-entry budget exceeded")
        child_entries += child_count
        pos += 1
        for _ in range(child_count):
            end = data.find(b"\x00", pos)
            if end < 0:
                raise ValueError("export trie edge label is unterminated")
            edge_bytes = end - pos
            if len(prefix) + edge_bytes > _TRIE_MAX_SYMBOL_LENGTH:
                raise ValueError("export trie symbol-name budget exceeded")
            symbol_bytes += edge_bytes
            if symbol_bytes > _TRIE_MAX_SYMBOL_BYTES:
                raise ValueError("export trie symbol data budget exceeded")
            edge = data[pos:end].decode("utf-8", errors="replace")
            pos = end + 1
            child_off, pos = _read_uleb128(data, pos)
            visit(child_off, prefix + edge, depth + 1)

    visit(0, "", 0)
    return results


def _parse_export_trie(dylib_path: Path, header: Any, meta: MachoMetadata) -> None:
    """Make the dyld export trie *meta.exports* when the image has one.

    The trie is authoritative (see the body): exports the nlist carries but the
    trie does not list are dropped, trie-only exports are added, and the trie's
    weak and re-export flags replace the nlist's. An image with no trie keeps
    its nlist exports untouched.
    """
    export_off = export_size = 0
    for lc, cmd, _data in header.commands:
        if lc.cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
            export_off = int(getattr(cmd, "export_off", 0))
            export_size = int(getattr(cmd, "export_size", 0))
            break
        if lc.cmd == _LC_DYLD_EXPORTS_TRIE:
            export_off = int(getattr(cmd, "dataoff", 0))
            export_size = int(getattr(cmd, "datasize", 0))
            break
    if not export_off or not export_size:
        return
    if export_size > 64 * 1024 * 1024:
        # Refused, not read: an export table this parse skipped is unread.
        note_export_read_failure(
            f"Mach-O export trie of {export_size} bytes exceeds the 64 MiB read limit"
        )
        return
    try:
        with open(dylib_path, "rb") as f:
            f.seek(int(getattr(header, "offset", 0)) + export_off)
            trie = f.read(export_size)
        entries = _walk_export_trie(trie)
    except (OSError, ValueError) as exc:
        log.debug(
            "parse_macho_metadata: export trie unreadable for %s: %s", dylib_path, exc
        )
        note_export_read_failure(f"Mach-O export trie unreadable: {exc}")
        return

    # The trie is the image's export table, as dyld reads it: a name it does not
    # list is not exported, whatever its nlist says (a defined external the
    # linker kept local, or a stale nlist entry). So nlist-derived exports are
    # pruned to the trie's names, and the trie's own flags decide weak and
    # re-export. A name the nlist alone carries (stripped trie-less image) is
    # never reached here: this path runs only when a trie is present.
    trie_flags: dict[str, int] = {}
    for raw_name, flags in entries:
        name = raw_name[1:] if raw_name.startswith("_") else raw_name
        if name:
            trie_flags.setdefault(name, flags)

    if not trie_flags and meta.exports:
        # The nlist's exports are already filtered to defined, non-private
        # externals; a trie listing none of them was misread, not emptied.
        note_export_read_failure(
            f"Mach-O export trie lists no exports while the symbol table "
            f"defines {len(meta.exports)}"
        )
        return
    kept: dict[str, MachoExport] = {}
    for export in meta.exports:
        if export.name in trie_flags:
            kept.setdefault(export.name, export)
    for name, flags in trie_flags.items():
        is_weak = bool(flags & _EXPORT_SYMBOL_FLAGS_WEAK_DEFINITION)
        is_reexport = bool(flags & _EXPORT_SYMBOL_FLAGS_REEXPORT)
        sym_type = (
            MachoSymbolType.REEXPORT
            if is_reexport
            else MachoSymbolType.WEAK
            if is_weak
            else MachoSymbolType.EXPORTED
        )
        existing = kept.get(name)
        if existing is not None:
            existing.is_weak = is_weak
            existing.sym_type = sym_type
            continue
        kept[name] = MachoExport(name=name, sym_type=sym_type, is_weak=is_weak)
    meta.exports[:] = list(kept.values())


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_macho_metadata(dylib_path: Path) -> MachoMetadata:
    """Extract Mach-O export/import metadata from *dylib_path*.

    Uses ``macholib`` for parsing. For fat/universal binaries, selects the
    host-architecture slice (arm64 or x86_64); falls back to the first
    available slice.

    Returns an empty ``MachoMetadata`` on any parse error (logged as WARNING).
    """
    try:
        with open(dylib_path, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                log.warning("parse_macho_metadata: not a regular file: %s", dylib_path)
                note_export_read_failure(f"not a regular file: {dylib_path}")
                return MachoMetadata()

        return _parse(dylib_path)
    except (OSError, ValueError, KeyError, struct.error) as exc:
        log.warning("parse_macho_metadata: failed to parse %s: %s", dylib_path, exc)
        note_export_read_failure(f"Mach-O parse failed: {exc}")
        return MachoMetadata()


def _select_header(macho: MachO) -> Any:
    """Pick the best architecture header from a (possibly fat) MachO object.

    Prefers arm64 on Apple Silicon, x86_64 otherwise; falls back to first.
    Returns a ``MachOHeader`` instance or *None*.
    """
    if not macho.headers:
        return None
    if len(macho.headers) == 1:
        return macho.headers[0]

    # CPU type constants
    _CPU_TYPE_X86_64 = 0x01000007  # pylint: disable=invalid-name
    _CPU_TYPE_ARM64 = 0x0100000C  # pylint: disable=invalid-name

    preferred = (
        _CPU_TYPE_ARM64
        if platform.machine() in ("arm64", "aarch64")
        else _CPU_TYPE_X86_64
    )
    fallback_type = (
        _CPU_TYPE_X86_64 if preferred == _CPU_TYPE_ARM64 else _CPU_TYPE_ARM64
    )

    for hdr in macho.headers:
        if int(hdr.header.cputype) == preferred:
            return hdr
    for hdr in macho.headers:
        if int(hdr.header.cputype) == fallback_type:
            return hdr
    return macho.headers[0]


def _parse_macho_header_fields(macho: MachO, hdr: Any, meta: MachoMetadata) -> None:
    """Populate CPU/filetype/flags header fields from the selected Mach-O slice."""
    # Basic header info. Slice names are arm64e-aware: arm64 vs arm64e are
    # distinct, non-interchangeable ABIs (pointer authentication), so they
    # must not collapse into the same "ARM64" label.
    cputype = int(hdr.cputype)
    meta.cpu_type = _cpu_slice_name(cputype, int(getattr(hdr, "cpusubtype", 0)))
    # All architectures present (fat/universal binaries carry several). Used by
    # the arch-drift detector so adding a slice (single-arch → universal) is not
    # mistaken for an architecture change when the original slice still ships.
    meta.cpu_types = [
        _cpu_slice_name(int(h.header.cputype), int(getattr(h.header, "cpusubtype", 0)))
        for h in macho.headers
    ]
    filetype = int(hdr.filetype)
    meta.filetype = _FILETYPE_NAMES.get(filetype, f"0x{filetype:x}")
    meta.flags = int(hdr.flags)


def _parse_macho_load_commands(header: Any, meta: MachoMetadata) -> None:
    """Populate install name, versions, dependencies, and rpaths from load commands."""
    # Parse load commands. A successful parse captures the LC_RPATH surface
    # even when no such command exists ([] = "verified none"), keeping None
    # reserved for legacy snapshots where it was never looked at.
    rpaths: list[str] = []
    # A successful parse captures the weak-load surface even when there are no
    # such commands ([] = "verified none"); None stays reserved for legacy.
    meta.weak_dependent_libs = []
    for lc, cmd, data in header.commands:
        cmd_type = lc.cmd

        if cmd_type == LC_ID_DYLIB:
            meta.install_name = _dylib_name_from_cmd(data)
            meta.current_version = _version_field_to_str(cmd.current_version)
            meta.compat_version = _version_field_to_str(cmd.compatibility_version)

        elif cmd_type == LC_LOAD_DYLIB:
            name = _dylib_name_from_cmd(data)
            if name:
                meta.dependent_libs.append(name)

        elif cmd_type == LC_LOAD_WEAK_DYLIB:
            name = _dylib_name_from_cmd(data)
            if name:
                meta.weak_dependent_libs.append(name)

        elif cmd_type == LC_REEXPORT_DYLIB:
            name = _dylib_name_from_cmd(data)
            if name:
                meta.reexported_libs.append(name)

        elif cmd_type == LC_VERSION_MIN_MACOSX:
            meta.min_os_version = _version_str(int(cmd.version))  # p_uint32

        elif cmd_type == LC_BUILD_VERSION:
            meta.min_os_version = _version_str(int(cmd.minos))  # p_uint32

        elif cmd_type == LC_RPATH:
            path = _dylib_name_from_cmd(data)
            if path:
                rpaths.append(path)
    meta.rpaths = rpaths
    # Plain attribute assignment never re-runs __post_init__ (ADR-063
    # Phase 5 -- see elf_metadata.py's/pe_metadata.py's identical fix).
    sync_present_facts(meta, "rpaths")
    sync_present_facts(meta, "weak_dependent_libs")


def _section_extents(header: Any) -> dict[int, tuple[int, int]]:
    """1-based section ordinal → ``(address, size)`` from the segment commands."""
    extents: dict[int, tuple[int, int]] = {}
    ordinal = 1
    for lc, _cmd, data in header.commands:
        if lc.cmd in (LC_SEGMENT, LC_SEGMENT_64) and isinstance(data, list):
            for sect in data:
                extents[ordinal] = (int(sect.addr), int(sect.size))
                ordinal += 1
    return extents


def _defined_section_symbols(nlists: Any) -> list[tuple[int, int, str]]:
    """``(n_sect, n_value, name)`` for every defined symbol of an nlist table.

    Only ``N_SECT`` entries are symbols with an address; stab (debug) entries
    and undefined or absolute ones are skipped. The leading underscore is
    stripped as it is for exports, so names match across both reads.
    """
    out: list[tuple[int, int, str]] = []
    for nlist_entry, name_bytes in nlists:
        n_type = int(nlist_entry.n_type)
        # A stab (debugging) entry can carry N_TYPE bits equal to N_SECT
        # (N_BNSYM 0x2e, N_ENSYM 0x4e), so the stab bits are tested first.
        if n_type & N_STAB or (n_type & N_TYPE) != N_SECT:
            continue
        raw = name_bytes.decode("utf-8", errors="replace") if name_bytes else ""
        out.append(
            (int(nlist_entry.n_sect), int(nlist_entry.n_value), raw.removeprefix("_"))
        )
    return out


#: ``S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS`` (mach-o/loader.h).
_INSTRUCTIONS = 0x80000400


def _data_section_ordinals(header: Any) -> frozenset[int]:
    """The 1-based ordinals (``nlist.n_sect``) of sections that hold no code.

    A segment's name does not tell: constants live in ``__TEXT,__const`` and
    relocated ones, vtables among them, in ``__DATA_CONST``.
    """
    flags = [
        int(section.flags)
        for lc, _cmd, data in header.commands
        if lc.cmd in (LC_SEGMENT, LC_SEGMENT_64) and isinstance(data, list)
        for section in data
    ]
    return frozenset(
        ordinal for ordinal, value in enumerate(flags, 1) if not value & _INSTRUCTIONS
    )


def _parse(dylib_path: Path) -> MachoMetadata:
    """Parse Mach-O metadata using macholib."""
    macho = MachO(str(dylib_path))
    header = _select_header(macho)
    if header is None:
        note_export_read_failure("Mach-O: no architecture slice")
        return MachoMetadata()

    meta = MachoMetadata()
    _parse_macho_header_fields(macho, header.header, meta)
    _parse_macho_load_commands(header, meta)
    _note_tables_past_end(dylib_path, header)

    # Parse exported symbols via SymbolTable
    _parse_macho_symbols(
        macho, header, _data_section_ordinals(header), meta, dylib_path
    )

    # The dyld export trie, when present, is the export table (see
    # _parse_export_trie); without one the nlist's exports stand.
    _parse_export_trie(dylib_path, header, meta)

    # A dylib carries an export trie (LC_DYLD_INFO*/LC_DYLD_EXPORTS_TRIE) or,
    # from older toolchains, a symbol table (LC_SYMTAB). Neither present means
    # the export table was never located (a zeroed load-command area), not that
    # the library exports nothing.
    if meta.filetype == "MH_DYLIB" and not any(
        lc.cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY, _LC_DYLD_EXPORTS_TRIE, LC_SYMTAB)
        for lc, _cmd, _data in header.commands
    ):
        note_export_read_failure(
            "Mach-O: dylib has neither an export trie nor a symbol table"
        )

    return meta


def _export_table_ranges(header: Any) -> list[tuple[str, int, int]]:
    """``(what, offset, size)`` of every byte range the export read needs,
    relative to the slice: the nlist table, its string table, the export trie."""
    magic = getattr(header, "MH_MAGIC", MH_MAGIC_64)
    nlist_size = 16 if magic in (MH_MAGIC_64, MH_CIGAM_64) else 12
    ranges: list[tuple[str, int, int]] = []
    for lc, cmd, _data in header.commands:
        if lc.cmd == LC_SYMTAB:
            ranges.append(("symbol table", cmd.symoff, cmd.nsyms * nlist_size))
            ranges.append(("string table", cmd.stroff, cmd.strsize))
        elif lc.cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
            ranges.append(("export trie", cmd.export_off, cmd.export_size))
        elif lc.cmd == _LC_DYLD_EXPORTS_TRIE:
            ranges.append(("export trie", cmd.dataoff, cmd.datasize))
    return ranges


def _note_tables_past_end(dylib_path: Path, header: Any) -> None:
    """Record a failure for each export-read range that runs past the slice.

    macholib and the trie walk read a cut table as a shorter one: a string
    table cut mid-name yields fewer names, a cut trie fewer exports, and
    neither raises. A range the file does not hold is a truncated image, not
    a smaller export table (dyld refuses to map it).
    """
    ranges = _export_table_ranges(header)
    if not ranges:
        return
    start = int(getattr(header, "offset", 0))
    available = os.path.getsize(dylib_path) - start
    if getattr(header, "size", 0):
        available = min(available, int(header.size))
    for what, offset, size in ranges:
        if size and int(offset) + int(size) > available:
            note_export_read_failure(
                f"Mach-O {what} ends at byte {int(offset) + int(size)} of a "
                f"{available}-byte image (truncated)"
            )


_LC_DYLD_CHAINED_FIXUPS = 0x80000034


def _pointer_fixup_addresses(dylib_path: Path, header: Any) -> frozenset[int] | None:
    """Every rebased, bound or chained pointer slot of the slice, or ``None``.

    ``None`` means the fixups could not be decoded (an unknown pointer format,
    a truncated table). It is never "no fixups", so the caller must not treat
    it as one. An image with neither encoding has no pointer fixups at all.
    """
    start = int(getattr(header, "offset", 0))
    size = int(getattr(header, "size", 0)) or (os.path.getsize(dylib_path) - start)
    image = dylib_path.read_bytes()[start : start + size]
    segments: list[tuple[int, int, int]] = []  # (vmaddr, fileoff, filesize)
    extents: list[tuple[int, int]] = []  # (vmaddr, vmsize), for classic fixups
    in_memory = 0  # total vmsize: every fixup lies inside some segment
    text_base: int | None = None
    for lc, cmd, _data in header.commands:
        if lc.cmd not in (LC_SEGMENT, LC_SEGMENT_64):
            continue
        segments.append((int(cmd.vmaddr), int(cmd.fileoff), int(cmd.filesize)))
        extents.append((int(cmd.vmaddr), int(cmd.vmsize)))
        in_memory += int(cmd.vmsize)
        if text_base is None and bytes(cmd.segname).rstrip(b"\0") == b"__TEXT":
            text_base = int(cmd.vmaddr)
    chained = [
        cmd for lc, cmd, _data in header.commands if lc.cmd == _LC_DYLD_CHAINED_FIXUPS
    ]
    if chained:
        if not segments:
            return None
        base = text_base if text_base is not None else segments[0][0]
        cmd = chained[0]
        return decode_chained_fixup_addresses(
            image,
            int(cmd.dataoff),
            int(cmd.datasize),
            segments,
            base,
            limit=in_memory // 8,
        )
    dyld = [
        cmd
        for lc, cmd, _data in header.commands
        if lc.cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY)
    ]
    if not dyld:
        return frozenset()
    magic = getattr(header, "MH_MAGIC", MH_MAGIC_64)
    pointer_size = 8 if magic in (MH_MAGIC_64, MH_CIGAM_64) else 4
    cmd = dyld[0]
    return fixup_addresses(
        image,
        extents,
        pointer_size,
        rebase=(int(cmd.rebase_off), int(cmd.rebase_size)),
        binds=[
            (int(cmd.bind_off), int(cmd.bind_size)),
            (int(cmd.weak_bind_off), int(cmd.weak_bind_size)),
        ],
        limit=in_memory // pointer_size,
    )


def _data_groups(
    header: Any, defined: list[tuple[int, int, str]], exports: list[MachoExport]
) -> tuple[tuple[str, ...], ...]:
    """Relative address identity for unambiguous writable data definitions.

    Keep regular and zero-fill storage, excluding stubs, TLS descriptors,
    string pools and section-end labels. An export from the trie alone has
    no measured address here. The final trie filter runs after this pass.
    """
    sections = [
        (int(getattr(cmd, "initprot", 0)), section)
        for lc, cmd, data in header.commands
        if lc.cmd in (LC_SEGMENT, LC_SEGMENT_64) and isinstance(data, list)
        for section in data
    ]
    ranges = {
        index: (int(s.addr), int(s.addr) + int(s.size))
        for index, (prot, s) in enumerate(sections, 1)
        if prot & 2 and int(s.flags) & 0xFF in (0, 1)
    }
    names = {e.name for e in exports if e.is_data and e.name}
    counts = Counter(name for _, _, name in defined)
    groups: dict[int, list[str]] = {}
    for section, address, name in defined:
        if name in names and counts[name] == 1 and section in ranges:
            start, end = ranges[section]
            if start <= address < end:
                groups.setdefault(address, []).append(name)
    return tuple(sorted(tuple(sorted(group)) for group in groups.values()))


def _parse_macho_symbols(
    macho: MachO,
    header: Any,
    data_sections: frozenset[int],
    meta: MachoMetadata,
    dylib_path: Path,
) -> None:
    """Parse Mach-O symbol table and populate *meta.exports*."""
    try:
        symtab = SymbolTable(macho, header=header)
        # Object sizes need every defined symbol, locals included, because a
        # local label bounds the object before it (extract/macho_object_sizes).
        defined = _defined_section_symbols(symtab.nlists)
        fixups = _pointer_fixup_addresses(dylib_path, header)
        pointer_size = (
            8
            if getattr(header, "MH_MAGIC", MH_MAGIC_64)
            in (
                MH_MAGIC_64,
                MH_CIGAM_64,
            )
            else 4
        )
        sizes = corroborate_object_sizes(
            derive_object_sizes(defined, _section_extents(header)),
            {name: value for _sect, value, name in defined},
            fixups,
            pointer_size,
        )
        # Prefer the split external tables (available when LC_DYSYMTAB is
        # present): extdefsyms = external *defined* (exports), undefsyms =
        # external *undefined* (imports). Concatenate both so the import surface
        # is captured; fall back to nlists (all symbols) with manual filtering.
        extdef = getattr(symtab, "extdefsyms", None)
        undef = getattr(symtab, "undefsyms", None)
        if extdef is not None or undef is not None:
            symbols = list(extdef or []) + list(undef or [])
        else:
            symbols = symtab.nlists
        for nlist_entry, name_bytes in symbols:
            n_type = int(nlist_entry.n_type)
            n_desc = int(nlist_entry.n_desc)

            # Only external symbols; keep undefined ones as imports.
            if not (n_type & N_EXT):
                continue

            name = name_bytes.decode("utf-8", errors="replace") if name_bytes else ""
            # Strip leading underscore (Mach-O C symbol convention)
            if name.startswith("_"):
                name = name[1:]

            if (n_type & N_TYPE) == N_UNDF:
                # Undefined external symbol → an import (what this dylib requires).
                if name:
                    meta.imported_symbols.append(name)
                continue

            # A private extern (N_PEXT, set with N_EXT when the linker kept it
            # as an external) is linked into the image but not exported: the
            # dyld export trie never lists it, so it is not an export surface.
            # The same as ELF STV_HIDDEN/STV_INTERNAL (elf_symbol_classify).
            if n_type & N_PEXT:
                continue

            is_weak = bool(n_desc & N_WEAK_DEF)
            sym_type = MachoSymbolType.WEAK if is_weak else MachoSymbolType.EXPORTED
            is_data = int(nlist_entry.n_sect) in data_sections
            meta.exports.append(
                MachoExport(
                    name=name,
                    sym_type=sym_type,
                    is_weak=is_weak,
                    is_data=is_data,
                    size=sizes[name][0] if name in sizes else None,
                    size_bound_by=sizes[name][1] if name in sizes else None,
                )
            )
        meta.data_export_groups = _data_groups(header, defined, meta.exports) or None
        # Set after the whole export loop: a failure part-way leaves the flag
        # unset, so the layout gate refuses the snapshot (MachoMetadata.sizes_derived).
        # Only with decoded fixups: undecodable fixups keep no sizes, so the
        # derivation must not read as having run, and the layout gate refuses.
        if fixups is not None:
            meta.sizes_derived = True
    except Exception as exc:  # noqa: BLE001
        # SymbolTable may fail on binaries without LC_SYMTAB (stripped, .tbd stubs, etc.)
        log.debug(
            "parse_macho_metadata: SymbolTable failed for %s: %s", dylib_path, exc
        )
        # Expected without LC_SYMTAB (the export trie still carries the
        # exports); a symbol table that is present but unreadable is a failure.
        if any(lc.cmd == LC_SYMTAB for lc, _cmd, _data in header.commands):
            note_export_read_failure(f"Mach-O symbol table unreadable: {exc}")
