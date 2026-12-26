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

"""How evidence records an export that a public header declares non-public.

A private or protected member of a public class can be exported: the library
defines it out of line. No public declaration maps to that export, but the
header does declare it. The source linker records it under
``non_public_symbol_to_reason`` with :data:`NON_PUBLIC_MEMBER`, and the source
graph repeats the reason on the ``binary_symbol`` node. The comparisons read
both here, so that they do not report the export as lost.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .source_graph import SourceGraphSummary

#: The reason recorded for an export that is a private or protected member.
NON_PUBLIC_MEMBER = "non_public_member"
#: The ``binary_symbol`` node attribute that carries the reason.
EXPORT_REASON_ATTR = "non_public_reason"


def non_public_member_exports(mappings: Mapping[str, Any]) -> set[str]:
    """The exports a linked source surface attributes to non-public members."""
    reasons = mappings.get("non_public_symbol_to_reason", {})
    return {sym for sym, reason in reasons.items() if reason == NON_PUBLIC_MEMBER}


def non_public_member_nodes(graph: SourceGraphSummary) -> set[str]:
    """The ``binary_symbol`` node ids of the same exports in a source graph."""
    return {
        n.id
        for n in graph.nodes
        if n.kind == "binary_symbol"
        and n.attrs.get(EXPORT_REASON_ATTR) == NON_PUBLIC_MEMBER
    }
