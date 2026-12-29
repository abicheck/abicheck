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

"""dwarf_unified.py — single-pass DWARF extraction.

Runs the basic (``dwarf_metadata``) and advanced (``dwarf_advanced``) per-CU
passes over one ELF open + one CU iteration.
Note: each module still performs its own DIE-tree walk per CU; a unified
DIE walker (further ~30-40% CPU gain) is a planned follow-up.

A :class:`DwarfSession` lets a *third* pass — ``dwarf_snapshot``'s snapshot
build — reuse the same open ``DWARFInfo`` instead of opening the ELF again.
pyelftools caches parsed DIEs, so that reuse turns the snapshot's full-tree
walk from a cold re-parse into cache hits (F5b, pvxs validation) with
byte-for-byte identical output. ``dumper._dump_elf`` opens one session, runs
the metadata passes, hands it to the snapshot build, then closes it.

Public API
----------
parse_dwarf(so_path) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]
    Single entry point used by dumper.dump().
open_dwarf_session(so_path) -> DwarfSession | None
    Open the ELF/DWARFInfo once for reuse across passes (caller closes).
parse_dwarf_from_session(session) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]
    Run the metadata passes over an already-open session.

Backward-compatible shim (used by existing callers / tests):
    parse_dwarf_metadata(so_path) -> DwarfMetadata

The two legacy modules (dwarf_metadata.py, dwarf_advanced.py) keep their
internal helpers unchanged and are re-exported here so no import sites
outside dumper.py need updating.
"""

# pylint: disable=invalid-name  # CU is the standard DWARF term (Compilation Unit)
from __future__ import annotations

import logging
import os
import stat
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .dwarf_advanced import (
    AdvancedDwarfMetadata,
    _normalize_arch,
    _process_cu_impl as _adv_process_cu,
)
from .dwarf_metadata import DwarfMetadata, _process_cu_impl as _meta_process_cu
from .dwarf_utils import dwarf_low_memory_mode, free_cu_die_cache, has_real_dwarf_info
from .extract.debug_section_presence import (
    note_orphaned_debug_sections,
    note_unit_past_section,
)
from .extract.dwarf_reduced_units import record_vocabulary
from .extract.dwarf_subtree_index import open_indexed_dwarf_info
from .extract.dwarf_sysv_entry_carrier import SysvEntryCarriers
from .extract.parse_failures import note_debug_info_read_failure
from .extract.pe_dwarf import read_pe_dwarf
from .extract.progress import timed
from .model.dwarf_facts import AdvancedExtractionStatus

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared DWARF session — one ELF open + one DWARFInfo, reusable across passes
# ---------------------------------------------------------------------------


@dataclass
class DwarfSession:
    """An open ELF file and its ``DWARFInfo``, shareable across parse passes.

    pyelftools caches parsed DIEs *inside* each ``CompileUnit`` (and caches the
    CU objects across ``iter_CUs()``), so a second full-tree walk over the same
    ``DWARFInfo`` is served from that cache instead of re-parsing every DIE.
    The three DWARF passes (basic metadata, advanced metadata, snapshot build)
    each walk every DIE, and when they open the file independently they build
    three *separate* ``DWARFInfo`` objects that share no cache — the redundant
    re-parse that F5b (pvxs validation) measured. Threading one session through
    all three collapses that to a single parse; the later passes hit the cache
    the first warmed, byte-for-byte identical output.

    The caller owns the lifetime: call :meth:`close` (or reuse it and close it)
    exactly once when done.
    """

    path: Path
    _file: BinaryIO
    elf: Any  # elftools.elf.elffile.ELFFile
    dwarf: Any  # elftools.dwarf.dwarfinfo.DWARFInfo
    arch: str

    def close(self) -> None:
        try:
            self._file.close()
        except OSError:
            pass


