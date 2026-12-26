# SPDX-License-Identifier: Apache-2.0
"""C and C++ constructs a library's debug info had no way to record."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot

__all__ = [
    "ATOMIC",
    "ATOMIC_TYPEDEFS",
    "DEFINITIONS",
    "FRONT_END",
    "DEBUG_VOCABULARY_KEY",
    "NAMESPACE",
    "RVALUE_REFERENCE",
    "vocabulary_gaps",
    "without_scopes",
]

ATOMIC = "atomic"
#: Atomic types are recorded, but not every typedef of one.
ATOMIC_TYPEDEFS = "atomic-typedefs"
RVALUE_REFERENCE = "rvalue-reference"
NAMESPACE = "namespace"
#: Some units describe no types: one missing here may still be in the library.
DEFINITIONS = "definitions"
#: Types as an optimizer knows them: no template arguments, no ``class``.
FRONT_END = "front-end-types"

#: The ``dump_provenance`` key the DWARF extractor records the gaps under.
DEBUG_VOCABULARY_KEY = "debug_vocabulary_gaps"


_SCOPE = re.compile(r"(?:\b[A-Za-z_]\w*::)+(?=[A-Za-z_])")


def without_scopes(spelling: str) -> str:
    """*spelling* as a producer with no word for a namespace writes it."""
    return _SCOPE.sub("", spelling)


def vocabulary_gaps(snap: AbiSnapshot) -> frozenset[str]:
    """The constructs *snap*'s debug info writes as something else."""
    found = (snap.dump_provenance or {}).get(DEBUG_VOCABULARY_KEY, ())
    return frozenset(found) if isinstance(found, (list, tuple)) else frozenset()
