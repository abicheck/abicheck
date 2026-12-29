# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_x64
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.extract.parse_failures import recording_export_read_failures
from abicheck.model.elf_facts import BENIGN_OSABI, ElfMetadata
from abiforge.checkers.sysv_contextual_elf import elf_contextual_findings
from abiforge.checkers.sysv_contextual_source import (
    collect_source,
    source_contextual_findings,
)
from abiforge.model.sysv_contextual import ConditionalFinding


def _lazy_slots(path: Path) -> set[str]:
    """The symbol names actually used by x86-64 JUMP_SLOT relocations."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf["e_type"] != "ET_DYN" or elf.get_section_by_name(".dynsym") is None:
            raise ValueError(f"{path}: expected a dynamically linked shared library")
        names = set()
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            symbols = elf.get_section(section["sh_link"])
            if not isinstance(symbols, SymbolTableSection) or symbols.name != ".dynsym":
                continue
            for row in section.iter_relocations():
                if row["r_info_type"] == ENUM_RELOC_TYPE_x64["R_X86_64_JUMP_SLOT"]:
                    names.add(symbols.get_symbol(row["r_info_sym"]).name)
        return names


def _parse_binary(path: Path) -> ElfMetadata:
    if not path.is_file():
        raise ValueError(f"{path}: expected a shared library")
    with recording_export_read_failures() as failures:
        elf = parse_elf_metadata(path)
    if failures:
        raise ValueError(f"{path}: ELF evidence is incomplete ({'; '.join(failures)})")
    if (
        (elf.machine, elf.elf_class, elf.ei_data) != ("EM_X86_64", 64, "LSB")
        or elf.osabi not in BENIGN_OSABI
        or elf.is_pie
        or elf.interpreter
    ):
        raise ValueError(f"{path}: expected an x86-64 SysV LP64 shared library")
    return elf


def compare_builds(
    pairs: dict[str, tuple[Path, Path]],
    *,
    source_pairs: dict[str, tuple[Path, Path]] | None = None,
    clang: str = "clang",
) -> list[ConditionalFinding]:
    """Compare matching provider roles. No code from the providers is executed."""
    old, new = {}, {}
    for component, (left, right) in pairs.items():
        old[component], new[component] = _parse_binary(left), _parse_binary(right)
    lazy = {
        role: _lazy_slots(left) & _lazy_slots(right)
        for role, (left, right) in pairs.items()
    }
    findings = list(elf_contextual_findings(old, new, lazy))
    for component, (old_db, new_db) in (source_pairs or {}).items():
        if component not in pairs:
            raise ValueError(f"source role {component!r} has no matching ELF pair")
        before = collect_source(old_db, old[component], clang)
        after = collect_source(new_db, new[component], clang)
        findings.extend(source_contextual_findings(component, before, after))
    return sorted(set(findings))
