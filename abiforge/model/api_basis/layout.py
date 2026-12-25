"""Records, bases, virtual tables, enums and free functions a client uses.

Most classes of this family already had an operator, but on a seed whose
client never touches the edited entity. Each fixture here comes with a client
that does what the edit is about: it reads the member, derives from the class,
passes the enumerator. The four modules
below hold them by construct; the matching proofs are ``AbiLean.ApiBasis.Layout``.
"""

from __future__ import annotations

from abiforge.model.api_basis import (
    layout_classes,
    layout_enums,
    layout_functions,
    layout_records,
)
from abiforge.model.api_basis.core import Family

_PARTS = (layout_records, layout_classes, layout_enums, layout_functions)

FAMILIES: tuple[Family, ...] = (
    Family(
        "cxx_layout",
        "ly",
        "c++",
        {name: f for part in _PARTS for name, f in part.FIXTURES.items()},
        tuple(e for part in _PARTS for e in part.EDITS),
    ),
)
