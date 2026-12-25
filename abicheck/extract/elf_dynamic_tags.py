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

"""Read the loader facts of one dynamic section's tags."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from elftools.elf.dynamic import DynamicTag

    from ..model.elf_facts import ElfMetadata

__all__ = [
    "INIT_FINI_TAGS",
    "apply_dt_flags",
    "apply_dt_flags_1",
    "apply_init_fini_tags",
    "apply_simple_dynamic_tag",
]

# Dynamic-flag bit constants (elf.h).
_DT_RELR = 36  # DT_RELR (packed relative relocations)
_DF_ORIGIN = 0x1  # DT_FLAGS
_DF_SYMBOLIC = 0x2  # DT_FLAGS
_DF_TEXTREL = 0x4  # DT_FLAGS
_DF_BIND_NOW = 0x8  # DT_FLAGS
_DF_STATIC_TLS = 0x10  # DT_FLAGS
_DF_1_NOW = 0x1  # DT_FLAGS_1
_DF_1_NODELETE = 0x8  # DT_FLAGS_1
_DF_1_NOOPEN = 0x10  # DT_FLAGS_1
_DF_1_ORIGIN = 0x80  # DT_FLAGS_1
_DF_1_PIE = 0x08000000  # DT_FLAGS_1

# Dynamic tags that mark load/unload-time code. The *SZ tags are checked too:
# lld emits DT_INIT_ARRAY even when empty, so a zero size must not count.
_INIT_TAGS = frozenset({"DT_INIT", "DT_PREINIT_ARRAY"})
_FINI_TAGS = frozenset({"DT_FINI"})

# All init/fini-related dynamic tags, deferred to apply_init_fini_tags.
INIT_FINI_TAGS = frozenset(
    _INIT_TAGS
    | _FINI_TAGS
    | {"DT_INIT_ARRAY", "DT_FINI_ARRAY", "DT_INIT_ARRAYSZ", "DT_FINI_ARRAYSZ"}
)


#: The older spelling of a DT_FLAGS bit: all that --disable-new-dtags writes.
_FLAG_TAGS = {
    "DT_BIND_NOW": "bind_now",
    "DT_SYMBOLIC": "is_symbolic",
    "DT_TEXTREL": "has_textrel",
}


def apply_simple_dynamic_tag(d_tag: object, tag: DynamicTag, meta: ElfMetadata) -> bool:
    """Handle a self-contained dynamic tag; return True if the tag was consumed."""
    if d_tag == "DT_SONAME":
        meta.soname = tag.soname
    elif d_tag == "DT_NEEDED":
        meta.needed.append(tag.needed)
    elif d_tag == "DT_RPATH":
        meta.rpath = tag.rpath
    elif d_tag == "DT_RUNPATH":
        meta.runpath = tag.runpath
    elif isinstance(d_tag, str) and d_tag in _FLAG_TAGS:
        setattr(meta, _FLAG_TAGS[d_tag], True)
    elif d_tag in ("DT_RELR", _DT_RELR):
        # Packed relative relocations. pyelftools spells known tags as
        # strings; an older release may pass the raw numeric through.
        meta.has_dt_relr = True
    else:
        return False
    return True


def apply_dt_flags(d_val: int, meta: ElfMetadata, dyn_flags: set[str]) -> None:
    """Apply DT_FLAGS bits (DF_*) to the metadata and the collected flag set."""
    if d_val & _DF_BIND_NOW:
        meta.bind_now = True
    if d_val & _DF_STATIC_TLS:
        meta.has_static_tls = True
    if d_val & _DF_ORIGIN:
        dyn_flags.add("ORIGIN")
    if d_val & _DF_SYMBOLIC:
        meta.is_symbolic = True
    if d_val & _DF_TEXTREL:
        meta.has_textrel = True


def apply_dt_flags_1(d_val: int, meta: ElfMetadata, dyn_flags: set[str]) -> None:
    """Apply DT_FLAGS_1 bits (DF_1_*) to the metadata and the collected flag set."""
    if d_val & _DF_1_NOW:
        meta.bind_now = True
    if d_val & _DF_1_PIE:
        # Tentative; gated on ET_DYN by the caller.
        meta.is_pie = True
    if d_val & _DF_1_NODELETE:
        dyn_flags.add("NODELETE")
    if d_val & _DF_1_NOOPEN:
        dyn_flags.add("NOOPEN")
    if d_val & _DF_1_ORIGIN:
        dyn_flags.add("ORIGIN")


def _array_tag_is_populated(present: bool, size: int | None) -> bool:
    """True when a DT_*_ARRAY tag exists and its *SZ tag is absent or non-zero."""
    return present and (size is None or size > 0)


def apply_init_fini_tags(tags: list[DynamicTag], meta: ElfMetadata) -> None:
    """Set meta.has_init/has_fini from the collected DT_INIT*/DT_FINI* tags."""
    init_array_sz: int | None = None  # None = no DT_INIT_ARRAYSZ tag seen
    fini_array_sz: int | None = None
    has_init_array = has_fini_array = False
    for tag in tags:
        d_tag = tag.entry.d_tag
        if d_tag in _INIT_TAGS:
            meta.has_init = True
        elif d_tag in _FINI_TAGS:
            meta.has_fini = True
        elif d_tag == "DT_INIT_ARRAY":
            has_init_array = True
        elif d_tag == "DT_FINI_ARRAY":
            has_fini_array = True
        elif d_tag == "DT_INIT_ARRAYSZ":
            init_array_sz = int(tag.entry.d_val)
        elif d_tag == "DT_FINI_ARRAYSZ":
            fini_array_sz = int(tag.entry.d_val)
    if _array_tag_is_populated(has_init_array, init_array_sz):
        meta.has_init = True
    if _array_tag_is_populated(has_fini_array, fini_array_sz):
        meta.has_fini = True
