# SPDX-License-Identifier: Apache-2.0
"""Whether every library declaration that names an alias of a template was
compared with the alias replaced by its target.

An alias template, or a typedef in a class template, is no part of a binary.
Its new target still breaks a built client wherever the library and the client
exchange the type it names. The records show that only when they spell the
target: the clang header backend records ``V<int> f()`` as written, equal on
both sides whatever ``V`` names. So a retargeted alias is a source break only
when no old declaration leaves such a use unresolved. An Itanium symbol names
the resolved types of its parameters, so a parameter of a mangled function
needs no other proof.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Protocol

from ..model import source_name_table as keys
from ..model.export_entity_name import entity_name_components
from ..model.surface_facts import (
    is_export_confirmed_absent,
    is_export_table_only_record,
)
from .template_declarations import record_name
from .type_name_boundary import occurs_as_identifier

if TYPE_CHECKING:
    from ..model.declarations import Function, Variable
    from ..model.entities import RecordType

__all__ = ["AliasSide", "instance_unmatched", "unresolved_alias_use"]


class AliasSide(Protocol):
    @property
    def functions(self) -> Mapping[str, Function]: ...

    @property
    def types(self) -> Mapping[str, RecordType]: ...

    @property
    def variables(self) -> list[Variable]: ...

    @property
    def typedefs(self) -> Mapping[str, str]: ...

    def rows(self, family: str) -> dict[str, str]: ...


def instance_unmatched(old: AliasSide, new: AliasSide, template: str) -> bool:
    """Whether the old headers declare an instance of the function template
    *template*, or of a member of a class template, that the library may export
    and the new headers no longer declare. No record then compares its types."""
    for symbol, function in old.functions.items():
        if is_export_table_only_record(function) or is_export_confirmed_absent(
            function
        ):
            continue
        parsed = entity_name_components(symbol)
        if (
            parsed is not None
            and parsed.template_positions
            and "::".join(parsed.components) == template
        ):
            after = new.functions.get(symbol)
            if after is None or is_export_table_only_record(after):
                return True
    return False


def _leaf(name: str) -> str:
    return name.rpartition("::")[2]


def _spellings(side: AliasSide) -> Iterable[tuple[str, str]]:
    yield from side.typedefs.items()
    yield from side.rows(keys.TEMPLATE_ALIAS).items()


def _words(side: AliasSide, alias: str) -> frozenset[str]:
    """The leaf of *alias* and of every alias that is spelled with it."""
    words = {_leaf(alias)}
    pending = {_leaf(name): text for name, text in _spellings(side)}
    while found := {
        leaf
        for leaf, text in pending.items()
        if leaf not in words and any(occurs_as_identifier(w, text) for w in words)
    }:
        words |= found
    return frozenset(words)


def _names(words: frozenset[str]) -> Callable[[str | None], bool]:
    return lambda text: any(occurs_as_identifier(w, text or "") for w in words)


def _record_types(record: RecordType) -> Iterable[str]:
    yield from (field.type for field in record.fields)
    for fact in (record.bases_fact, record.virtual_bases_fact):
        yield from (fact.value or ()) if fact is not None else ()


def _mangled(function: Function) -> bool:
    return entity_name_components(function.mangled) is not None


def unresolved_alias_use(old: AliasSide, new: AliasSide, alias: str) -> str | None:
    """An old declaration that names *alias* where a built client could meet
    its new target unreported, or ``None`` when there is none."""
    names = _names(_words(old, alias))
    templates = old.rows(keys.TEMPLATE_FUNCTION)
    for function in old.functions.values():
        qualified = record_name(function)
        if is_export_table_only_record(function) or is_export_confirmed_absent(
            function
        ):
            continue
        if not function.is_extern_c and not _mangled(function):
            if qualified in templates:
                continue  # the pattern's own record; its row is read below
        if names(function.return_type) or (
            not _mangled(function) and any(names(p.type) for p in function.params)
        ):
            return qualified or function.name
    for variable in old.variables:
        if names(variable.type) and not is_export_confirmed_absent(variable):
            return variable.name
    for name, record in old.types.items():
        if any(map(names, _record_types(record))):
            return name
    for family in (keys.TEMPLATE_CLASS, keys.TEMPLATE_SPECIALIZATIONS):
        for name, value in old.rows(family).items():
            if names(value):
                return name
    for name, value in templates.items():
        if any(
            names(result) or any(map(names, parameters))
            for result, parameters, _ in json.loads(value)
        ) and instance_unmatched(old, new, name):
            return name
    return None
