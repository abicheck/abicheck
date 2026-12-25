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
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from .constructor_replacement import constructed_class, copies_or_moves
from .overload_ambiguity import callable_key, is_scalar_type, resolved_spelling
from .scope_names import finding
from .special_member_owner import owner_names
from .template_instance_absence import member_owner
from .template_parameters import narrows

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
    for symbol, specialized in sorted(after.items()):
        template, deleted, member_class = keys.specialized_name(specialized)
        if symbol in before or not instantiable.get(template):
            continue
        shown = template.replace(keys.CONSTRUCTOR, "constructor")
        if deleted:
            kind = ChangeKind.DELETED_OVERLOAD_ADDED
            text = (
                f"The specialization {symbol} of {shown} was deleted: a call that "
                "instantiated the template no longer compiles"
            )
        elif member_class:
            kind = ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED
            text = (
                f"Specialization {symbol} was added: it replaces the member class "
                "a client instantiated"
            )
        else:
            kind = ChangeKind.FUNCTION_TEMPLATE_SPECIALIZATION_ADDED
            text = (
                f"An explicit specialization of {shown} replaces the instance a "
                "client built from the template's definition"
            )
        yield finding(kind, symbol, text, None, shown)


def _element(parameters: Sequence[str], aliases: Mapping[str, str]) -> str | None:
    """``T`` when the first of *parameters* is a ``std::initializer_list<T>`` or
    a reference to one ([dcl.init.list]). CastXML leaves the namespace out."""
    if not parameters:
        return None
    written = resolved_spelling(_unqualified(parameters[0]), aliases)
    template, _, rest = written.partition("<")
    *scope, leaf = (part.strip() for part in template.split("::"))
    if leaf != "initializer_list" or scope not in ([], ["std"], ["", "std"]):
        return None
    return rest[: rest.rfind(">")].strip() or None


def _unqualified(spelled: str) -> str:
    """*spelled* without a reference and its qualifiers."""
    words = spelled.replace("&", " ").split()
    return " ".join(w for w in words if w not in ("const", "volatile"))


def _rejects(element: str, old: Iterable[tuple[Sequence[str], int]]) -> bool:
    """Whether a list of *element* takes over braces that hold a call of an
    *old* constructor, ``(parameter types, how many are mandatory)``, and then
    rejects an argument it would narrow."""
    for parameters, mandatory in old:
        lost = False
        for count, spelled in enumerate(parameters, 1):
            narrowed = narrows(element, _unqualified(spelled))
            if narrowed is None:
                break  # may not convert at all: the list is no candidate
            lost |= narrowed
            if lost and count >= mandatory:
                return True
    return False


def _list_constructor(
    owner: str,
    symbol: str,
    parameters: Sequence[str],
    element: str,
    old: Iterable[tuple[Sequence[str], int]],
) -> Change:
    spelled = ", ".join(parameters)
    change = finding(
        ChangeKind.INITIALIZER_LIST_CONSTRUCTOR_ADDED,
        symbol,
        f"{owner} gained the constructor ({spelled}), which {owner}{{...}} "
        "considers before every other",
        None,
        spelled,
    )
    if _rejects(element, old):
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = "initializer_list_constructor_added.narrowing"
        change.modulation_reason = (
            f"An argument an old constructor takes narrows to {element}: braces "
            "that hold one no longer compile."
        )
    return change


def added_template_list_constructors(
    old: Mapping[str, str], new: Mapping[str, str]
) -> Iterator[Change]:
    """The list constructors a class template gained, and the constructor
    templates an ordinary class did."""
    before, after = (
        keys.family_rows(table, keys.TEMPLATE_FUNCTION) for table in (old, new)
    )
    # An ordinary class can have a constructor template.
    classes = {
        name
        for family in (keys.TEMPLATE_CLASS, keys.SPECIAL_MEMBERS)
        for name in keys.family_rows(old, family)
    }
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
                yield _list_constructor(
                    owner,
                    name,
                    parameters,
                    element,
                    [
                        (
                            [keys.parameter_marks(p)[0] for p in ps],
                            keys.mandatory_parameters(ps),
                        )
                        for ps in _parameters(before.get(name, "[]"))
                    ],
                )


def _parameters(value: str) -> list[list[str]]:
    """The parameters of each overload of a ``template-function`` row."""
    return [parameters for _, parameters, _ in json.loads(value)]


def _leaf(key: str | None) -> str:
    return (key or "").rpartition("::")[2]


def _written_specializations(side: AbiSnapshot) -> set[str]:
    """``A<int>`` for each explicit specialization, without spaces."""
    return {
        "".join(f"{name}<{arguments}>".split())
        for name, value in keys.family_rows(
            side.cxx_source_names or {}, keys.TEMPLATE_SPECIALIZATIONS
        ).items()
        for arguments in keys.decode_mapping(value)
        if not keys.is_partial(arguments)
    }


def _constructors(
    side: AbiSnapshot, specialized: Collection[str]
) -> dict[str, list[tuple[Function, str | None]]]:
    """Per class, each constructor with the element of the list it takes. Of the
    instances of a template, only the *specialized* ones have their own."""
    out: dict[str, list[tuple[Function, str | None]]] = {}
    named = owner_names(side)
    for function in side.declarations.functions:
        owner = named(constructed_class(function))
        if specialized and _leaf(callable_key(function)) == keys.CONSTRUCTOR:
            instance = member_owner(function.mangled)
            owner = instance if instance in specialized else owner
        if owner is not None:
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

    A conversion function, also one of a base, could make one of it and hides
    that proof.
    """
    if any(f.params and not copies_or_moves(f, owner) for f, _ in constructors):
        return False
    enums = frozenset(e.name for e in old.declarations.enums)
    if not any(
        all(
            fact is not None and fact.value == []
            for fact in (r.bases_fact, r.virtual_bases_fact)
        )
        for r in old.declarations.types
        if (r.qualified_name or r.name) == owner
    ):
        return False
    converts = any(
        name.rpartition("::")[0] == owner and "operator " in name
        for name in keys.family_rows(old.cxx_source_names or {}, keys.TEMPLATE_FUNCTION)
    ) or any(
        "operator " in f.name and (callable_key(f) or "").rpartition("::")[0] == owner
        for f in old.declarations.functions
    )
    return not converts and is_scalar_type(element, old.declarations.typedefs, enums)


def added_list_constructors(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    """The list constructors an ordinary class, or a written specialization of a
    class template, gained."""
    if not (old.from_headers and new.from_headers):
        return
    classes = {
        r.qualified_name or r.name for r in old.declarations.types if not r.is_opaque
    }
    specialized = _written_specializations(old) & _written_specializations(new)
    classes |= specialized
    before = _constructors(old, specialized)
    for owner, constructors in sorted(_constructors(new, specialized).items()):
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
                owner,
                function.mangled,
                [p.type for p in function.params],
                element,
                [
                    (
                        [p.type for p in f.params],
                        sum(p.default is None for p in f.params),
                    )
                    for f, _ in previous
                ],
            )
