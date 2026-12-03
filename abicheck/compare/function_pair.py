# SPDX-License-Identifier: Apache-2.0
"""Compare a matched function with its signature and export evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import export_transition as _export_transition
from .function_signature import (
    FunctionSignatureIndex,
    function_signature_changes,
    function_signature_index,
)

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot


def compare_function_pair(
    mangled: str,
    f_old: Function,
    f_new: Function,
    *,
    params_unconfirmed: bool = False,
    is_llp64: bool = False,
    signatures: tuple[FunctionSignatureIndex, FunctionSignatureIndex] | None = None,
    old_snapshot: AbiSnapshot | None = None,
) -> list[Change]:
    """Compare the matched declarations through their IR views when available.

    A one-off comparison projects each signature from its declaration.
    Export-table-only declarations have no comparable signature.
    """
    if _export_transition.requires_export_only_comparison(f_old, f_new):
        return _export_transition.check_function(mangled, f_old, f_new)
    if signatures is None:
        signatures = (
            function_signature_index(None, [f_old]),
            function_signature_index(None, [f_new]),
        )
    changes = function_signature_changes(
        mangled,
        f_old.name,
        signatures[0].signature_for(f_old),
        signatures[1].signature_for(f_new),
        entity_id=f_old.entity_id or f_new.entity_id,
        params_unconfirmed=params_unconfirmed,
        is_llp64=is_llp64,
        old_declaration=(f_old, old_snapshot),
    )
    changes.extend(_export_transition.check_function(mangled, f_old, f_new))
    return _export_transition.regrade_unexported_params(changes, f_old, f_new)