def open_dwarf_session(so_path: Path) -> DwarfSession | None:
    """Open *so_path* and return a :class:`DwarfSession`, or ``None``.

    Returns ``None`` (having released any handle) when the path is not a
    regular file, carries no real DWARF, or cannot be opened/parsed — the same
    conditions under which :func:`parse_dwarf` yields empty metadata. Never
    raises. The caller must :meth:`~DwarfSession.close` a non-``None`` result.
    """
    session, _status = _open_dwarf_session_with_status(so_path)
    return session


_MACHO64_LE_MAGIC = b"\xcf\xfa\xed\xfe"  # MH_MAGIC_64, little-endian
# Fat (universal) headers and the other Mach-O forms: not read by this reader.
_MACHO_OTHER_MAGICS = frozenset(
    {
        b"\xca\xfe\xba\xbe",  # FAT_MAGIC (big-endian)
        b"\xbe\xba\xfe\xca",  # FAT_CIGAM
        b"\xce\xfa\xed\xfe",  # MH_MAGIC (32-bit, little-endian)
        b"\xfe\xed\xfa\xce",  # MH_CIGAM (32-bit, big-endian)
        b"\xfe\xed\xfa\xcf",  # MH_CIGAM_64 (64-bit, big-endian)
    }
)
_CPU_X86_64 = 0x01000007
_CPU_ARM64 = 0x0100000C


