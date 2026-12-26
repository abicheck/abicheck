# SPDX-License-Identifier: Apache-2.0
"""``static`` on a file-scope function is linkage, not a missing ``this``.

``Function.is_static`` carries both meanings. ``FUNC_STATIC_CHANGED`` is about
the implicit object argument of a class member. A free function has none, so
its ``static`` says only whether each client compiles its own copy:

* internal to external linkage: every built client already carries its copy;
* external to internal linkage: a break exactly when the old library exported
  the function, which ``compare/export_transition`` reports.
"""

from __future__ import annotations

from ..model.declarations import Function
from ..model.header_only_definition import is_free_function
from ..model.surface_facts import is_binary_exported, is_export_confirmed_absent

__all__ = ["staticness_differs"]


def staticness_differs(old: Function, new: Function) -> bool:
    """Whether a matched pair's ``static`` changed in a way that needs its own
    finding. External-to-internal linkage keeps one while the export evidence
    leaves the loss of the symbol undecided."""
    if old.is_static == new.is_static:
        return False
    if not (is_free_function(old) and is_free_function(new)):
        return True
    if old.is_static:
        return False
    export_settled = is_binary_exported(old) or (
        is_export_confirmed_absent(old) and old.is_inline
    )
    return not (export_settled and is_export_confirmed_absent(new))
