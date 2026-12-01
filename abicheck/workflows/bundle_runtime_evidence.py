# SPDX-License-Identifier: Apache-2.0
"""Verify explicitly supplied external ELF runtime libraries."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..elf_metadata import parse_elf_metadata
from ..extract.export_table_read import read_exports_or_fail
from ..model.elf_facts import ElfMetadata, SymbolBinding

if TYPE_CHECKING:
    from ..bundle_models import ConsumerEntry


def load_runtime_libraries(configured: set[str]) -> dict[str, ElfMetadata]:
    runtimes: dict[str, ElfMetadata] = {}
    for operand in sorted(configured):
        if not operand.startswith("file:"):
            continue
        path = Path(operand.removeprefix("file:"))
        if not path.is_file():
            raise ValueError(f"External runtime is not a regular file: {path}")
        elf = read_exports_or_fail(path, parse_elf_metadata)
        if not elf.machine:
            raise ValueError(f"External runtime export table could not be read: {path}")
        soname = elf.soname or path.name
        if soname in runtimes:
            raise ValueError(
                f"More than one external runtime was provided for {soname}"
            )
        runtimes[soname] = elf
    return runtimes


def runtime_export_match(
    runtimes: dict[str, ElfMetadata],
    consumer: ConsumerEntry,
    symbol: str,
    outward_edges: list[str],
) -> tuple[bool, str] | None:
    """Check the verified external providers reachable through DT_NEEDED."""
    expected = consumer.version_soname
    attempted = [
        name
        for name in outward_edges
        if name in runtimes and (not expected or expected == name)
    ]
    if not attempted:
        return None
    for name in attempted:
        if any(
            export.binding is not SymbolBinding.LOCAL
            and export.visibility in {"default", "protected"}
            and (
                export.version == consumer.version
                if consumer.version
                else export.is_default
            )
            for export in runtimes[name].symbol_aliases.get(symbol, ())
        ):
            return True, name
    return False, ", ".join(attempted)
