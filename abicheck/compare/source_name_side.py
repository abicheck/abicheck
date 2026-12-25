# SPDX-License-Identifier: Apache-2.0
"""One side of a source-name comparison (``compare/source_names``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model.source_name_table import family_rows
from .pattern_member_types import PatternAliases

if TYPE_CHECKING:
    from ..model.declarations import Function, Variable
    from ..model.entities import RecordType

__all__ = ["SourceNameSide"]


@dataclass(frozen=True)
class SourceNameSide:
    """One snapshot's table with the declarations it is read against."""

    table: Mapping[str, str]
    functions: Mapping[str, Function]
    types: Mapping[str, RecordType]
    variables: list[Variable]
    enums: frozenset[str]
    typedefs: Mapping[str, str]
    callables: Mapping[str, bool]
    exports: frozenset[str]
    contracts: Mapping[str, str]
    #: What an alias in a template pattern's signature names.
    aliases: PatternAliases
    #: Every entity the headers declare, by qualified name.
    declared: frozenset[str]
    #: Whether the backend recorded implicit members as functions.
    implicit_members: bool
    #: Names ``using std::X;`` declares; ``None`` when the side did not model them.
    std_reexports: frozenset[str] | None = None

    def rows(self, family: str) -> dict[str, str]:
        return family_rows(self.table, family)

    def declares(self, name: str) -> bool:
        """Whether the headers declare *name* as an entity of its own."""
        return name in self.types or name in self.typedefs or name in self.callables

    def derives(self, derived: str, base: str) -> bool:
        """Whether *derived* reaches *base* through its base-class records."""
        leaf, seen, pending = base.rsplit("::", 1)[-1], set(), [derived]
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            record = self.types.get(name)
            if record is None:
                scope = derived.rpartition("::")[0]
                record = self.types.get(f"{scope}::{name}" if scope else name)
            if record is None:
                continue
            facts = (record.bases_fact, record.virtual_bases_fact)
            for spelled in [b for f in facts if f is not None for b in f.value or ()]:
                bare = spelled.partition("<")[0]
                if bare.rsplit("::", 1)[-1] == leaf:
                    return True
                pending.append(spelled)
        return False
