# SPDX-License-Identifier: Apache-2.0
"""What a DWARF companion file says about itself: its sections and its id."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from .dwarf_sections import every_section_bytes, section_bytes

__all__ = [
    "build_id",
    "in_roots",
    "parse_debug_sup",
    "searching",
    "split_sections",
    "supplementary_id",
    "text",
]

_ROOTS: ContextVar[tuple[Path, ...]] = ContextVar("debug_roots", default=())


@contextmanager
def searching(roots: Sequence[Path] | None) -> Iterator[None]:
    """Also look for companion files in *roots*: directories, or files named
    directly (``--debug-info``)."""
    token = _ROOTS.set(tuple(roots or ()))
    try:
        yield
    finally:
        _ROOTS.reset(token)


def in_roots(*names: str | Path) -> list[Path]:
    """Every root file, and *names* under every root directory."""
    found = []
    for root in _ROOTS.get():
        found += [root / name for name in names] if root.is_dir() else [root]
    return found


def text(value: Any) -> str:
    return (
        value.decode("utf-8", "surrogateescape")
        if isinstance(value, bytes)
        else str(value)
    )


def split_sections(elf: Any) -> dict[str, bytes]:
    sections = {
        name: every_section_bytes(elf, f".{name}.dwo")
        for name in (
            "debug_info",
            "debug_types",
            "debug_abbrev",
            "debug_str",
            "debug_str_offsets",
            "debug_line",
        )
    }
    sections["cu_index"] = section_bytes(elf, ".debug_cu_index")
    sections["tu_index"] = section_bytes(elf, ".debug_tu_index")
    return sections


def build_id(elf: Any) -> bytes:
    data = section_bytes(elf, ".note.gnu.build-id")
    if len(data) < 16:
        return b""
    order = "little" if elf.little_endian else "big"
    name_size = int.from_bytes(data[0:4], order)  # type: ignore[arg-type]
    desc_size = int.from_bytes(data[4:8], order)  # type: ignore[arg-type]
    kind = int.from_bytes(data[8:12], order)  # type: ignore[arg-type]
    end = 16 + desc_size
    if name_size != 4 or kind != 3 or data[12:16] != b"GNU\0" or end > len(data):
        return b""
    return data[16:end]


def parse_debug_sup(data: bytes, order: str) -> tuple[str, bytes]:
    """``(file name, checksum)`` of a DWARF 5 ``.debug_sup`` section."""
    if len(data) < 4 or int.from_bytes(data[:2], order) != 5:  # type: ignore[arg-type]
        raise ValueError(".debug_sup is malformed")
    name, _, rest = data[3:].partition(b"\0")
    length = shift = used = 0
    for byte in rest:
        used += 1
        length |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            break
    return text(name), rest[used : used + length]


def supplementary_id(elf: Any) -> bytes:
    data = section_bytes(elf, ".debug_sup")
    if not data:
        return b""
    return parse_debug_sup(data, "little" if elf.little_endian else "big")[1]
