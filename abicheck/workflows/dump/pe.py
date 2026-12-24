# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""PE primary extraction: the ``pe`` binary-format adapter's body.

Moved verbatim from ``service_dump_native_pe._dump_pe`` (lane B, stage B1b;
that module is deleted). :class:`abicheck.workflows.dump.formats.PeAdapter`
calls :func:`extract_pe`.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...dwarf_advanced import AdvancedDwarfMetadata
from ...dwarf_unified import parse_dwarf
from ...errors import SnapshotError, UnusableInputError, ValidationError
from ...extract.binary_identity import stamp_binary_identity
from ...extract.export_symbol_identity import msvc_export_function, msvc_export_variable
from ...extract.pe_dwarf import embeds_dwarf
from ...extract.surface_fact_producers import export_table_surface_facts
from ...model import AbiSnapshot, EnumType, Function, RecordType, Visibility
from ...model.dwarf_facts import AdvancedExtractionStatus
from ...model.pe_facts import PeSymbolType
from ..snapshot_factory import new_snapshot
from .image_dwarf import with_image_dwarf
from .scoped import try_header_scoped_dump

if TYPE_CHECKING:
    from ...compile_context import CompileContext
    from ...dwarf_advanced import AdvancedDwarfMetadata
    from ...dwarf_metadata import DwarfMetadata

_logger = logging.getLogger("abicheck.service")


def pe_pdb_debug_kwargs(
    path: Path, pdb_path: Path | None = None, *, presence_only: bool = False
) -> dict[str, Any]:
    """The ``dwarf``/``dwarf_advanced`` snapshot inputs a PE's PDB supplies.

    The one decision every PE builder makes (header-free and header-built alike):
    the PDB located for *path* (or the explicit *pdb_path*), or no debug info when
    none is found or it cannot be parsed. Under *presence_only* (symbols-only or
    presence-only requests) the presence fact is kept and the advanced type pass
    is not run, as ELF does.
    """
    meta, adv, _failure = extract_pdb_debug_outcome(path, pdb_path)
    if meta is None:
        return {}
    if presence_only:
        adv = AdvancedDwarfMetadata(
            has_dwarf=bool(meta.has_dwarf), extraction=AdvancedExtractionStatus.NOT_RUN
        )
    return {"dwarf": meta, "dwarf_advanced": adv}


def extract_pdb_debug(
    path: Path, pdb_path: Path | None
) -> tuple[DwarfMetadata | None, AdvancedDwarfMetadata | None]:
    """Locate and parse a PDB for *path*.

    Returns ``(dwarf_meta, dwarf_adv)`` or ``(None, None)`` when no PDB is found
    or parsing fails.  PDB extraction is best-effort and never fatal.
    """
    meta, adv, _failure = extract_pdb_debug_outcome(path, pdb_path)
    return meta, adv


def embedded_dwarf(
    path: Path,
) -> tuple[DwarfMetadata | None, AdvancedDwarfMetadata | None, str | None]:
    """The DWARF a MinGW toolchain keeps in *path* itself, as
    :func:`extract_pdb_debug_outcome` answers for a PDB."""
    if not embeds_dwarf(path):
        return None, None, None
    meta, adv = parse_dwarf(path)
    if adv.extraction is AdvancedExtractionStatus.FAILED:
        return None, None, f"dwarf: {path.name}: unreadable debug sections"
    return (meta, adv, None) if meta.has_dwarf else (None, None, None)


def extract_pdb_debug_outcome(
    path: Path, pdb_path: Path | None
) -> tuple[DwarfMetadata | None, AdvancedDwarfMetadata | None, str | None]:
    """:func:`extract_pdb_debug`, plus why a *located* PDB failed to parse.

    The third element is ``None`` when the PDB parsed or none was found (an
    absent optional input is not collected, never failed), and the lookup or
    parse error otherwise -- ADR-062 D15's whole-extractor failure of the
    ``debug`` section, which :func:`extract_pe` records instead of writing
    an empty present section.
    """
    from ...pdb_metadata import parse_pdb_debug_info
    from ...pdb_utils import locate_pdb

    try:
        pdb_file = locate_pdb(path, pdb_path_override=pdb_path, allow_network=False)
    except Exception as exc:  # noqa: BLE001
        # `locate_pdb` answers "no PDB" with `None`; raising means the lookup
        # itself failed, so whether a PDB exists is unknown. That is the same
        # whole-extractor failure as a parse error (ADR-062 D15), not an
        # absent optional input.
        _logger.warning("PDB lookup failed for %s: %s", path, exc)
        return None, None, f"pdb lookup: {path.name}: {exc}"
    if pdb_file is None:
        _logger.debug("No PDB file found for %s", path)
        return embedded_dwarf(path)
    try:
        meta, adv = parse_pdb_debug_info(pdb_file)
    except Exception as exc:  # noqa: BLE001
        _logger.warning("PDB parsing failed for %s: %s", path, exc)
        return None, None, f"pdb: {pdb_file.name}: {exc}"
    _logger.info("PDB debug info loaded from %s", pdb_file)
    return meta, adv, None


