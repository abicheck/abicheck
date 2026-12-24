# SPDX-License-Identifier: Apache-2.0
"""Debug files an ELF library names itself, next to it on disk.

``objcopy --add-gnu-debuglink`` leaves a file name and a CRC in a stripped
library. As GDB does, the file is looked for beside the library and in its
``.debug`` directory, and is used only when the CRC matches: a file of another
build describes another ABI. System debug directories and debuginfod stay
behind ``--debug-root`` and ``--debuginfod``.
"""

from __future__ import annotations

import logging
import zlib
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from .dwarf_companion_files import in_roots, text
from .dwarf_sections import section_bytes

__all__ = ["elf_debug_inputs", "linked_debug_file"]

log = logging.getLogger(__name__)

_CHUNK = 1 << 20


def _has_dwarf(elf: Any) -> bool:
    return any(
        elf.get_section_by_name(name) is not None
        for name in (".debug_info", ".zdebug_info")
    )


def _crc32(path: Path) -> int:
    value = 0
    with open(path, "rb") as stream:
        while chunk := stream.read(_CHUNK):
            value = zlib.crc32(chunk, value)
    return value


def linked_debug_file(library: Path) -> Path | None:
    """The debug file *library*'s ``.gnu_debuglink`` names, or ``None``."""
    try:
        with open(library, "rb") as stream:
            elf = ELFFile(stream)  # type: ignore[no-untyped-call]
            if _has_dwarf(elf):
                return None
            data = section_bytes(elf, ".gnu_debuglink")
            order = "little" if elf.little_endian else "big"
        name, _, _ = data.partition(b"\0")
        at = (len(name) + 4) // 4 * 4
        if not name or len(data) < at + 4:
            return None
        wanted = int.from_bytes(data[at : at + 4], order)  # type: ignore[arg-type]
        leaf = Path(text(name)).name
        home = library.resolve().parent
        for path in (home / leaf, home / ".debug" / leaf, *in_roots(leaf)):
            if path == library.resolve() or not path.is_file():
                continue
            if _crc32(path) == wanted:
                return path
            log.warning("debug file %s belongs to another build; ignored", path)
    except Exception as exc:  # noqa: BLE001 - no usable link, as if there were none
        log.debug("cannot read .gnu_debuglink of %s: %s", library, exc)
    return None


def elf_debug_inputs(library: Path) -> list[Path]:
    """Every debug file besides *library* that a default dump of it reads."""
    from .dwarf_subtree_index import open_indexed_dwarf_info

    debug = linked_debug_file(library)
    found = [] if debug is None else [debug]
    try:
        with open(debug or library, "rb") as stream:
            elf = ELFFile(stream)  # type: ignore[no-untyped-call]
            # Split units need .debug_addr (DWARF 5, GNU) and a dwz file a link.
            if any(
                elf.get_section_by_name(name) is not None  # type: ignore[no-untyped-call]
                for name in (".debug_addr", ".gnu_debugaltlink", ".debug_sup")
            ):
                info = open_indexed_dwarf_info(elf)
                linked = getattr(info, "_abicheck_linked", None)
                found += linked.companions if linked is not None else []
    except Exception as exc:  # noqa: BLE001 - the dump itself reports the damage
        log.debug("cannot enumerate debug inputs of %s: %s", library, exc)
    return found
