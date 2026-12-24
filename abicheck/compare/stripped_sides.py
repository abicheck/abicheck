# SPDX-License-Identifier: Apache-2.0
"""Whether one side was stripped, so that the types it lacks are unknown."""

from __future__ import annotations

from collections.abc import Collection

from ..elf_symbol_filter import (
    FUNCTION_SYMBOL_TYPES,
    VARIABLE_SYMBOL_TYPES,
    exported_symbol_names,
)
from ..model import AbiSnapshot, is_binary_exported
from ..model.identity import EntityKind
from ..model.semantic_ir_legacy_adapter import semantic_ir_covers_kind
from .public_surface import should_filter_transitive_runtime_symbols

__all__ = [
    "exported_elf_symbol_names",
    "has_type_evidence",
    "removals_are_unconfirmed",
]


def exported_elf_symbol_names(
    snap: AbiSnapshot, *, symbol_types: Collection[str]
) -> set[str]:
    """Return dynamic-export names from ELF metadata when available.

    DWARF-primary snapshots can contain public-looking subprogram DIEs that are
    not dynamic exports.  For stripped-side retention checks, the real question
    is whether the dynamic ABI surface stayed intact, so prefer ``snap.elf`` over
    the DWARF-derived Function/Variable lists. Transitive runtime/compiler
    exports are excluded so they can't inflate retention.
    """
    filter_transitive_runtime_symbols = should_filter_transitive_runtime_symbols(snap)
    return exported_symbol_names(
        getattr(snap, "elf", None),
        symbol_types,
        abi_relevant_only=True,
        filter_transitive_runtime_symbols=filter_transitive_runtime_symbols,
    )


def has_type_evidence(snap: AbiSnapshot) -> bool:
    """True if *snap* carries any type-level surface (records/enums/typedefs/
    SemanticIR/DWARF).

    A stripped, symbols-only snapshot has none of these. Checking only the
    legacy flat ``types``/``enums``/``typedefs`` collections missed a real
    ``SemanticIR``-only side: ``compare.typedefs``' own per-side-independence
    design (ADR-063 Track T3) can legitimately trust a snapshot's real
    ``SemanticIR`` for typedef comparison even when that snapshot's flat
    ``typedefs`` map is empty (Codex review, PR #1078, twenty-third round) --
    such a snapshot has real type evidence this function must recognize, or
    a genuine removal on that side gets silently reclassified as "unconfirmed"
    by :func:`removals_are_unconfirmed` purely because the legacy sidecar
    wasn't populated.
    """
    if snap.declarations.types or snap.declarations.enums or snap.declarations.typedefs:
        return True
    semantic_ir = snap.canonical_ir
    if semantic_ir is not None and any(
        semantic_ir_covers_kind(semantic_ir, kind)
        for kind in (EntityKind.TYPE, EntityKind.ENUM, EntityKind.TYPEDEF)
    ):
        return True
    from ..model.debug_evidence import debug_info_evidence

    # has_dwarf alone is not enough: a stripped binary can carry an empty
    # .debug_* section (has_dwarf=True, zero structs/enums). Require real content.
    return debug_info_evidence(snap).layout_content


def removals_are_unconfirmed(
    old: AbiSnapshot, new: AbiSnapshot, *, additions: bool = False
) -> bool:
    """True when type-level *removals* (with *additions*: additions, the old
    side stripped) must be suppressed for lack of type evidence (RD2-5).

    When the old binary carries DWARF/header type info but the new one is
    *stripped, symbols-only* (``elf_only_mode``), every old type/typedef/enum
    appears "missing" — but that is absence of *evidence*, not evidence of
    *removal*. Reporting hundreds of phantom ``type_removed``/``typedef_removed``
    for types that obviously still exist (``_xmlNode``, ``_IO_FILE`` …) is a
    false-positive avalanche on a compatible bump; ``DWARF_INFO_MISSING``
    already discloses the gap, so we decline to manufacture removals from it.

    Detecting a genuinely *stripped* new side (vs. a build that really removed
    types) requires care: the dumper marks small DWARF libraries ``elf_only_mode``
    too, so that flag alone is not enough. The distinguishing fact is that a
    stripped binary is otherwise *intact* — it still exports essentially all of
    the old side's symbols; only its debug info is gone. A build that genuinely
    removed a class (e.g. examples/case107) also drops that class's exported
    methods, so symbol retention is low and the removal is still reported.
    """
    bare, other = (old, new) if additions else (new, old)
    if not (
        _read_from_exports_alone(bare)
        and bool(bare.declarations.functions or bare.declarations.variables)
        and not has_type_evidence(bare)
        and has_type_evidence(other)
    ):
        return False
    # Corroborate with retention of the OLD side's exports: a stripped-but-intact
    # binary keeps (almost) all of the old side's exports; if most are gone,
    # removals are real. Only *exported* symbols (PUBLIC/ELF_ONLY) — a
    # DWARF-primary old snapshot also records internal/static subprograms the
    # stripped side's exports never carry. Fall back to variables for
    # data-only DSOs (CodeRabbit review on PR #275).
    old_funcs = exported_elf_symbol_names(old, symbol_types=FUNCTION_SYMBOL_TYPES)
    new_funcs = exported_elf_symbol_names(new, symbol_types=FUNCTION_SYMBOL_TYPES)
    # These four fallbacks stand in for an *export set*, so they read the
    # export fact rather than the union `is_abi_visible` answers: a promised
    # but unexported declaration would sit in the old map and not in a
    # stripped new one, lowering the retention ratio and admitting phantom
    # type-removal findings (CodeRabbit review). Identical on every stored
    # snapshot -- the legacy bridge derives a true export for `PUBLIC` and
    # `ELF_ONLY` and false for `HIDDEN`, exactly the set `is_abi_visible`
    # answered here before.
    if not old_funcs or not new_funcs:
        old_funcs = {k for k, v in old.function_map.items() if is_binary_exported(v)}
        new_funcs = {k for k, v in new.function_map.items() if is_binary_exported(v)}
    if old_funcs:
        return len(old_funcs & new_funcs) / len(old_funcs) >= 0.9
    old_vars = exported_elf_symbol_names(old, symbol_types=VARIABLE_SYMBOL_TYPES)
    new_vars = exported_elf_symbol_names(new, symbol_types=VARIABLE_SYMBOL_TYPES)
    if not old_vars or not new_vars:
        old_vars = {k for k, v in old.variable_map.items() if is_binary_exported(v)}
        new_vars = {k for k, v in new.variable_map.items() if is_binary_exported(v)}
    if not old_vars:
        return True  # no exported surface to corroborate; absence of types is just stripping
    return len(old_vars & new_vars) / len(old_vars) >= 0.9


def _read_from_exports_alone(snap: AbiSnapshot) -> bool:
    """Only the ELF dumper sets the flag; a PE or Mach-O export list is one too."""
    return snap.elf_only_mode or (
        not snap.from_headers and (snap.pe is not None or snap.macho is not None)
    )
