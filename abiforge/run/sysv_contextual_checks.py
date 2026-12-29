# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile
from elftools.elf.enums import ENUM_RELOC_TYPE_x64
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.extract.parse_failures import recording_export_read_failures
from abicheck.model.elf_facts import BENIGN_OSABI, ElfMetadata
from abiforge.model.sysv_contextual import ConditionalFinding
from abiforge.run.sysv_contextual_elf import elf_contextual_findings
from abiforge.run.sysv_contextual_source import (
    collect_source,
    source_contextual_findings,
)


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
    lazy = {role: _lazy_slots(paths[1]) for role, paths in pairs.items()}
    findings = list(elf_contextual_findings(old, new, lazy))
    for component, (old_db, new_db) in (source_pairs or {}).items():
        if component not in pairs:
            raise ValueError(f"source role {component!r} has no matching ELF pair")
        before = collect_source(old_db, old[component], clang)
        after = collect_source(new_db, new[component], clang)
        findings.extend(source_contextual_findings(component, before, after))
    return sorted(set(findings))


def _pairs(args: list[list[str]]) -> dict[str, tuple[Path, Path]]:
    pairs: dict[str, tuple[Path, Path]] = {}
    for role, left, right in args:
        if role in pairs:
            raise ValueError(f"duplicate component role {role!r}")
        pairs[role] = Path(left), Path(right)
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--component",
        action="append",
        nargs=3,
        required=True,
        metavar=("ROLE", "OLD_ELF", "NEW_ELF"),
        help="Matched provider component, repeated for a build with several DSOs",
    )
    parser.add_argument(
        "--compile-db",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_DB", "NEW_DB"),
        help="Clang replay from the two compile databases for the named provider",
    )
    parser.add_argument(
        "--clang", default="clang", help="Clang executable for source replay"
    )
    args = parser.parse_args()
    try:
        findings = compare_builds(
            _pairs(args.component),
            source_pairs=_pairs(args.compile_db),
            clang=args.clang,
        )
    except (ELFError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {
                "scope": "linux-x86-64-sysv-lp64",
                "findings": [asdict(row) for row in findings],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
