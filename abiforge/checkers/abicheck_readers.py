"""The ELF and PE readers of abicheck's own export and return facts.

Used by the oneDAL audits, which compare the checker's readers against
binutils. Not used by the judgement path, so these sit beside the adapter
(``checkers/abicheck.py``) rather than in ``run/binfacts.py``, which must not
import abicheck.
"""

from __future__ import annotations

from pathlib import Path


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
