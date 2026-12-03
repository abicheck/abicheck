# SPDX-License-Identifier: Apache-2.0
"""An exact return identity observed in a contextual initializer."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .declarations import Function

CLANG_CONTEXTUAL_RETURN = "clang-contextual-return"


def contextual_return_spelling(function: Function) -> str | None:
    """Read the complete return specialization when the compiler confirmed it."""
    identities = function.return_type_identities_fact
    if (
        identities is not None
        and identities.producer == CLANG_CONTEXTUAL_RETURN
        and identities.is_present
        and identities.value
        and len(identities.value) == 1
    ):
        return identities.value[0]
    return None
