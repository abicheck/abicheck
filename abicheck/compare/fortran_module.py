# SPDX-License-Identifier: Apache-2.0
"""Compare source declarations in Fortran compiler modules."""

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.fortran_module import FortranModule
from ..model.snapshot import AbiSnapshot


@registry.detector("fortran_module")
def _diff_fortran_module(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.fortran_module, new.fortran_module
    if before is None or after is None:
        return []
    old_imports = {f"{before.name}::{name}" for name in before.imports}
    new_imports = {f"{after.name}::{name}" for name in after.imports}
    names = [
        make_change(kind, symbol=name)
        for kind, names in (
            (ChangeKind.FORTRAN_MODULE_NAME_REMOVED, old_imports - new_imports),
            (ChangeKind.FORTRAN_MODULE_NAME_ADDED, new_imports - old_imports),
        )
        for name in sorted(names)
    ]
    return names + _diff_integer_parameters(before, after)


def _diff_integer_parameters(
    before: FortranModule, after: FortranModule
) -> list[Change]:
    if before.name != after.name:
        return []
    old = {parameter.name: parameter for parameter in before.integer_parameters}
    new = {parameter.name: parameter for parameter in after.integer_parameters}
    return [
        make_change(
            ChangeKind.CONSTANT_CHANGED,
            symbol=f"{before.name}::{name}",
            name=f"{before.name}::{name}",
            old=f"{old[name].value}_{old[name].kind}",
            new=f"{new[name].value}_{new[name].kind}",
        )
        for name in sorted(old.keys() & new.keys())
        if old[name] != new[name]
    ]
