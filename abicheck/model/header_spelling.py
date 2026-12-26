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

"""Both outcomes of castxml's extern-"C" spelling choice (ADR-097 step 3).

castxml guesses a C++ mangling for every global function and variable. Which
spelling a declaration is recorded under -- the guess or its bare name -- is
an export decision (``header_binding.bind_spelling``). The fields that follow
from the spelling (identity, linkage, the noexcept and pack-index lookups
keyed on it) need the AST, so the parser records them for both outcomes and
``bind()`` picks one without re-parsing.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .declarations import Function, Variable
from .fact import Fact
from .header_surface_inputs import SpellingLookup

if TYPE_CHECKING:
    from .identity import EntityId


@dataclass(frozen=True)
class FunctionSpelling:
    mangled: str
    is_extern_c: bool
    is_noexcept: bool | None
    ref_qualifier: str
    resolved_pack_index_return: str | None
    #: Per-parameter pack-index types; ``None`` leaves the parameters as built.
    param_pack_index_types: tuple[str | None, ...] | None
    entity_id: EntityId
    declared_extern_c: bool | None

    def apply(self, fn: Function) -> Function:
        params = fn.params
        if self.param_pack_index_types is not None:
            params = [
                replace(p, resolved_pack_index_type=t)
                for p, t in zip(params, self.param_pack_index_types, strict=True)
            ]
        noexcept = self.is_noexcept
        return replace(
            fn,
            mangled=self.mangled,
            is_extern_c=self.is_extern_c,
            declared_extern_c=self.declared_extern_c,
            is_noexcept=bool(noexcept),
            is_noexcept_fact=(
                Fact.not_collected() if noexcept is None else Fact.present(noexcept)
            ),
            ref_qualifier=self.ref_qualifier,
            resolved_pack_index_return=self.resolved_pack_index_return,
            params=params,
            entity_id=self.entity_id,
        )


@dataclass(frozen=True)
class VariableSpelling:
    mangled: str
    entity_id: EntityId

    def apply(self, var: Variable) -> Variable:
        return replace(var, mangled=self.mangled, entity_id=self.entity_id)


@dataclass(frozen=True)
class SpellingChoice:
    """One declaration's spelling decision: the lookup the rule reads and the
    declaration's spelling-dependent fields under each outcome."""

    lookup: SpellingLookup
    as_guessed: FunctionSpelling | VariableSpelling
    as_bare: FunctionSpelling | VariableSpelling

    def pick(self, bare: bool) -> FunctionSpelling | VariableSpelling:
        return self.as_bare if bare else self.as_guessed
