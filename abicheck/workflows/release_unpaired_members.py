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

"""The release members no comparison read: what each side exports anyway.

A release's public contract is answered by *every* library a side ships, and
only pairs are compared. A library the other release lacks, or one the run
left out of scope, still provides its exports on the side that has it, so its
export table is read here (the table only: no DWARF, no headers).

The side that lacks it is the other half. Unless that side's inventory proves
the library gone, it was *not supplied* (ADR-065: absent is not removed), and
a symbol the other release's copy exports is then unknown on this side, not
missing from the product.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..bundle import _is_stored_member
from ..errors import AbicheckError
from ..extract.consumer_imports import detect_binary_file_format
from ..extract.export_table_read import read_exports_or_fail
from ..model import AbiSnapshot
from ..model.scope_acquisition import ScopeAcquisitionRecord
from .snapshot_factory import new_snapshot

__all__ = ["ReleaseMembers", "SideMembers", "read_member_exports"]


@dataclass(frozen=True)
class SideMembers:
    """What one side holds beyond its compared members."""

    #: Shipped, not compared: ``{name: file}``.
    unpaired: Mapping[str, Path] = field(default_factory=dict)
    #: Shipped by the other side only and not proven gone: ``{name: file}``
    #: of the other side's copy.
    not_supplied: Mapping[str, Path] = field(default_factory=dict)
    #: Expected on this side but never read: ``{name: reason}``.
    unread: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ReleaseMembers:
    """Every member of a live release comparison, by how it was treated."""

    compared: tuple[str, ...]
    old: SideMembers = SideMembers()
    new: SideMembers = SideMembers()

    @classmethod
    def of(
        cls,
        old_map: Mapping[str, Path],
        new_map: Mapping[str, Path],
        compare_keys: Collection[str],
        record: ScopeAcquisitionRecord,
        failed: Mapping[str, Mapping[str, str]],
    ) -> ReleaseMembers:
        """*failed* is the record's own ``old_failed``/``new_failed``/
        ``old_unproduced``/``new_unproduced`` inputs."""
        gone_new = {m.member for m in record.proven_removed_members}
        gone_old = {m.member for m in record.proven_added_members}

        old_names, new_names = _member_names(old_map), _member_names(new_map)

        def _side(
            side: str,
            own: Mapping[str, Path],
            other: Mapping[str, Path],
            other_names: Mapping[str, str],
            gone: set[str],
        ) -> SideMembers:
            names = old_names if side == "old" else new_names
            unread = {
                key: reason
                for table in (f"{side}_unproduced", f"{side}_failed")
                for key, reason in failed.get(table, {}).items()
                if key not in own
            }
            return SideMembers(
                unpaired={
                    names[key]: path
                    for key, path in own.items()
                    if key not in compare_keys
                },
                not_supplied={
                    other_names[key]: path
                    for key, path in other.items()
                    if key not in own and key not in gone and key not in unread
                },
                unread=unread,
            )

        return cls(
            # By the OLD file's name, the spelling a member entry carries.
            compared=tuple((old_map.get(k) or new_map[k]).name for k in compare_keys),
            old=_side("old", old_map, new_map, new_names, gone_old),
            new=_side("new", new_map, old_map, old_names, gone_new),
        )


def _member_names(members: Mapping[str, Path]) -> dict[str, str]:
    """Each member's file name, or its key where two members share one."""
    count = Counter(path.name for path in members.values())
    return {k: p.name if count[p.name] == 1 else k for k, p in members.items()}


def _read_one(path: Path) -> AbiSnapshot:
    if _is_stored_member(path):
        from .input_resolution import resolve_input

        return resolve_input(path)
    snapshot = new_snapshot(library=path.name, version="")
    binary_format = detect_binary_file_format(path)
    if binary_format == "elf":
        from ..elf_metadata import parse_elf_metadata

        snapshot.elf = read_exports_or_fail(path, parse_elf_metadata)
    elif binary_format == "pe":
        from ..pe_metadata import parse_pe_metadata

        snapshot.pe = read_exports_or_fail(path, parse_pe_metadata)
    elif binary_format == "macho":
        from ..macho_metadata import parse_macho_metadata

        snapshot.macho = read_exports_or_fail(path, parse_macho_metadata)
    return snapshot


def read_member_exports(
    members: Mapping[str, Path],
) -> tuple[dict[str, AbiSnapshot], dict[str, str]]:
    """Each member's export table, and why the others could not be read.

    A member of no known format comes back with no table, which the export
    index records as unread; it is never an empty export list."""
    read: dict[str, AbiSnapshot] = {}
    failed: dict[str, str] = {}
    for name, path in members.items():
        try:
            read[name] = _read_one(path)
        except (AbicheckError, OSError, ValueError) as exc:
            failed[name] = f"export table not read: {exc}"
    return read, failed
