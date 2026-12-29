"""Readers for abicheck's binary and stored snapshot facts.

Used by the oneDAL audits to compare the checker's readers against binutils.
The header campaign uses the same adapter boundary to verify stored layouts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple


class CAbiProfile(NamedTuple):
    machine: str | None
    elf_class: int | None
    target: str
    pointer_width: str | None
    endianness: str | None
    options: tuple[str, ...]


class DependencyWitness(NamedTuple):
    edges: set[tuple[str, str]]
    resolved_imports: int | None
    unresolved: bool
    missing_symbols: bool
    version_imports: list[dict[str, str]] | None


def report_has_l2_header_evidence(data: Mapping[str, Any]) -> bool:
    """Establish that the CLI compared ELF and header evidence without DWARF."""
    layers = {row["layer"]: row["status"] for row in data.get("layer_coverage", ())}
    if layers:
        return (
            layers.get("L0") == "present"
            and layers.get("L2") == "present"
            and layers.get("L1") == "not_collected"
        )
    return data.get("old_evidence_depth") == data.get(
        "new_evidence_depth"
    ) == "headers" and set(data.get("evidence_tiers", ())) == {"elf", "header"}


def c_abi_profile(path: Path) -> CAbiProfile:
    """Return the binary and frontend profile recorded in a snapshot."""
    from abicheck.serialization import load_snapshot

    snapshot = load_snapshot(path)
    elf = snapshot.elf
    profile = snapshot.ast_toolchain or {}
    return CAbiProfile(
        elf.machine if elf is not None else None,
        elf.elf_class if elf is not None else None,
        profile.get("target_triple_effective", ""),
        profile.get("target_pointer_width"),
        profile.get("target_endianness"),
        tuple(snapshot.ast_compile_args),
    )


def dependency_witness(path: Path) -> DependencyWitness | None:
    """Return the dependency checks stored by an abicheck run."""
    from abicheck.serialization import load_snapshot

    info = load_snapshot(path).dependency_info
    if info is None:
        return None
    return DependencyWitness(
        {(edge["consumer"], edge["provider"]) for edge in info.edges},
        info.bindings_summary.get("resolved_ok"),
        bool(info.unresolved),
        bool(info.missing_symbols),
        info.version_imports,
    )


def elf_export_names(path: Path) -> tuple[str, set[str]]:
    """The reader's SONAME and versioned dynamic exports."""
    from abicheck.elf_metadata import parse_elf_metadata

    metadata = parse_elf_metadata(path)
    names = set()
    for symbol in metadata.symbols:
        name = symbol.name
        if symbol.version:
            name += ("@@" if symbol.is_default else "@") + symbol.version
        names.add(name)
    return metadata.soname, names


def elf_version_need(path: Path, library: str, version: str) -> tuple[bool, bool]:
    """Return whether the reader records the version requirement and its strength."""
    from abicheck.elf_metadata import parse_elf_metadata

    metadata = parse_elf_metadata(path)
    return (
        version in metadata.versions_required.get(library, ()),
        (library, version) in metadata.strong_version_needs,
    )


def vector_return_width_stamp(toolchain: Mapping[str, str], symbol: str) -> str | None:
    """Read the checker-specific Clang return-width stamp for an exported symbol."""
    from abicheck.model.call_interface import CLANG_VECTOR_RETURN_WIDTH_PREFIX

    return toolchain.get(CLANG_VECTOR_RETURN_WIDTH_PREFIX + symbol)


def pe_export_names(path: Path) -> list[tuple[str, int]]:
    """Return name and ordinal together, retaining aliases and nameless exports."""
    from abicheck.pe_metadata import parse_pe_metadata

    return [(entry.name, entry.ordinal) for entry in parse_pe_metadata(path).exports]


def record_return_exports(path: Path, exports: set[str], record_name: str) -> set[str]:
    """Read compiler-confirmed by-value returns from a stored checker snapshot."""
    from abicheck.serialization import load_snapshot

    return {
        f.mangled
        for f in load_snapshot(path).declarations.functions
        if f.mangled in exports
        and f.return_by_value_fact is not None
        and f.return_by_value_fact.value is True
        and f.return_type_identities_fact is not None
        and f.return_type_identities_fact.is_present
        and record_name in (f.return_type_identities_fact.value or ())
    }


def snapshot_record_layouts(
    path: Path, names: Iterable[str]
) -> tuple[str | None, dict[str, tuple[int | None, int | None]]]:
    """Read the selected frontend context and named layouts from a snapshot."""
    from abicheck.serialization import load_snapshot

    snapshot = load_snapshot(path)
    layouts = {}
    for name in names:
        if (record := snapshot.type_by_name(name)) is not None:
            layouts[name] = (record.size_bits, record.alignment_bits)
    return snapshot.frontend_context_kind, layouts


def snapshot_function_symbols(path: Path) -> set[str]:
    """Read the stored function inventory through abicheck's snapshot API."""
    from abicheck.serialization import load_snapshot

    return {function.mangled for function in load_snapshot(path).declarations.functions}


def snapshot_direct_bases(
    path: Path, names: Iterable[str]
) -> dict[str, tuple[tuple[str, bool, str], ...]]:
    """Read only confirmed direct-base declarations from a stored snapshot."""
    from abicheck.serialization import load_snapshot

    snapshot = load_snapshot(path)
    result = {}
    for name in names:
        record = snapshot.type_by_name(name)
        if record is None or not record.cxx_direct_bases_fact.is_present:
            raise ValueError(f"{path}: missing direct-base declarations for {name}")
        result[name] = tuple(
            (base.identity, base.virtual, base.access)
            for base in record.cxx_direct_bases_fact.value or ()
        )
    return result


def write_legacy_dwarf_snapshot(
    source: Path,
    destination: Path,
    signature_field: Literal["function_signatures", "variable_signatures"],
) -> None:
    """Write a control snapshot with one DWARF signature table absent."""
    from abicheck.serialization import load_snapshot, save_snapshot

    snapshot = load_snapshot(source)
    layout = snapshot.declarations.debug_layout
    if layout is None:
        raise ValueError("the fixture requires DWARF")
    setattr(layout, signature_field, None)
    save_snapshot(snapshot, destination)
