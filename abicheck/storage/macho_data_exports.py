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
"""Hold a Mach-O data export as a variable.

The header-free Mach-O dump once stored every export as a function, vtables and
typeinfo included. A dump with headers holds the same exports as variables, so
one library compared with itself read as "function became an object". The export
table is stored beside the declarations, so an older snapshot is corrected from
its own content, whatever extractor generation wrote it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.declarations import Function, Variable
from ..model.surface_facts import EXPORT_STUB_TYPE

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

__all__ = ["hold_macho_data_exports_as_variables"]

#: Itanium special names of objects. An older snapshot marks the ones its
#: linker put in ``__TEXT,__const`` as code.
_OBJECTS = ("_ZTV", "_ZTT", "_ZTI", "_ZTS")


def hold_macho_data_exports_as_variables(snap: AbiSnapshot) -> None:
    """Move each function that only the export table names, and whose export is
    data, to the variables. A declaration that a header or debug information
    gave has a return type, so it stays."""
    if snap.macho is None:
        return
    code = {e.name for e in snap.macho.exports if not e.is_data}
    data = {
        e.name
        for e in snap.macho.exports
        if e.name.startswith(_OBJECTS) or (e.is_data and e.name not in code)
    }
    store = snap.declarations
    moved = [
        fn
        for fn in store.functions
        if fn.mangled in data
        and fn.name == fn.mangled
        and fn.return_type == EXPORT_STUB_TYPE
    ]
    if not moved:
        return
    gone = set(map(id, moved))
    known = {var.mangled for var in store.variables}
    store.functions = [fn for fn in store.functions if id(fn) not in gone]
    store.variables = [
        *store.variables,
        *(_variable(fn) for fn in moved if fn.mangled not in known),
    ]
    snap.invalidate_indexes()


def _variable(fn: Function) -> Variable:
    return Variable(
        name=fn.name,
        mangled=fn.mangled,
        type=EXPORT_STUB_TYPE,
        visibility=fn.visibility,
        elf_binding=fn.elf_binding,
        elf_binding_fact=fn.elf_binding_fact,
        elf_visibility=fn.elf_visibility,
        declared_in_headers_fact=fn.declared_in_headers_fact,
        in_public_contract_fact=fn.in_public_contract_fact,
        binary_exported_fact=fn.binary_exported_fact,
    )
