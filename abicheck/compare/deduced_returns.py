# SPDX-License-Identifier: Apache-2.0
"""Whether an instance the library compiled may return another type because its
return type is deduced.

``extern template struct A<int>;`` lets a client call the library's
``A<int>::get``. With ``auto get() const`` its type comes from the body, and
neither the declaration nor the symbol states it.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..model import source_name_table as keys
from ..model.declarations import Function
from ..model.export_entity_name import entity_name_components
from .type_name_boundary import occurs_as_identifier

__all__ = ["deduced_return_may_differ"]


def deduced_return_may_differ(
    function: Function,
    old: Mapping[str, str] | None,
    new: Mapping[str, str] | None,
) -> bool:
    """Whether *function*, an old template instance, has a deduced return type
    and no proof that both headers give its template the same bodies. The tables
    are the two sides' source names."""
    if not occurs_as_identifier("auto", function.return_type or ""):
        return False
    parsed = entity_name_components(function.mangled)
    if parsed is None or not parsed.template_positions:
        return False
    row = keys.TEMPLATE_BODIES + "::".join(parsed.components)
    body = (old or {}).get(row)
    return body is None or body != (new or {}).get(row)
