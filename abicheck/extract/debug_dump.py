# SPDX-License-Identifier: Apache-2.0
"""Debug-format resolution for the ELF dump path.

Split out of ``dumper.py`` (which sits at the file-size cap) to keep the
kernel-binary heuristic and the DWARF/BTF/CTF selection logic in one coherent
place. ``dumper`` re-imports both names, so ``abicheck.dumper._is_kernel_binary``
and ``abicheck.dumper._resolve_debug_metadata`` remain valid patch targets.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .parse_failures import debug_info_read_required, note_debug_info_read_failure

if TYPE_CHECKING:
    from ..dwarf_advanced import AdvancedDwarfMetadata
    from ..dwarf_metadata import DwarfMetadata
    from ..dwarf_unified import DwarfSession

log = logging.getLogger(__name__)


def _is_kernel_binary(path: Path) -> bool:
    """Heuristic: is this a kernel binary (vmlinux, *.ko, *.ko.xz, *.ko.zst)?"""
    name = path.name
    if name == "vmlinux":
        return True
    suffixes = path.suffixes  # e.g. ['.ko', '.xz']
    suffix_str = "".join(suffixes)
    if suffix_str in (".ko", ".ko.xz", ".ko.zst", ".ko.gz"):
        return True
    # Check for .modinfo section (kernel module indicator)
    try:
        from elftools.elf.elffile import ELFFile

        with open(path, "rb") as f:
            elf = ELFFile(f)  # type: ignore[no-untyped-call]
            return elf.get_section_by_name(".modinfo") is not None  # type: ignore[no-untyped-call]
    except Exception:  # noqa: BLE001
        return False


def _resolve_debug_metadata(
    so_path: Path,
    debug_format: str | None,
    *,
    _session_out: list[DwarfSession] | None = None,
    _format_out: list[str | None] | None = None,
    dwarf_source: Path | None = None,
) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]:
    """Resolve debug metadata using the specified or auto-detected format.

    Returns (dwarf_meta, dwarf_adv) — the same types as parse_dwarf().
    BTF/CTF data is converted to DwarfMetadata for checker compatibility.

    ``_session_out`` (internal): when a list is supplied and the resolved
    format is real DWARF, the still-open :class:`DwarfSession` is appended to
    it so a subsequent snapshot build can reuse the same open ``DWARFInfo``
    (F5b: avoid re-parsing every DIE). The caller must close it. BTF/CTF and
    no-debug paths leave the list untouched (session stays ``None``).

    ``_format_out`` (internal): when a list is supplied, the *actually
    resolved* format ("dwarf"/"btf"/"ctf"/``None`` for no debug info at all)
    is appended to it — distinct from the *requested* *debug_format*, which
    is ``None`` on the auto-detect path even when that path resolves to BTF
    (e.g. a kernel binary preferring BTF over its own embedded DWARF). A
    caller that needs to know whether real DWARF backs the result (e.g. to
    decide whether to open a second, direct DWARF walk) must consult this,
    not *debug_format* (Codex review): the two can disagree.

    ``dwarf_source`` (P1.1, ADR-021a): when a detached debug artifact was
    resolved for *so_path* (``--debug-root``/``--debuginfod``: a build-id-tree
    or path-mirror ``.debug`` file, distinct from ``so_path`` itself), this is
    that file's path — DWARF sections are read from it instead of *so_path*.
    BTF/CTF detection and the kernel-binary heuristic always use *so_path*
    itself (those formats are not split-debug-file candidates here). ``None``
    (the default) parses DWARF from *so_path*, unchanged from before.
    """
    from ..dwarf_advanced import AdvancedDwarfMetadata

    dwarf_path = dwarf_source or so_path

    def _resolved(fmt: str | None) -> None:
        if _format_out is not None:
            _format_out.append(fmt)

    if debug_format == "btf":
        from ..btf_metadata import has_btf_section, parse_btf_metadata

        btf = parse_btf_metadata(so_path)
        if not btf.has_btf:
            with debug_info_read_required(so_path):
                if has_btf_section(so_path):
                    note_debug_info_read_failure(".BTF is malformed")
            log.warning("BTF requested but no .BTF section in %s", so_path)
        _resolved("btf")
        return btf.to_dwarf_metadata(), AdvancedDwarfMetadata()

    if debug_format == "ctf":
        from ..ctf_metadata import parse_ctf_metadata

        ctf = parse_ctf_metadata(so_path)
        if not ctf.has_ctf:
            with debug_info_read_required(so_path):
                if ctf.failure:
                    note_debug_info_read_failure(f".ctf: {ctf.failure}")
            log.warning("CTF requested but no .ctf section in %s", so_path)
        _resolved("ctf")
        return ctf.to_dwarf_metadata(), AdvancedDwarfMetadata()

    if debug_format == "dwarf":
        from ..dwarf_unified import parse_dwarf

        _resolved("dwarf")
        with debug_info_read_required(dwarf_path):
            return _parse_dwarf_source(parse_dwarf, dwarf_path, so_path, _session_out)

    if debug_format is not None:
        raise ValueError(
            f"Invalid debug_format {debug_format!r}; expected 'dwarf', 'btf', or 'ctf'."
        )

    # Auto-detect: kernel binaries prefer BTF, userspace prefers DWARF
    from ..btf_metadata import has_btf_section, parse_btf_metadata
    from ..ctf_metadata import has_ctf_section, parse_ctf_metadata
    from ..dwarf_unified import parse_dwarf

    is_kernel = _is_kernel_binary(so_path)

    if is_kernel:
        # BTF > DWARF > CTF for kernel binaries
        if has_btf_section(so_path):
            btf = parse_btf_metadata(so_path)
            if btf.has_btf:
                log.info("Using BTF debug info from %s (kernel binary)", so_path)
                _resolved("btf")
                return btf.to_dwarf_metadata(), AdvancedDwarfMetadata()

    # DWARF > BTF > CTF for userspace (or kernel fallback)
    # Present-but-unreadable DWARF is an error, not "no debug info": falling
    # through to BTF/CTF or symbols-only would read the lost types as absent.
    with debug_info_read_required(dwarf_path):
        dwarf_meta, dwarf_adv = _parse_dwarf_source(
            parse_dwarf, dwarf_path, so_path, _session_out
        )
    if dwarf_meta.has_dwarf:
        _resolved("dwarf")
        return dwarf_meta, dwarf_adv

    # Fallback to BTF if DWARF not available
    if has_btf_section(so_path):
        btf = parse_btf_metadata(so_path)
        if btf.has_btf:
            log.info("No DWARF, falling back to BTF in %s", so_path)
            _resolved("btf")
            return btf.to_dwarf_metadata(), AdvancedDwarfMetadata()

    # Fallback to CTF
    if has_ctf_section(so_path):
        ctf = parse_ctf_metadata(so_path)
        if ctf.has_ctf:
            log.info("No DWARF/BTF, falling back to CTF in %s", so_path)
            _resolved("ctf")
            return ctf.to_dwarf_metadata(), AdvancedDwarfMetadata()

    # No debug info at all — return empty DWARF metadata
    _resolved(None)
    return dwarf_meta, dwarf_adv


def _is_macho64(path: Path) -> bool:
    """True iff *path* is a little-endian 64-bit Mach-O (MH_MAGIC_64)."""
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\xcf\xfa\xed\xfe"
    except OSError:
        return False


def _parse_dwarf_source(
    parse_dwarf: Any,
    dwarf_path: Path,
    so_path: Path,
    session_out: list[DwarfSession] | None,
) -> tuple[DwarfMetadata, AdvancedDwarfMetadata]:
    """``parse_dwarf(dwarf_path)``, recording a detached debug file it could
    not open at all.

    The readers record a failure only once they have located DWARF: a
    *so_path* that is not ELF is the export reader's to refuse. A detached
    debug file (``--debug-root``/``--debuginfod``) has no such reader, so a
    ``FAILED`` open of one is recorded here rather than falling back to a
    symbols-only dump of a binary whose debug info was requested and found.
    """
    from ..model.dwarf_facts import AdvancedExtractionStatus

    if dwarf_path != so_path and _is_macho64(dwarf_path):
        # A Mach-O library's explicit bundle (ADR-021): its UUID must match the
        # library, and a refused bundle is a reported read failure, not a drop.
        from ..dwarf_unified import parse_dwarf_from_macho_dsym

        return parse_dwarf_from_macho_dsym(
            so_path, dwarf_path, _session_out=session_out
        )

    result: tuple[DwarfMetadata, AdvancedDwarfMetadata] = parse_dwarf(
        dwarf_path, _session_out=session_out
    )
    if dwarf_path != so_path and result[1].extraction in (
        AdvancedExtractionStatus.FAILED,
        AdvancedExtractionStatus.NOT_RUN,
    ):
        note_debug_info_read_failure(f"detached debug file {dwarf_path} is unreadable")
    return result  # the reader's own result, unrepacked