def _adjacent_dsym_binary(so_path: Path) -> Path | None:
    """The DWARF file of the bundle beside *so_path* (ADR-021 step 5).

    ``<lib>.dSYM/Contents/Resources/DWARF/<lib>``, and for a framework
    ``Foo.framework/Foo`` the bundle is ``Foo.framework.dSYM``.
    """
    name = so_path.name
    candidates = [so_path.parent / f"{name}.dSYM" / "Contents/Resources/DWARF" / name]
    if so_path.parent.name.endswith(".framework"):
        fw = so_path.parent
        candidates.append(
            fw.parent / f"{fw.name}.dSYM" / "Contents/Resources/DWARF" / name
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _macho_arch(f: BinaryIO) -> str:
    f.seek(4)
    cputype = struct.unpack("<I", f.read(4))[0]
    f.seek(0)
    return {_CPU_X86_64: "x64", _CPU_ARM64: "aarch64"}.get(cputype, "unknown")


def _macho_session_from_bundle(
    so_path: Path, bundle: Path, f: BinaryIO
) -> tuple[DwarfSession | None, str | None]:
    """A session over *bundle*'s DWARF for the library *so_path*, or the refusal.

    The bundle must carry the library's UUID; a missing, fat, malformed or
    mismatched bundle returns ``(None, reason)``. *f* is the library's open
    handle, owned by the returned session.
    """
    from .extract.macho_dsym import DsymDwarf, macho_uuid, read_dsym_dwarf

    if f.seek(0) or f.read(4) != _MACHO64_LE_MAGIC:
        return (
            None,
            "library is not a thin little-endian 64-bit Mach-O (fat and 32-bit slices are not read)",
        )
    f.seek(0)
    got = read_dsym_dwarf(bundle, dylib_uuid=macho_uuid(so_path))
    if not isinstance(got, DsymDwarf):
        return None, got.reason
    session = DwarfSession(
        path=Path(so_path),
        _file=f,
        elf=None,
        dwarf=got.dwarf,
        arch=_macho_arch(f),
    )
    return session, None


def _macho_dsym_session(
    so_path: Path, f: BinaryIO
) -> tuple[DwarfSession | None, AdvancedExtractionStatus]:
    """DWARF of a Mach-O library from the bundle beside it (ADR-021 step 5).

    No bundle, or a bundle that is refused, yields no session with status
    ``NOT_RUN``: nothing was read, which is absent evidence. A refused bundle
    is logged with its reason; the explicit path reports it as a failure.
    """
    bundle = _adjacent_dsym_binary(so_path)
    if bundle is None:
        log.debug("parse_dwarf: no dSYM bundle beside %s", so_path)
        return None, AdvancedExtractionStatus.NOT_RUN
    session, reason = _macho_session_from_bundle(so_path, bundle, f)
    if session is None:
        # A bundle beside the library that does not belong to it is a stale or
        # wrong dSYM the user may believe is in use: say so in the dump instead
        # of ignoring it. Nothing was read, so the status stays NOT_RUN.
        # An optional input the user did not name must not break the dump: the
        # refusal is a non-fatal limitation in the snapshot's provenance.
        log.warning("parse_dwarf: adjacent dSYM %s not used: %s", bundle, reason)
        from .extract.extraction_limitations import record_extraction_limitation

        record_extraction_limitation(f"adjacent dSYM {bundle} ignored: {reason}")
        return None, AdvancedExtractionStatus.NOT_RUN
    return session, AdvancedExtractionStatus.COMPLETED


def open_dsym_session(so_path: Path, dsym: Path | None) -> DwarfSession | None:
    """The DWARF of Mach-O *so_path* from *dsym*, or from the bundle beside it."""
    if dsym is None:
        return open_dwarf_session(so_path)
    f = open(so_path, "rb")  # noqa: SIM115 - owned by the session
    session, _reason = _macho_session_from_bundle(so_path, dsym, f)
    if session is None:
        f.close()
    return session


def parse_dwarf_from_macho_dsym(
    so_path: Path,
    dsym: Path,
    *,
    _session_out: list[DwarfSession] | None = None,
) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]:
    """DWARF of Mach-O *so_path* from the explicitly named bundle *dsym*.

    The explicit input (``--debug-root`` / ``dwarf_source``) is the user's
    statement that this bundle holds the library's DWARF, so a bundle that is
    refused is a recorded read failure, never a silent empty surface. Same
    contract as :func:`parse_dwarf`: never raises; ``_session_out`` hands the
    open session to the caller.
    """
    try:
        f = open(so_path, "rb")  # noqa: SIM115 - owned by the session below
    except OSError as exc:
        note_debug_info_read_failure(f"library {so_path} unreadable: {exc}")
        return DwarfMetadata(), AdvancedDwarfMetadata(
            extraction=AdvancedExtractionStatus.FAILED
        )
    session, reason = _macho_session_from_bundle(so_path, dsym, f)
    if session is None:
        f.close()
        note_debug_info_read_failure(
            f"explicit dSYM {dsym} for {so_path} is not used: {reason}"
        )
        return DwarfMetadata(), AdvancedDwarfMetadata(
            extraction=AdvancedExtractionStatus.FAILED
        )
    try:
        meta, adv = parse_dwarf_from_session(session)
    except Exception as exc:  # noqa: BLE001 - mirror parse_dwarf's guard
        log.warning("parse_dwarf: failed to parse CUs in %s: %s", dsym, exc)
        note_debug_info_read_failure(f"DWARF compilation units unreadable: {exc!r}")
        session.close()
        return DwarfMetadata(), AdvancedDwarfMetadata(
            extraction=AdvancedExtractionStatus.FAILED
        )
    if _session_out is not None:
        _session_out.append(session)
    else:
        session.close()
    return meta, adv


