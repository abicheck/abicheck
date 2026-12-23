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

"""The ELF section a CTF payload lives in, whichever CTF format it holds."""

from __future__ import annotations

from pathlib import Path


def has_ctf_section(elf_path: Path) -> bool:
    """Quick check: does the ELF file have a .ctf section?"""
    try:
        from elftools.elf.elffile import ELFFile

        with open(elf_path, "rb") as f:
            elf = ELFFile(f)  # type: ignore[no-untyped-call]
            # CTF can be in .ctf or .SUNW_ctf sections
            return (
                elf.get_section_by_name(".ctf") is not None  # type: ignore[no-untyped-call]
                or elf.get_section_by_name(".SUNW_ctf") is not None  # type: ignore[no-untyped-call]
            )
    except Exception:  # noqa: BLE001
        return False


def read_ctf_section(elf_path: Path) -> bytes | None:
    """Read raw .ctf section data from an ELF file."""
    from elftools.elf.elffile import ELFFile

    with open(elf_path, "rb") as f:
        elf = ELFFile(f)  # type: ignore[no-untyped-call]
        section = elf.get_section_by_name(".ctf")  # type: ignore[no-untyped-call]
        if section is None:
            section = elf.get_section_by_name(".SUNW_ctf")  # type: ignore[no-untyped-call]
        if section is None:
            return None
        return bytes(section.data())
