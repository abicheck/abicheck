# SPDX-License-Identifier: Apache-2.0
"""Additions that a rebuilt client selects in place of what it used.

They leave every old name and symbol alone, so an existing binary keeps
working. The same source compiles against the new header to another function:

* ``template <> int f<int>(int);`` replaces the instance a client made from the
  template's own definition ([temp.expl.spec]);
* list-initialization considers ``std::initializer_list`` constructors before
  any other ([over.match.list]), so ``X{3, 4}`` leaves ``X(int, int)``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from .constructor_replacement import constructed_class, copies_or_moves
from .overload_ambiguity import callable_key, is_scalar_type, resolved_spelling
from .template_declarations import finding

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.declarations import Function

__all__ = [
    "added_function_specializations",
    "added_list_constructors",
    "added_template_list_constructors",
]


def added_function_specializations(
    old: Mapping[str, str], new: Mapping[str, str]
) -> Iterator[Change]:
    """Specializations of what the old header let a client instantiate. Of a
    template it only declared, each one is a new function."""
    before, after = (
        keys.family_rows(table, keys.FUNCTION_SPECIALIZATION) for table in (old, new)
    )
    instantiable = keys.family_rows(old, keys.TEMPLATE_DEFINED)
    for symbol, template in sorted(after.items()):
        if symbol not in before and instantiable.get(template):
            yield finding(
                ChangeKind.FUNCTION_TEMPLATE_SPECIALIZATION_ADDED,
                symbol,
                f"An explicit specialization of {template} replaces the instance "
                "a client built from the template's definition",
                None,
                template,
            )


def _element(parameters: Sequence[str], aliases: Mapping[str, str]) -> str | None:
    """``T`` when the first of *parameters* is a ``std::initializer_list<T>`` or
    a reference to one ([dcl.init.list]). CastXML leaves the namespace out."""
    if not parameters:
        return None
    words = parameters[0].replace("&", " ").split()
    written = " ".join(w for w in words if w not in ("const", "volatile"))
    template, _, rest = resolved_spelling(written, aliases).partition("<")
    *scope, leaf = (part.strip() for part in template.split("::"))
    if leaf != "initializer_list" or scope not in ([], ["std"], ["", "std"]):
        return None
    return rest[: rest.rfind(">")].strip() or None


def _list_constructor(owner: str, symbol: str, parameters: Sequence[str]) -> Change:
    spelled = ", ".join(parameters)
    return finding(
        ChangeKind.INITIALIZER_LIST_CONSTRUCTOR_ADDED,
        symbol,
        f"{owner} gained the constructor ({spelled}), which {owner}{{...}} "
        "considers before every other",
        None,
        spelled,
    )


def added_template_list_constructors(
    old: Mapping[str, str], new: Mapping[str, str]
) -> Iterator[Change]:
    """The list constructors a class template gained."""
    before, after = (
        keys.family_rows(table, keys.TEMPLATE_FUNCTION) for table in (old, new)
    )
    classes = keys.family_rows(old, keys.TEMPLATE_CLASS)
    aliases: dict[str, dict[str, str]] = {}
    for alias, target in keys.family_rows(new, keys.TEMPLATE_ALIAS).items():
        owner, _, leaf = alias.rpartition("::")
        aliases.setdefault(owner, {})[leaf] = target
    for name, value in sorted(after.items()):
        owner, _, leaf = name.rpartition("::")
        if leaf != keys.CONSTRUCTOR or owner not in classes:
            continue
        members = aliases.get(owner, {})
        known = {_element(p, members) for p in _parameters(before.get(name, "[]"))}
        for parameters in _parameters(value):
            if (
                (element := _element(parameters, members)) is not None
                and element not in known
                and keys.mandatory_parameters(parameters[1:]) == 0
            ):
                yield _list_constructor(owner, name, parameters)


def _parameters(value: str) -> list[list[str]]:
    """The parameters of each overload of a ``template-function`` row."""
    return [parameters for _, parameters, _ in json.loads(value)]


def _constructors(side: AbiSnapshot) -> dict[str, list[tuple[Function, str | None]]]:
    """Per class, each constructor with the element of the list it takes."""
    out: dict[str, list[tuple[Function, str | None]]] = {}
    for function in side.declarations.functions:
        if (owner := constructed_class(function)) is not None:
            types = [p.type for p in function.params]
            element = _element(types, side.declarations.typedefs)
            out.setdefault(owner, []).append((function, element))
    return out


def _takes_no_list(
    owner: str,
    element: str,
    constructors: list[tuple[Function, str | None]],
    old: AbiSnapshot,
) -> bool:
    """Whether no ``owner{...}`` of the old header can turn to a list of
    *element*: braces held nothing or a copy, and a scalar is not a copy.

    A conversion function could make one of it, and hides that proof.
    """
    if any(f.params and not copies_or_moves(f, owner) for f, _ in constructors):
        return False
    enums = frozenset(e.name for e in old.declarations.enums)
    converts = any(
        "operator " in f.name and (callable_key(f) or "").rpartition("::")[0] == owner
        for f in old.declarations.functions
    )
    return not converts and is_scalar_type(element, old.declarations.typedefs, enums)


def added_list_constructors(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    """The list constructors an ordinary class gained."""
    if not (old.from_headers and new.from_headers):
        return
    classes = {
        r.qualified_name or r.name for r in old.declarations.types if not r.is_opaque
    }
    before = _constructors(old)
    for owner, constructors in sorted(_constructors(new).items()):
        if owner not in classes:
            continue
        previous = before.get(owner, [])
        known = {element for _, element in previous}
        for function, element in constructors:
            if (
                element is None
                or element in known
                or any(p.default is None for p in function.params[1:])
                or _takes_no_list(owner, element, previous, old)
            ):
                continue
            known.add(element)  # one constructor can have several symbols
            yield _list_constructor(
                owner, function.mangled, [p.type for p in function.params]
            )
