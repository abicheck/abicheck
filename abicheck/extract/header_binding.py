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

"""The export-dependent annotation rules of header binding (ADR-097 D1, "A").

One rule, shared by the castxml and clang parsers: given what the header
says about a declaration (:class:`~abicheck.model.header_surface_inputs.
ExportLookup`) and one binary's :class:`~abicheck.model.header_surface_inputs.
ExportTable`, decide its ``visibility``, its export fact and whether its
public status is a contract judgement rather than an export observation.

No AST access: everything AST-derived is already in the lookup.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..model import Visibility
from ..model.export_index import ExportMatch, match_export
from ..model.header_surface_inputs import ExportLookup, ExportTable
from .surface_fact_producers import header_ast_surface_facts


@dataclass(frozen=True)
class BoundExport:
    visibility: Visibility
    #: ``None`` when nothing was looked up (header-only dump, or a lookup
    #: with no name to look up) -- distinct from a confirmed ``ABSENT``.
    exported: ExportMatch | None
    judged_public: bool

    def surface_facts(self, producer: str) -> dict[str, Any]:
        return header_ast_surface_facts(
            exported=self.exported,
            judged_public=self.judged_public,
            producer=producer,
        )


def export_visibility(lookup: ExportLookup, exports: ExportTable) -> Visibility:
    """The export-table answer: dynamic before static, each by candidate
    spelling first, then by bare name. With no binary at all, a public
    header declaration is public."""
    for table, found in (
        (exports.dynamic, Visibility.PUBLIC),
        (exports.static, Visibility.ELF_ONLY),
    ):
        if any(c in table for c in lookup.candidates):
            return found
        if lookup.bare_name and lookup.bare_name in table:
            return found
    if exports.no_binary_evidence:
        return Visibility.PUBLIC
    return Visibility.HIDDEN


def bind_export(lookup: ExportLookup, exports: ExportTable) -> BoundExport:
    resolved = export_visibility(lookup, exports)
    if resolved is Visibility.HIDDEN and lookup.public_without_export:
        resolved = Visibility.PUBLIC
    if exports.no_binary_evidence or not lookup.looked_up:
        return BoundExport(resolved, None, False)
    match = match_export(
        lookup.candidates,
        lookup.bare_name,
        dynamic=exports.dynamic,
        static=exports.static,
    )
    if match is ExportMatch.NAME_ALIAS and lookup.linker_spelling == lookup.bare_name:
        match = ExportMatch.DYNAMIC
    return BoundExport(
        resolved,
        match,
        resolved is Visibility.PUBLIC and match is ExportMatch.ABSENT,
    )
