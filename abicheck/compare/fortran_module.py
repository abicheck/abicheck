# SPDX-License-Identifier: Apache-2.0
"""Compare named imports in Fortran compiler modules."""

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot


@registry.detector("fortran_module")
def _diff_fortran_module(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.fortran_module, new.fortran_module
    if before is None or after is None:
        return []
    old_imports = {f"{before.name}::{name}" for name in before.imports}
    new_imports = {f"{after.name}::{name}" for name in after.imports}
    return [
        make_change(kind, symbol=name)
        for kind, names in (
            (ChangeKind.FORTRAN_MODULE_NAME_REMOVED, old_imports - new_imports),
            (ChangeKind.FORTRAN_MODULE_NAME_ADDED, new_imports - old_imports),
        )
        for name in sorted(names)
    ]
