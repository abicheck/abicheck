"""Declaration edits a public header makes, one fixture and one edit per class.

``core`` holds the types, each family module its fixtures and edits.
``FAMILIES`` is every family; ``abiforge.model.seeds`` turns each into a gated
seed, ``abiforge.operators.api_basis`` its edits into operators, and
``abiforge.run.consumers`` its fixtures into one client.
"""

from __future__ import annotations

from abiforge.model.api_basis import (
    constants,
    ctypes,
    language,
    layout,
    methods,
    names,
    special,
    templates,
)
from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

FAMILIES: tuple[Family, ...] = (
    *methods.FAMILIES,
    *special.FAMILIES,
    *constants.FAMILIES,
    *ctypes.FAMILIES,
    *templates.FAMILIES,
    *names.FAMILIES,
    *layout.FAMILIES,
    *language.FAMILIES,
)

__all__ = ["FAMILIES", "ApiEdit", "Family", "Fixture"]
