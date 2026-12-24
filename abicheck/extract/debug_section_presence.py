# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tell "no DWARF" from "DWARF whose unit section was lost".

The DWARF readers decide whether a binary carries debug info by looking up
``.debug_info`` (``dwarf_utils.has_real_dwarf_info``). A section header whose
name no longer resolves -- one corrupted ``sh_name`` byte -- hides that
section while ``.debug_abbrev`` and the other sections that only exist to
serve it stay visible, and the binary read as having no debug info at all.
An abbreviation table with no unit section to decode is never a toolchain's
output, so it is recorded as a failed debug-info read instead.
"""

from __future__ import annotations

from typing import Any

from elftools.dwarf.compileunit import CompileUnit

from .parse_failures import note_debug_info_read_failure

__all__ = [
    "note_orphaned_debug_sections",
    "note_unit_past_section",
    "note_unread_unit_rest",
]

#: The abbreviation table exists only to decode ``.debug_info``'s units. The
#: string and line sections do not prove a unit section: a ``-g`` link of an
#: empty translation unit carries ``.debug_str``/``.debug_line_str`` and no
#: ``.debug_info`` (``catalog/cases/case16_inline_to_non_inline``'s v1).
_UNIT_COMPANIONS = (".debug_abbrev", ".zdebug_abbrev")


def note_orphaned_debug_sections(elf: Any) -> None:
    """Record a failure when *elf* (with no ``.debug_info``) still carries the
    abbreviation table only a ``.debug_info`` uses.

    A section-name table that cannot be read at all hides every debug section
    with the rest; that is the section-table loss
    ``tests/test_export_table_unreadable_matrix.py`` pins as recovered from the
    loader view without debug info, so it is not recorded here."""
    present = [name for name in _UNIT_COMPANIONS if elf.get_section_by_name(name)]
    if present:
        note_debug_info_read_failure(
            f"{present[0]} is present but .debug_info is not "
            "(a debug section header is unreadable)"
        )


def note_unit_past_section(cu: Any, dwarf: Any) -> None:
    """Record a failure when compilation unit *cu* claims more bytes than its
    ``.debug_info`` holds: a corrupt or cut unit length, whose DIEs the walk
    reads as none rather than raising."""
    section = getattr(dwarf, "debug_info_sec", None)
    size = getattr(section, "size", None)
    if isinstance(size, int) and cu.cu_offset + cu.size > size:
        note_debug_info_read_failure(
            f"CU at {cu.cu_offset} claims {cu.size} bytes; .debug_info holds {size}"
        )


def note_unread_unit_rest(cu: Any) -> None:
    """Record a failure when the entries of unit *cu*, whose top DIE a walk just
    listed, end before the unit does.

    A unit is one DIE and its subtree (DWARF 5 section 3.1), then at most zero
    padding. A corrupt abbreviation that still decodes ends the list early, and
    the walk reads the rest as nothing.
    """
    if not isinstance(cu, CompileUnit):
        return  # not a unit read from a file
    top = cu.get_top_DIE()
    last = top._terminator if top.has_children else top
    section = cu.dwarfinfo.debug_info_sec
    if last is None or section is None:
        return
    end = last.offset + last.size
    rest = cu.cu_offset + cu.size - end
    if rest <= 0:
        return
    section.stream.seek(end)
    if section.stream.read(rest).strip(b"\0"):
        note_debug_info_read_failure(
            f"CU at {cu.cu_offset}: {rest} bytes follow its last entry"
        )
