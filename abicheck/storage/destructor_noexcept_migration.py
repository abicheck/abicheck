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
(``AbiSnapshot.cxx_source_names``) in the same commit, so a snapshot without
them holds the old value. Its ``False`` destructors load as not observed: the
noexcept detector declines them and the assurance rollup names the gap.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .reader_compatibility import GENERATION_DRIFT_NOTICE_MARKER

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["migrate_destructor_noexcept"]

_PRODUCERS = frozenset({"clang", "hybrid", "castxml"})


def migrate_destructor_noexcept(snap: AbiSnapshot) -> None:
    """Mark *snap*'s ``False`` destructor specifications not collected when
    its reader did not deduce them yet. Runs on load, after the extension
    facts are restored."""
    if (
        not snap.from_headers
        or snap.ast_producer not in _PRODUCERS
        or snap.cxx_source_names is not None
    ):
        return
    from ..model import Fact, FactStatus

    count = 0
    for fn in snap.declarations.functions:
        fact = fn.is_noexcept_fact
        if (
            fn.name.rsplit("::", 1)[-1].startswith("~")
            and fact is not None
            and fact.status is FactStatus.PRESENT
            and fact.value is False
        ):
            fn.is_noexcept_fact = Fact.not_collected()
            count += 1
    if count:
        snap.load_notices = (
            *snap.load_notices,
            f"read {count} stored destructor noexcept value(s) as not observed: "
            f"the snapshot was {GENERATION_DRIFT_NOTICE_MARKER} extractor "
            "semantics (a destructor without an exception specification was "
            "recorded as throwing); re-dump the baseline to drop this migration",
        )