def _open_dwarf_session_with_status(
    so_path: Path,
) -> tuple[DwarfSession | None, AdvancedExtractionStatus]:
    """:func:`open_dwarf_session`, plus what the attempt established.

    The status says why a ``None`` session came back: ``FAILED`` when the file
    could not be opened or parsed, ``NOT_RUN`` when it is not a regular file
    (nothing was read), ``COMPLETED`` when the ELF was read and carries no DWARF.
    With a session, the status is ``COMPLETED``.
    """
    try:
        f = open(so_path, "rb")
    except OSError as exc:
        log.warning("parse_dwarf: failed to open/parse %s: %s", so_path, exc)
        return None, AdvancedExtractionStatus.FAILED
    located = False  # a failure before DWARF is found is the ELF reader's
    try:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            log.warning("parse_dwarf: not a regular file: %s", so_path)
            f.close()
            return None, AdvancedExtractionStatus.NOT_RUN

        f.seek(0)
        magic = f.read(4)
        f.seek(0)
        if magic == _MACHO64_LE_MAGIC:
            return _macho_dsym_session(so_path, f)
        if magic in _MACHO_OTHER_MAGICS:
            # Fat (universal) or 32-bit / big-endian Mach-O: not read yet. Absent
            # with a reason, never an ELF parse error.
            log.warning(
                "parse_dwarf: %s is a fat or non-64-bit little-endian Mach-O; "
                "its DWARF is not read (no slice selection yet)",
                so_path,
            )
            f.close()
            return None, AdvancedExtractionStatus.NOT_RUN

        if magic[:2] == b"MZ":
            located = True
            found = read_pe_dwarf(Path(so_path))
            if found is None:
                f.close()
                return None, AdvancedExtractionStatus.COMPLETED
            dwarf, arch = found
            return (
                DwarfSession(Path(so_path), f, elf=None, dwarf=dwarf, arch=arch),
                AdvancedExtractionStatus.COMPLETED,
            )

        elf = ELFFile(f)  # type: ignore[no-untyped-call]

        if not has_real_dwarf_info(elf):
            log.debug("parse_dwarf: no DWARF info in %s", so_path)
            note_orphaned_debug_sections(elf)
            f.close()
            return None, AdvancedExtractionStatus.COMPLETED

        located = True
        dwarf = open_indexed_dwarf_info(elf)
        session = DwarfSession(
            path=Path(so_path),
            _file=f,
            elf=elf,
            dwarf=dwarf,
            arch=_normalize_arch(elf),
        )
        return session, AdvancedExtractionStatus.COMPLETED
    except Exception as exc:  # noqa: BLE001 - never raise; always release the handle
        # pyelftools can raise beyond (ELFError, OSError, ValueError) on corrupt
        # DWARF (struct.error, KeyError, …). The legacy parse_dwarf used a
        # ``with open()`` block that closed on *any* exception; match that here
        # so the "never raises" contract holds and no descriptor leaks.
        log.warning("parse_dwarf: failed to open/parse %s: %s", so_path, exc)
        if located:
            note_debug_info_read_failure(f"DWARF open failed: {exc!r}")
        f.close()
        return None, AdvancedExtractionStatus.FAILED


