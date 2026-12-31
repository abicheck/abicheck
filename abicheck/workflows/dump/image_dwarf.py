# SPDX-License-Identifier: Apache-2.0
"""Declarations from the DWARF of a Mach-O or PE library dumped without headers.

ELF's DWARF lane, for the other two formats: the exports DWARF describes get
their signatures and types from it, and every other export keeps its
export-table record.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ...dwarf_snapshot import extract_dwarf_declarations
from ...dwarf_unified import DwarfSession, open_dsym_session, open_dwarf_session
from ...extract.binary_format import with_extraction_limitations
from ...extract.dwarf_declaration_signatures import (
    capture_dwarf_function_signatures,
    capture_dwarf_variable_signatures,
    capture_signature_typedefs,
)
from ...extract.dwarf_export_gaps import undescribed_export_records
from ...extract.dwarf_reduced_units import disclose_undescribed_code
from ...extract.dwarf_variable_alignment import build_packing_scoped
from ...extract.macho_debug import named_dsym
from ...extract.parse_failures import debug_info_read_required
from ...model import AbiSnapshot, Function, Variable, Visibility
from ...model.dwarf_facts import advanced_facts_collected
from ...model.elf_facts import ElfMetadata, ElfSymbol, SymbolType
from ...model.pe_facts import PeSymbolType
from ..dwarf_snapshot_assembly import state_limitations

#: MinGW exports a thread-local variable as its control object.
_EMULATED_TLS = "__emutls_v."

__all__ = ["with_image_dwarf"]


def with_image_dwarf(builder: Callable[..., AbiSnapshot]) -> Callable[..., AbiSnapshot]:
    """*builder* of a Mach-O or PE snapshot, which records what it could not
    read and describes a header-less library from its DWARF."""

    @functools.wraps(builder)
    def build(path: Path, *args: Any, **kwargs: Any) -> AbiSnapshot:
        snap = builder(path, *args, **kwargs)
        # A PE export does not carry object sizes. Keep the independent
        # definition inventory beside C headers, including extern arrays.
        need_definitions = snap.pe is not None and snap.language_profile == "c"
        if (not snap.from_headers or need_definitions) and advanced_facts_collected(
            snap.declarations.debug_advanced
        ):
            _describe(snap, path, kwargs.get("debug_info_path"))
        return snap

    return build_packing_scoped(with_extraction_limitations(build))


def _describe(snap: AbiSnapshot, path: Path, dsym: Path | None) -> None:
    if snap.macho is not None:
        _adopt(
            snap,
            path,
            open_dsym_session(path, dsym or named_dsym(path)),
            {e.name: (e.name, e.is_data) for e in snap.macho.exports if e.name},
            prefixed=True,
        )
    elif snap.pe is not None:
        _adopt(
            snap,
            path,
            open_dwarf_session(path),
            {
                (e.decoded_name or e.name).removeprefix(_EMULATED_TLS): (
                    e.name,
                    e.sym_type == PeSymbolType.DATA,
                )
                for e in snap.pe.exports
                if e.name and not e.forwarder
            },
            prefixed=snap.pe.machine == "IMAGE_FILE_MACHINE_I386",
        )


def _adopt(
    snap: AbiSnapshot,
    path: Path,
    session: DwarfSession | None,
    exports: Mapping[str, tuple[str, bool]],
    *,
    prefixed: bool,
) -> None:
    """Describe *snap*'s *exports* from *session*'s DWARF; closes *session*.

    *exports* maps the name DWARF gives an export to the name the image exports
    it under and whether it is data. *prefixed*: the target puts ``_`` before
    every C symbol, which DWARF keeps in a name set by an ``asm`` label only.
    """
    if session is None:
        return
    # A vtable's slots are read from ELF relocations only, so its symbol must
    # not stand for having looked at them.
    labels = {
        f"_{name}": where
        for name, where in exports.items()
        if prefixed and f"_{name}" not in exports and not name.startswith("_Z")
    }
    seen = ElfMetadata(
        symbols=[
            ElfSymbol(name, sym_type=SymbolType.OBJECT if data else SymbolType.FUNC)
            for name, (_export, data) in (*exports.items(), *labels.items())
            if not name.startswith("_ZTV")
        ]
    )
    try:
        with debug_info_read_required(path):
            found = extract_dwarf_declarations(
                path, seen, session=session, defined_variables_only=snap.from_headers
            )
    finally:
        session.close()
    store = snap.declarations
    decls: list[Function | Variable] = [*found.functions, *found.variables]
    named = {decl.mangled for decl in decls}
    for decl in decls:
        name = decl.mangled
        if name in labels:
            if name[1:] not in named:
                decl.mangled = labels[name][0]
            else:  # a C name of its own, which the image does not export
                decl.visibility = Visibility.HIDDEN
        elif name in exports:
            decl.mangled = exports[name][0]
    if snap.from_headers:
        if store.debug_layout is not None:
            store.debug_layout.variable_signatures = capture_dwarf_variable_signatures(
                found.variables
            )
            store.debug_layout.function_signatures = capture_dwarf_function_signatures(
                found.functions
            )
        return
    described = {decl.mangled for decl in decls}
    unsaid, _ = undescribed_export_records(
        found.functions, [], [fn.mangled for fn in store.functions], []
    )
    disclose_undescribed_code(len(unsaid))
    if not described & {name for name, _data in exports.values()}:
        return  # only the runtime linked into the image was built with -g
    store.functions = found.functions + [
        fn for fn in store.functions if fn.mangled not in described
    ]
    store.variables = found.variables + [
        var for var in store.variables if var.mangled not in described
    ]
    store.types, store.enums = found.types, found.enums
    store.typedefs = found.typedefs
    store.typedef_entity_ids = found.typedef_entity_ids
    snap.elf_only_mode = False
    snap.typedef_abi_facts = found.typedef_abi_facts
    snap.resolved_slot_types = found.resolved_slot_types
    if store.debug_layout is not None:
        store.debug_layout.function_signatures = capture_dwarf_function_signatures(
            found.functions
        )
        store.debug_layout.variable_signatures = capture_dwarf_variable_signatures(
            found.variables
        )
        store.debug_layout.signature_typedefs = capture_signature_typedefs(
            found.functions, found.variables, found.typedefs
        )
    snap.invalidate_indexes()
    state_limitations(snap, found)
    from .elf_fallback import _dwarf_semantic_ir

    snap.semantic_ir = _dwarf_semantic_ir(snap)
