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

"""Encode ELF/PE/Mach-O metadata enums as plain strings for JSON.

Split out of ``serialization.snapshot_to_dict()`` into a ``storage``-owned
leaf module for line-count headroom (``serialization.py`` is at this
repo's 2000-line AI-readiness hard cap) — no behavior change from the
inline version this replaces. ``dataclasses.asdict()`` leaves each of
these fields holding the raw enum member; ``json.dump()`` rejects that
directly. Takes no dependency beyond stdlib, fitting ADR-061's
``storage`` layer just as cleanly as ``fact_codec.py``.
"""

from __future__ import annotations

from typing import Any

__all__ = ["encode_platform_enums"]


def encode_platform_enums(d: dict[str, Any]) -> None:
    """In-place: ElfMetadata/PeMetadata/MachoMetadata enum members -> strings.

    Each block's ``export_read`` (ADR-079) is dropped here: it is persisted
    as the ``binary`` section's ``abicheck.export_read`` extension fact
    (``storage/extension_facts.sync_export_read_fact``), never as a block key.
    """
    for platform in ("elf", "pe", "macho"):
        block = d.get(platform)
        if isinstance(block, dict):
            block.pop("export_read", None)
    # Mach-O object sizes persist as the binary section's
    # ``abicheck.macho_object_sizes`` extension fact (ADR-062 D19), so an older
    # reader that lacks the fact reads them as not derived.
    # ``ElfMetadata.vtt_entries`` likewise persists only as the
    # ``abicheck.elf_vtt_entries`` extension fact.
    if isinstance(d.get("elf"), dict):
        d["elf"].pop("sycl_images", None)
        d["elf"].pop("sycl_global_linkage", None)
        d["elf"].pop("sycl_kernel_requirements", None)
        d["elf"].pop("rtti_access", None)
        d["elf"].pop("rtti_base_offsets", None)
        d["elf"].pop("rtti_virtual_base_words", None)
        d["elf"].pop("rtti_local_vtable_sizes", None)
        d["elf"].pop("rdi_load32_offsets", None)
        d["elf"].pop("vtt_entries", None)
        d["elf"].pop("secondary_destructor_slots", None)
        d["elf"].pop("secondary_destructor_prefixes", None)
        d["elf"].pop("secondary_destructor_vcalls", None)
        d["elf"].pop("secondary_method_vcalls", None)
        d["elf"].pop("secondary_verified_vcall_tops", None)
        d["elf"].pop("secondary_verified_covariant_results", None)
        d["elf"].pop("rtti_verified_virtual_base_offsets", None)
        d["elf"].pop("secondary_covariant_vcalls", None)
    macho_block = d.get("macho")
    if isinstance(macho_block, dict):
        macho_block.pop("sizes_derived", None)
        for exp in macho_block.get("exports", []):
            exp.pop("size", None)
            exp.pop("size_bound_by", None)
    if d.get("elf"):
        elf = d["elf"]
        for sym in elf.get("symbols", []):
            sym["binding"] = (
                sym["binding"]
                if isinstance(sym["binding"], str)
                else sym["binding"].value
            )
            sym["sym_type"] = (
                sym["sym_type"]
                if isinstance(sym["sym_type"], str)
                else sym["sym_type"].value
            )
        for imp in elf.get("imports", []):
            imp["binding"] = (
                imp["binding"]
                if isinstance(imp["binding"], str)
                else imp["binding"].value
            )
            imp["sym_type"] = (
                imp["sym_type"]
                if isinstance(imp["sym_type"], str)
                else imp["sym_type"].value
            )

    if d.get("pe"):
        for exp in d["pe"].get("exports", []):
            exp["sym_type"] = (
                exp["sym_type"]
                if isinstance(exp["sym_type"], str)
                else exp["sym_type"].value
            )
            # Older readers use a closed enum for sym_type. Keep a data
            # export readable as a direct export, with its role on the record.
            if exp["sym_type"] == "data":
                exp["sym_type"] = "exported"
                exp["is_data"] = True
            # Written only when the export is decorated, so an undecorated
            # table encodes exactly as before the field existed.
            if not exp.get("decoded_name"):
                exp.pop("decoded_name", None)

    if d.get("macho"):
        for exp in d["macho"].get("exports", []):
            exp["sym_type"] = (
                exp["sym_type"]
                if isinstance(exp["sym_type"], str)
                else exp["sym_type"].value
            )
