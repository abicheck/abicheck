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
import os
import stat
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any

from elftools.elf.elffile import ELFFile

from .dwarf_companion_files import in_roots, text
from .dwarf_sections import section_bytes

__all__ = [
    "elf_debug_inputs",
    "elf_debug_link",
    "linked_debug_file",
    "open_debug_file",
    "open_debug_link",
]

log = logging.getLogger(__name__)

_CHUNK = 1 << 20


def _has_dwarf(elf: Any) -> bool:
    return any(
        elf.get_section_by_name(name) is not None
        for name in (".debug_info", ".zdebug_info")
    )


def _crc32(stream: IO[bytes]) -> int:
    value = 0
    while chunk := stream.read(_CHUNK):
        value = zlib.crc32(chunk, value)
    return value


def elf_debug_link(elf: Any) -> tuple[str, int] | None:
    """Read the companion name and CRC from an already opened ELF image."""
    if _has_dwarf(elf):
        return None
    data = section_bytes(elf, ".gnu_debuglink")
    name, delimiter, _ = data.partition(b"\0")
    at = (len(name) + 4) // 4 * 4
    if not name or not delimiter or len(data) < at + 4:
        return None
    leaf = Path(text(name)).name
    if not leaf or leaf == "..":
        return None
    return leaf, int.from_bytes(
        data[at : at + 4], "little" if elf.little_endian else "big"
    )


@contextmanager
def open_debug_file(path: Path) -> Iterator[IO[bytes] | None]:
    """Open a regular debug artifact without blocking on a special file."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        yield None
        return
    with os.fdopen(fd, "rb") as stream:
        yield stream if stat.S_ISREG(os.fstat(stream.fileno()).st_mode) else None


@contextmanager
def open_debug_link(
    library: Path, link: tuple[str, int]
) -> Iterator[tuple[Path, IO[bytes]] | None]:
    """Yield a CRC-matched file on the handle that was checked."""
    leaf, wanted = link
    library = library.resolve()
    home = library.parent
    for path in (home / leaf, home / ".debug" / leaf, *in_roots(leaf)):
        if path == library or not path.is_file():
            continue
        with open_debug_file(path) as stream:
            if stream is None:
                continue
            try:
                if _crc32(stream) != wanted:
                    log.warning("debug file %s belongs to another build; ignored", path)
                    continue
                stream.seek(0)
            except OSError:
                continue
            yield path, stream
            return
    yield None


def linked_debug_file(library: Path) -> Path | None:
    """The debug file *library*'s ``.gnu_debuglink`` names, or ``None``."""
    try:
        with open(library, "rb") as stream:
            link = elf_debug_link(ELFFile(stream))  # type: ignore[no-untyped-call]
        if link is not None:
            with open_debug_link(library, link) as opened:
                return opened[0] if opened is not None else None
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
