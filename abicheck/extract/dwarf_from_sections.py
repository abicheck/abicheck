# SPDX-License-Identifier: Apache-2.0
"""A pyelftools ``DWARFInfo`` over the DWARF sections of a non-ELF image."""

from __future__ import annotations

import inspect
import io
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from elftools.dwarf.dwarfinfo import DebugSectionDescriptor, DwarfConfig, DWARFInfo

__all__ = ["SECTIONS", "dwarf_info"]

#: Section names without their leading dot.
SECTIONS = (
    "debug_info",
    "debug_aranges",
    "debug_abbrev",
    "debug_frame",
    "debug_str",
    "debug_loc",
    "debug_ranges",
    "debug_line",
    "debug_pubtypes",
    "debug_pubnames",
    "debug_addr",
    "debug_str_offsets",
    "debug_line_str",
    "debug_loclists",
    "debug_rnglists",
    "debug_types",
)
_PARAMETERS = frozenset(inspect.signature(DWARFInfo.__init__).parameters)


def dwarf_info(
    sections: Mapping[str, tuple[int, bytes]],
    *,
    arch: str,
    address_size: int,
    path: Path | None = None,
) -> Any:
    """The joined, indexed view of little-endian *sections*
    (``name -> (address, bytes)``), as an ELF library's DWARF is opened."""
    from .dwarf_linked import link_dwarf
    from .dwarf_subtree_index import install_subtree_index

    arguments: dict[str, Any] = {name: None for name in _PARAMETERS - {"self"}}
    arguments["config"] = DwarfConfig(
        little_endian=True, default_address_size=address_size, machine_arch=arch
    )
    for name in SECTIONS:
        if name in sections and f"{name}_sec" in _PARAMETERS:
            address, body = sections[name]
            arguments[f"{name}_sec"] = DebugSectionDescriptor(
                stream=io.BytesIO(body),
                name=f".{name}",
                global_offset=0,
                size=len(body),
                address=address,
            )
    return install_subtree_index(link_dwarf(DWARFInfo(**arguments), path))
