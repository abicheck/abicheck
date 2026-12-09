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

"""`SectionDTO` payloads without the DTO's freeze/thaw round trip.

A `SectionDTO` deep-freezes its payload and `to_dict()` deep-thaws it back:
right for a DTO that is kept, pure cost for one the snapshot loader or writer
builds and discards in the same statement -- two full copies of every
section, the graph section alone ~136 MB on oneDAL. These return the same
values with the same validation, one `canonical_form` pass each.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .canonical import (
    canonical_form,
    canonical_form_shared,
    input_is_owned,
    is_canonical_tree,
)
from .dto import SECTION_SCHEMA_VERSIONS, SectionDTO
from .guards import mapping as _mapping, required_field as _required_field
from .wire_extensions import unknown_must_understand

__all__ = ["current_section_payload", "section_dto_dict"]


def section_dto_dict(
    section_kind: str, payload: Mapping[str, Any], *, shared: bool = False
) -> dict[str, Any]:
    """``SectionDTO(section_kind, <current version>, payload).to_dict()``
    without the freeze/thaw round trip -- the write-side counterpart of
    `current_section_payload`.

    Same validation (the header through `SectionDTO` itself, the payload
    through `_mapping` and `canonical_form`) and the same value:
    ``_unfreeze(_freeze(canonical_form(p)))`` is ``canonical_form(p)``. The
    payload is a fresh canonical copy, so every value below the returned
    dict's top level is already in canonical form.

    *shared*: *payload* belongs to a document the caller serializes next and
    then drops, so the result may share its already-canonical structure
    (`canonical_form_shared`) instead of copying all of it.
    """
    header = SectionDTO(
        section_kind=section_kind,
        section_schema_version=SECTION_SCHEMA_VERSIONS[section_kind],
        payload={},
    )
    _mapping(payload, "payload")
    return {
        "section_kind": header.section_kind,
        "section_schema_version": header.section_schema_version,
        "payload": (canonical_form_shared if shared else canonical_form)(payload),
    }


def current_section_payload(
    raw: Mapping[str, Any], *, owned: bool | None = None
) -> tuple[str, dict[str, Any]] | None:
    """``(kind, SectionDTO.from_dict(raw).to_dict()["payload"])`` for a
    section already at its kind's current version, without building the
    frozen DTO; ``None`` when a migration applies (use the DTO path then).

    The same validation runs -- the header through `SectionDTO` itself, the
    payload through `_mapping` and `canonical_form` -- and the result is the
    same value: ``_unfreeze(_freeze(canonical_form(p)))`` is
    ``canonical_form(p)`` for the ``dict``/``list``/scalar trees
    `canonical_form` produces. What is skipped is the round trip itself, two
    full copies of every section on every load (~6 s of a ~30 s oneDAL
    baseline load) for a DTO the loader discards immediately. The returned
    payload is one the caller owns.

    *owned* (default: `canonical.input_is_owned()`, i.e. inside
    `canonical.owned_input`): *raw* belongs exclusively to this decode.
    Then a payload that is already canonical (`is_canonical_tree`, true of
    everything a canonical store wrote) is returned as-is instead of as a
    `canonical_form` copy -- equal by that check's own definition, and
    already the caller's to own. A payload that is not canonical is still
    copied and normalized, so a hand-edited document reads exactly as
    before.
    """
    _mapping(raw, "a section DTO")
    payload = _required_field(raw, "payload", "a section DTO")
    header = SectionDTO.from_dict(
        {
            "section_kind": _required_field(raw, "section_kind", "a section DTO"),
            "section_schema_version": _required_field(
                raw, "section_schema_version", "a section DTO"
            ),
            "payload": {},
        }
    )
    _mapping(payload, "payload")
    # ADR-062 D14: the single-file reader splits header carriers off first;
    # a directory package's section reaching here with an unknown
    # must-understand name is not current: the caller's DTO branch blocks
    # that section (`import_v1.export_legacy_sections`).
    if unknown_must_understand(
        raw.get("must_understand"), f"section {header.section_kind!r}"
    ):
        return None
    if header.section_schema_version != SECTION_SCHEMA_VERSIONS.get(
        header.section_kind
    ):
        return None
    if owned is None:
        owned = input_is_owned()
    if owned and type(payload) is dict and is_canonical_tree(payload):
        return header.section_kind, payload
    # The archive owns this JSON tree. If only a few records need
    # canonicalization, preserve every already-canonical subtree.
    canonical = canonical_form_shared(payload) if owned else canonical_form(payload)
    assert isinstance(canonical, dict)
    return header.section_kind, canonical