@with_image_dwarf
def extract_pe(
    path: Path,
    version: str,
    *,
    headers: list[Path] | None = None,
    includes: list[Path] | None = None,
    lang: str = "c++",
    lang_explicit: bool = False,
    pdb_path: Path | None = None,
    presence_only: bool = False,
    header_backend: str = "auto",
    compile: CompileContext | None = None,
    public_headers: list[Path] | None = None,
    public_header_dirs: list[Path] | None = None,
    include_labels: dict[Path, str] | None = None,
) -> AbiSnapshot:
    """Dump a PE binary (Windows DLL) to an ABI snapshot.

    When *headers* are supplied the ABI surface is scoped to declarations in
    those public headers (mirroring ``abidw --headers-dir``), binding each
    declaration to its export across mangling schemes (an MSVC DLL against an
    Itanium header parse). A header set that parses is always kept, bound or
    not. Only a failed header parse skips scoping (with a warning) and uses
    the full export table.
    """
    from ...extract.export_table_read import read_exports_or_fail
    from ...pe_metadata import parse_pe_metadata

    try:
        pe_meta = read_exports_or_fail(path, parse_pe_metadata)
    except ImportError as exc:
        raise SnapshotError(str(exc)) from exc
    except (RuntimeError, OSError, ValueError) as exc:
        raise UnusableInputError(f"Failed to parse PE '{path}': {exc}") from exc

    if not pe_meta.machine:
        raise UnusableInputError(
            f"Failed to extract PE metadata from '{path}'. "
            "The file may be corrupt or not a valid PE binary."
        )
    if not pe_meta.exports:
        raise ValidationError(
            f"PE file '{path}' has no exports (named or ordinal). "
            "Verify the file is a valid DLL."
        )

    dwarf_meta, dwarf_adv, pdb_failure = extract_pdb_debug_outcome(path, pdb_path)
    if presence_only and dwarf_meta is not None:
        # ELF's contract under symbols-only: presence kept, no type expansion.
        dwarf_adv = AdvancedDwarfMetadata(
            has_dwarf=bool(dwarf_meta.has_dwarf),
            extraction=AdvancedExtractionStatus.NOT_RUN,
        )

    scope_fallback: str | None = None
    if headers:
        scoped, scope_fallback = try_header_scoped_dump(
            "pe",
            path,
            headers,
            includes or [],
            version,
            lang,
            lang_explicit=lang_explicit,
            header_backend=header_backend,
            compile=compile,
            public_headers=public_headers,
            public_header_dirs=public_header_dirs,
            include_labels=include_labels,
        )
        if scoped is not None:
            # Preserve any PDB debug info alongside the header-scoped surface.
            if dwarf_meta is not None:
                scoped.declarations.debug_layout = dwarf_meta
                scoped.declarations.debug_advanced = dwarf_adv
            return scoped

    # The identity of each export is the PE one ``_dump_pe`` gives: MinGW's
    # Itanium ``_Z``/``__Z`` C++ names are C++ (not extern "C"), and i686
    # decoration is undone for the leaf name. Only the identity fields are
    # taken from it; this route keeps its own return type and visibility.
    is_x86_32 = pe_meta.machine == "IMAGE_FILE_MACHINE_I386"
    funcs = []
    variables = []
    for exp in pe_meta.exports:
        sym = exp.name or f"ordinal:{exp.ordinal}"
        if exp.sym_type == PeSymbolType.DATA:
            variables.append(
                msvc_export_variable(
                    sym, is_x86_32=is_x86_32, visibility=Visibility.PUBLIC
                )
            )
            continue
        identity = msvc_export_function(sym, is_x86_32=is_x86_32)
        funcs.append(
            Function(
                name=sym,
                mangled=sym,
                return_type="?",
                visibility=Visibility.PUBLIC,
                # An export-table entry: (c) confirmed, (a)/(b) never looked at
                # on this path -- see model/surface_facts.py.
                **export_table_surface_facts(),
                is_extern_c=identity.is_extern_c,
                entity_id=identity.entity_id,
            )
        )

    # ADR-024 Phase 1 (PDB provenance): when header scoping was requested but
    # the header parse failed (``header-backend-unavailable``), recover
    # declared types -- with their defining source header --
    # from PDB debug info, so public-header scoping still has a provenance
    # signal to classify against. Bounded so default PE diffs are unaffected.
    pdb_types: list[RecordType] = []
    pdb_enums: list[EnumType] = []
    pdb_ir = None
    if headers and dwarf_meta is not None:
        from ...pdb_model import model_types_from_dwarf_metadata, pdb_semantic_ir

        pdb_types, pdb_enums = model_types_from_dwarf_metadata(dwarf_meta)
        if pdb_types or pdb_enums:
            pdb_ir = pdb_semantic_ir(pdb_types, pdb_enums)

    snap = new_snapshot(
        library=path.name,
        version=version,
        functions=funcs,
        variables=variables,
        types=pdb_types,
        enums=pdb_enums,
        pe=pe_meta,
        dwarf=dwarf_meta,
        dwarf_advanced=dwarf_adv,
        platform="pe",
        scope_fallback=scope_fallback,
        semantic_ir=pdb_ir,
    )
    stamp_binary_identity(snap, path)  # the .pyi lookup starts from source_path
    _record_pdb_failure(snap, pdb_failure)
    return snap


def _record_pdb_failure(snap: AbiSnapshot, pdb_failure: str | None) -> None:
    """ADR-062 D15: a PDB that was there and whose extractor failed marks the
    ``debug`` section failed with the diagnostic, not present and empty. On this
    export-table path the section holds nothing but the PDB's facts. A
    header-scoped dump's ``debug`` section also holds the header parse's
    provenance, so it is not failed wholesale (known gap)."""
    if pdb_failure is None:
        return
    from ...storage.section_states import record_section_failure

    record_section_failure(snap, "debug", [pdb_failure])
