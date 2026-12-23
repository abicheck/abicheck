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

"""How many symbols one library side exports.

The denominator every report format divides breaking findings by
(``DiffResult.old_symbol_count``): JSON's and Markdown's
``binary_compatibility_pct``/``affected_pct`` and HTML's "/ N exported
symbols" headline all read this one number.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .export_index import (
    ExportTableState,
    build_raw_export_indexes,
    pe_export_ids_with_ordinal_placeholder,
    snapshot_export_table_state,
)
from .surface_facts import is_abi_visible

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot

__all__ = ["exported_symbol_count"]


def exported_symbol_count(snap: AbiSnapshot) -> int | None:
    """*snap*'s exported symbol count, or ``None`` when there is none to count.

    A completely read export table *is* the answer: its distinct symbols,
    whatever the headers declare. Declarations are not a substitute for it,
    because a header parse also models members nothing emits (a trivial copy
    constructor, an implicit destructor), and debug info misses exports with
    no declaration at all (a vtable, a typeinfo name).

    Without one -- a header-only snapshot, or a table that was only partly
    read, whose entry count would understate the library -- the ABI-visible
    declarations are the best count available, as they were before.
    """
    if snapshot_export_table_state(snap) is ExportTableState.READ:
        names: set[str] = set()
        for index in build_raw_export_indexes(snap):
            # Only a PE entry can be nameless (export by ordinal).
            names |= pe_export_ids_with_ordinal_placeholder(index)
        return len(names) or None
    declarations = snap.declarations
    count = sum(is_abi_visible(f) for f in declarations.functions) + sum(
        is_abi_visible(v) for v in declarations.variables
    )
    return count or None
