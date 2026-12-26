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
"""Read an older snapshot's throwing destructors as not observed.

A destructor declared without an exception specification is non-throwing
unless a subobject's destructor may throw ([except.spec]/8). Clang's AST
leaves that specification out, and the header readers built on it (clang,
hybrid, and castxml through its clang join) once stored such a destructor as
``is_noexcept=False``, the same value a written ``noexcept(false)`` has. They
now store the deduced ``True``, so an unchanged destructor would compare as
"noexcept added".

The change landed inside extractor generation 150, whose stamp therefore does
not tell the two apart. The same readers began recording the source names
(``AbiSnapshot.cxx_source_names``) in the same commit, so a snapshot of that
generation without them is read as holding the old value: a dump that names no
public header has none either, and cannot be told from it. A later generation
always deduces. An old snapshot's ``False`` destructors load as not observed: the
noexcept detector declines them and the assurance rollup names the gap.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .castxml_noexcept_migration import CASTXML_NOEXCEPT_GENERATION
from .extension_fact_catalog import CXX_SOURCE_NAMES
from .reader_compatibility import GENERATION_DRIFT_NOTICE_MARKER
from .wire_extensions import WireExtensions

__all__ = ["migrate_destructor_noexcept"]

#: The last generation whose readers may have left the specification out.
_LAST_UNDEDUCED_GENERATION = 150

_PRODUCERS = frozenset({"clang", "hybrid", "castxml"})


def _states_source_names(carried: WireExtensions | None) -> bool:
    if carried is None:
        return False
    extras = carried.header_extras.get(CXX_SOURCE_NAMES.section) or {}
    return CXX_SOURCE_NAMES.name in (extras.get("extensions") or {})


def _is_undeduced(entry: Any) -> bool:
    return (
        isinstance(entry, Mapping)
        and entry.get("is_noexcept", False) is False
        and str(entry.get("name", "")).rsplit("::", 1)[-1].startswith("~")
    )


def migrate_destructor_noexcept(
    document: dict[str, Any],
    extractor_generation: int,
    carried: WireExtensions | None,
) -> tuple[dict[str, Any], list[str]]:
    """*document* with the ``False`` destructor specifications of a reader
    that did not deduce them read as unknown; never mutated in place.
    *carried* holds the extension facts the document was stored with. A
    castxml document of a generation that recorded no specification at all is
    :mod:`.castxml_noexcept_migration`'s, which covers its destructors too."""
    functions = document.get("functions")
    producer = document.get("ast_producer")
    if (
        producer not in _PRODUCERS
        or extractor_generation > _LAST_UNDEDUCED_GENERATION
        or (
            producer == "castxml" and extractor_generation < CASTXML_NOEXCEPT_GENERATION
        )
        or not isinstance(functions, list)
        or _states_source_names(carried)
    ):
        return document, []
    count = sum(map(_is_undeduced, functions))
    if not count:
        return document, []
    lowered = [
        {**entry, "is_noexcept": None} if _is_undeduced(entry) else entry
        for entry in functions
    ]
    return {**document, "functions": lowered}, [
        f"read {count} stored destructor noexcept value(s) as not observed: "
        f"the snapshot was {GENERATION_DRIFT_NOTICE_MARKER} extractor "
        "semantics (a destructor without an exception specification was "
        "recorded as throwing); re-dump the baseline to drop this migration"
    ]