def parse_dwarf_from_session(
    session: DwarfSession,
) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]:
    """Run the basic + advanced metadata passes over an open *session*.

    Behaviourally identical to the DWARF branch of :func:`parse_dwarf`; split
    out so the snapshot build can reuse the same session (and its warm DIE
    cache) instead of opening the ELF a second time.

    On a large binary (``dwarf_low_memory_mode`` -- see ``dwarf_utils.py``),
    each CU's DIE cache is freed as soon as this pass finishes with it,
    trading that reuse for bounded peak memory: a later pass over the same
    session (the snapshot build, the layout backfill) simply re-parses the
    CU's DIEs from the stream on its own first touch, rather than finding
    the whole binary's DIE tree still resident from this one. Output is
    unaffected either way -- see ``free_cu_die_cache``'s docstring.
    """
    meta = DwarfMetadata(has_dwarf=True, odr_conflicts_observed=True)
    adv = AdvancedDwarfMetadata(
        has_dwarf=True, extraction=AdvancedExtractionStatus.COMPLETED
    )
    adv.target_arch = session.arch
    low_memory = dwarf_low_memory_mode(session.dwarf)
    elf = session.elf
    entry_carriers = (
        SysvEntryCarriers(elf, session.dwarf)
        if elf is not None
        and elf["e_machine"] == "EM_X86_64"
        and elf.elfclass == 64
        and elf["e_type"] == "ET_DYN"
        and elf["e_ident"]["EI_OSABI"] in {"ELFOSABI_SYSV", "ELFOSABI_LINUX"}
        else None
    )

    # Per-binary type-resolution cache: (cu_offset, die_offset) → (type_name, byte_size).
    # DIE offsets are only unique within one ELF file — do not share across binaries.
    type_cache: dict[tuple[int, int], tuple[str, int | None]] = {}

    for CU in session.dwarf.iter_CUs():
        note_unit_past_section(CU, session.dwarf)
        try:
            record_vocabulary(CU)
            _meta_process_cu(CU, meta, type_cache)
        except Exception as exc:  # noqa: BLE001
            log.warning("parse_dwarf: meta CU skipped in %s: %s", session.path, exc)
            note_debug_info_read_failure(f"CU at {CU.cu_offset} unreadable: {exc!r}")
        try:
            _adv_process_cu(CU, adv)
        except (ELFError, OSError, ValueError, KeyError) as exc:
            log.warning("parse_dwarf: adv CU skipped in %s: %s", session.path, exc)
            note_debug_info_read_failure(f"CU at {CU.cu_offset} unreadable: {exc!r}")
        if entry_carriers is not None:
            try:
                entry_carriers.collect(CU, adv.sysv_entry_carriers)
            except (ELFError, OSError, ValueError, KeyError) as exc:
                log.debug(
                    "parse_dwarf: entry locations skipped in %s: %s", session.path, exc
                )
        if low_memory:
            free_cu_die_cache(CU)

    return meta, adv


# ---------------------------------------------------------------------------
# Unified single-pass entry point
# ---------------------------------------------------------------------------


@timed("DWARF debug info")
def parse_dwarf(
    so_path: Path,
    *,
    _session_out: list[DwarfSession] | None = None,
) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]:
    """Open *so_path* once and extract both DwarfMetadata and AdvancedDwarfMetadata.

    Returns (DwarfMetadata(), AdvancedDwarfMetadata()) on any error.
    Never raises.

    ``_session_out`` (internal): when a list is supplied and real DWARF is
    present, the still-open :class:`DwarfSession` is appended to it for the
    caller to reuse (e.g. the DWARF snapshot build) and then close. When it is
    ``None`` (the default, and every external caller) the session is closed
    before returning, so behaviour is unchanged.
    """
    session, status = _open_dwarf_session_with_status(so_path)
    if session is None:
        return DwarfMetadata(), AdvancedDwarfMetadata(extraction=status)

    try:
        meta, adv = parse_dwarf_from_session(session)
    except Exception as exc:  # noqa: BLE001 - never raise; mirror the legacy top-level guard
        # parse_dwarf_from_session guards each CU, but iter_CUs() itself can
        # raise on malformed/truncated CU headers before the per-CU try runs.
        # Close the session and fall back to empty metadata (the caller then
        # degrades to symbol-only) rather than leaking the handle / aborting.
        log.warning("parse_dwarf: failed to parse CUs in %s: %s", so_path, exc)
        note_debug_info_read_failure(f"DWARF compilation units unreadable: {exc!r}")
        session.close()
        return DwarfMetadata(), AdvancedDwarfMetadata(
            extraction=AdvancedExtractionStatus.FAILED
        )

    if _session_out is not None:
        _session_out.append(session)
    else:
        session.close()
    return meta, adv


# ---------------------------------------------------------------------------
# Backward-compatible shims
# ---------------------------------------------------------------------------


def parse_dwarf_metadata(so_path: Path) -> DwarfMetadata:
    """Thin shim — delegates to parse_dwarf() and returns only DwarfMetadata.

    .. note::
        If you also need ``AdvancedDwarfMetadata``, call ``parse_dwarf()``
        directly to avoid opening the file twice.
    """
    meta, _ = parse_dwarf(so_path)
    return meta
