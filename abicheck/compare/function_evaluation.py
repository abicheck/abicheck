# SPDX-License-Identifier: Apache-2.0
"""Compare what a caller may do with a function at compile and at run time.

``constexpr`` allows a call in a constant expression. ``consteval`` requires
every call to be one, so a call with a run-time argument stops compiling. A
function record says whether a constant expression may call it
(``compare/function_constexpr``); the rows of ``model/source_name_table`` say
which functions are ``consteval``, and both specifiers for template patterns,
which have no symbol a record could be matched by.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping

from ..diff_helpers import make_change
from ..model import AccessLevel, Function, source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import CONSTRUCTOR, family_rows
from ..model.surface_facts import in_public_contract, is_confirmed_true
from ..model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX, is_synthetic_ctor_key

#: One overload of a pattern: its positional parameters and qualifiers.
_Overload = tuple[tuple[str, ...], str]


def evaluation_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.cxx_source_names, new.cxx_source_names
    if before is None or after is None:
        return []
    if any(keys.EVALUATION_MODELLED not in table for table in (before, after)):
        return []
    return [
        *_functions(old, new, before, after),
        *_patterns(before, after),
    ]


def _functions(
    old: AbiSnapshot,
    new: AbiSnapshot,
    before: Mapping[str, str],
    after: Mapping[str, str],
) -> Iterator[Change]:
    already = family_rows(before, keys.CONSTEVAL)
    old_functions, new_functions = _by_symbol(old), _by_symbol(new)
    for symbol, constructor in sorted(family_rows(after, keys.CONSTEVAL).items()):
        if symbol in already:
            continue
        # CastXML gives a constructor no symbol, only its class and parameters.
        spelled = _unspaced(SYNTHETIC_CTOR_KEY_PREFIX + constructor)
        function = old_functions.get(symbol) or old_functions.get(spelled)
        if (
            function is None
            or not (symbol in new_functions or spelled in new_functions)
            or function.is_deleted
            or function.access is AccessLevel.PRIVATE
            or not is_confirmed_true(in_public_contract(function))
        ):
            continue
        fact = function.constexpr_function_fact
        was_constexpr = fact is not None and fact.is_present and fact.value is True
        yield make_change(
            ChangeKind.FUNC_BECAME_CONSTEVAL,
            symbol=function.mangled,
            name=function.name,
            old="constexpr" if was_constexpr else "ordinary",
            new="consteval",
            entity_id=function.entity_id,
        )


def _unspaced(key: str) -> str:
    return "".join(key.split())


def _by_symbol(snapshot: AbiSnapshot) -> dict[str, Function]:
    """The functions by symbol; a stand-in for one is keyed without spaces."""
    return {
        _unspaced(key) if is_synthetic_ctor_key(key) else key: function
        for key, function in snapshot.function_map.items()
    }


def _patterns(before: Mapping[str, str], after: Mapping[str, str]) -> Iterator[Change]:
    names = {
        *family_rows(before, keys.TEMPLATE_EVALUATION),
        *family_rows(after, keys.TEMPLATE_EVALUATION),
    }
    for name in sorted(names):
        old, new = _overloads(before, name), _overloads(after, name)
        for overload in sorted(old.keys() & new.keys()):
            was, now = old[overload], new[overload]
            if len(was) != 1 or len(now) != 1 or was == now:
                # Overloads told apart by a constraint only share one key.
                continue
            (specifier_old,), (specifier_new,) = was, now
            if specifier_new == "consteval":
                kind = ChangeKind.FUNC_BECAME_CONSTEVAL
            elif specifier_new == "":
                kind = ChangeKind.FUNC_CONSTEXPR_REMOVED
            else:
                continue
            owner, _, leaf = name.rpartition("::")
            symbol = (
                f"{owner}::{owner.rsplit('::', 1)[-1]}" if leaf == CONSTRUCTOR else name
            )
            yield make_change(
                kind,
                symbol=symbol,
                name=symbol,
                old=specifier_old or "ordinary",
                new=specifier_new or "ordinary",
                **public_reachability(True),
            )


def _overloads(table: Mapping[str, str], name: str) -> dict[_Overload, set[str]]:
    """The specifiers of each overload of the pattern *name*."""
    marked: dict[_Overload, set[str]] = {}
    for parameters, qualifiers, specifier in json.loads(
        table.get(keys.TEMPLATE_EVALUATION + name, "[]")
    ):
        marked.setdefault((tuple(parameters), qualifiers), set()).add(specifier)
    for _, parameters, qualifiers in json.loads(
        table.get(keys.TEMPLATE_FUNCTION + name, "[]")
    ):
        spelled = tuple(p.removesuffix("=") for p in parameters)
        marked.setdefault((spelled, qualifiers), {""})
    return marked
