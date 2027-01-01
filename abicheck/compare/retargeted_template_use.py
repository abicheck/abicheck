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
needs no other proof, unless the function is itself an instance of a template.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Protocol

from ..model import source_name_table as keys
from ..model.export_entity_name import entity_name_components
from ..model.surface_facts import (
    is_export_confirmed_absent,
    is_export_table_only_record,
)
from .detection_memo import memoized
from .template_declarations import record_name
from .type_name_boundary import identifiers, is_identifier, occurs_as_identifier

if TYPE_CHECKING:
    from ..model.declarations import Function, Variable
    from ..model.entities import RecordType

__all__ = [
    "AliasSide",
    "instance_unmatched",
    "is_template_instance",
    "unresolved_alias_use",
]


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


def is_template_instance(function: Function) -> bool:
    """Whether *function* itself has template arguments. Its symbol then states
    its type in terms of the template's parameters: ``typename Tr<T>::V``."""
    parsed = entity_name_components(function.mangled)
    return parsed is not None and len(parsed.components) - 1 in (
        parsed.template_positions
    )


def _exported_instances(side: AliasSide, template: str) -> Iterable[Function]:
    """The instances of the function template *template*, or of a member of a
    class template, that *side*'s headers declare and its library may export."""
    return memoized(
        "exported_template_instances",
        side,
        None,
        lambda: _instances_by_template(side),
    ).get(template, ())


def _instances_by_template(side: AliasSide) -> dict[str, list[Function]]:
    found: dict[str, list[Function]] = {}
    for symbol, function in side.functions.items():
        if is_export_table_only_record(function) or _only_a_copy(function):
            continue
        parsed = entity_name_components(symbol)
        if parsed is not None and parsed.template_positions:
            found.setdefault("::".join(parsed.components), []).append(function)
    return found


def _only_a_copy(function: Function) -> bool:
    """Whether a client can only run its own copy of *function*. The library's
    overrider of a virtual one is reached without a symbol."""
    return is_export_confirmed_absent(function) and not function.is_virtual


def instance_unmatched(old: AliasSide, new: AliasSide, template: str) -> bool:
    """Whether the old library may export an instance of *template* that the new
    headers no longer declare. No record then compares its types."""
    for function in _exported_instances(old, template):
        after = new.functions.get(function.mangled)
        if after is None or is_export_table_only_record(after):
            return True
    return False


def _leaf(name: str) -> str:
    return name.rpartition("::")[2]


def _members(specializations: str) -> Iterator[tuple[str, str, str]]:
    """``(kind, name, spelled type)`` of each member in a
    ``TEMPLATE_SPECIALIZATIONS`` row."""
    for body in keys.decode_mapping(specializations).values():
        yield from keys.specialization_members(body)


def _spellings(side: AliasSide) -> Iterable[tuple[str, str]]:
    yield from side.typedefs.items()
    yield from side.rows(keys.TEMPLATE_ALIAS).items()
    for value in side.rows(keys.TEMPLATE_SPECIALIZATIONS).values():
        for kind, name, spelled in _members(value):
            if kind == "type":
                yield name, spelled


def _words(side: AliasSide, alias: str) -> frozenset[str]:
    """The leaf of *alias* and of every alias that is spelled with it."""
    spelled_with = memoized(
        "aliases_spelled_with", side, None, lambda: _leaves_by_identifier(side)
    )
    words = {_leaf(alias)}
    frontier = list(words)
    while frontier:
        word = frontier.pop()
        if is_identifier(word):
            found = spelled_with.get(word, set())
        else:  # a leaf cut from template arguments (``Tr<a::b>`` -> ``b>``)
            found = {
                _leaf(name)
                for name, text in _spellings(side)
                if occurs_as_identifier(word, text)
            }
        frontier += found - words
        words |= found
    return frozenset(words)


def _leaves_by_identifier(side: AliasSide) -> dict[str, set[str]]:
    """The leaves of the aliases whose spelling contains each identifier."""
    found: dict[str, set[str]] = {}
    # Classes that have an alias of one name each spell it differently.
    for leaf, text in {(_leaf(name), text) for name, text in _spellings(side)}:
        for word in identifiers(text):
            found.setdefault(word, set()).add(leaf)
    return found


def _names(words: frozenset[str]) -> Callable[[str | None], bool]:
    whole = frozenset(filter(is_identifier, words))
    cut = words - whole

    def names(text: str | None) -> bool:
        return text is not None and (
            not whole.isdisjoint(identifiers(text))
            or any(occurs_as_identifier(w, text) for w in cut)
        )

    return names


def _record_types(record: RecordType) -> Iterable[str]:
    yield from (field.type for field in record.fields)
    for fact in (record.bases_fact, record.virtual_bases_fact):
        yield from (fact.value or ()) if fact is not None else ()


def _uses(names: Callable[[str | None], bool], specializations: str) -> bool:
    """Whether a body in this row spells a type with it. An alias a
    specialization declares is no use of itself."""
    return any(
        kind != "type" and names(spelled)
        for kind, _, spelled in _members(specializations)
    )


def _mangled(function: Function) -> bool:
    return entity_name_components(function.mangled) is not None


def unresolved_alias_use(old: AliasSide, new: AliasSide, alias: str) -> str | None:
    """An old declaration that names *alias* where a built client could meet
    its new target unreported, or ``None`` when there is none."""
    names = _names(_words(old, alias))
    templates = old.rows(keys.TEMPLATE_FUNCTION)
    for function in old.functions.values():
        qualified = record_name(function)
        if is_export_table_only_record(function) or _only_a_copy(function):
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
    for family in (
        keys.TEMPLATE_CLASS,
        keys.TEMPLATE_SPECIALIZATIONS,
        keys.TEMPLATE_VIRTUAL,
    ):
        for name, value in old.rows(family).items():
            if names(value) and (
                family != keys.TEMPLATE_SPECIALIZATIONS or _uses(names, value)
            ):
                return name
    for name, value in templates.items():
        if names(value) and (
            instance_unmatched(old, new, name)
            or any(map(is_template_instance, _exported_instances(old, name)))
        ):
            return name
    return None
