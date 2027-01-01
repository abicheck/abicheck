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

"""Retypes that leave the stored value and the call bit for bit the same.

Three edits change what source may say about an entity and nothing that a built
client does with it:

* ``const``/``volatile`` behind a pointer, at any depth and inside a callback's
  parameters or result: ``extern char *name`` that becomes ``const char *name``,
  ``typedef void (*cb)(err *)`` that becomes ``void (*)(const err *)``. The
  qualifiers of the object itself must be equal: a variable that becomes
  ``const`` moves to read-only memory and keeps its own finding. No callback
  type converts to one with another parameter type, so this is ``API_BREAK``.
* an object pointer parameter that is relaxed to ``void *`` in a function with C
  linkage, and a ``void *`` result that now names its type. Every object pointer
  converts to ``void *`` with the same or more qualifiers, so each direct call
  still compiles and passes what it passed: ``COMPATIBLE_WITH_RISK``, because a
  stored pointer to the function has another type. The opposite directions keep
  their finding: a client may pass a pointer the library no longer takes, or
  read a result that is no longer what it was.
* the outermost bound of an exported array. ``int tab[]`` and ``int tab[4]`` are
  compatible types (C17 6.7.6.2p6). With an equal symbol size a gained bound
  changes nothing; without a bound ``sizeof tab`` no longer compiles.

The finding stays; only its grade changes (``modulation_reason``). A difference
inside template arguments names another type and is never read as one of these.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..elf_symbol_filter import VARIABLE_SYMBOL_TYPES, exported_symbol_names
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.execution_cache import memoized
from ..name_classification import canonicalize_type_name, func_signature_cv_only_differ
from .variable_removed_export_kept import darwin_declared_data, same_defined_data

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot

__all__ = ["grade_same_representation_retypes", "qualifiers_differ_behind_pointer"]

_VALUE_KINDS = frozenset(
    {
        ChangeKind.TYPEDEF_BASE_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
    }
)
_CALL_KINDS = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.FUNC_RETURN_CHANGED}
)
_QUALIFIER = "only const or volatile behind a pointer changed, so the value and every call stay the same"
_VOID = "an object pointer and void * are passed the same way"
_BOUND = (
    "only the declared array bound changed and the exported object has the same size"
)

_DECLARED_BOUND = (
    "Only the public C array bound changed. Both Mach-O images export the object. "
    "Old accesses break if the new definition is too small or underaligned. "
    "Its size and alignment are unverified without debug information."
)

_RULES = {
    _DECLARED_BOUND: "retype.array-bound",
    _QUALIFIER: "retype.qualifier-behind-pointer",
    _VOID: "retype.void-pointer",
    _BOUND: "retype.array-bound",
}

_CV = frozenset({"const", "volatile"})
_TOKEN = re.compile(r"[A-Za-z_][\w:]*|&&|\.\.\.|\d+|\S")
_OUTER_BOUND = re.compile(r"^([^\[\]()]*?)\s*\[\s*(\d*)\s*\]((?:\s*\[\s*\d+\s*\])*)$")


def _tokens(spelling: str) -> list[str] | None:
    """The tokens of a type, each template argument list as one token."""
    found: list[str] = []
    depth = 0
    for token in _TOKEN.findall(canonicalize_type_name(spelling)):
        if depth or token == "<":
            if not found:
                return None
            found[-1] += f" {token}"
            depth += (token == "<") - (token == ">")
        else:
            # DWARF leaves ``void`` out of ``const void *``.
            if token == "*" and found and found[-1] in _CV:
                named = [t for t in found if t not in _CV]
                if not named or named[-1] in ("(", ","):
                    found.append("void")
            found.append(token)
    return None if depth else found


def _own_qualifiers(tokens: Sequence[str]) -> frozenset[str]:
    """The qualifiers of the object a declarator of this type declares.

    The declarator's innermost group holds the name: ``( * const [2])(int)``
    declares an array of ``const`` pointers to functions. The qualifiers after
    its last pointer are the object's, or those of the base type when there is
    no pointer."""
    for at, token in enumerate(tokens[:-1]):
        if token == "(":
            inner = tokens[at + 1]
            if inner in ("*", "&", "&&", "(") or inner.endswith("::"):
                return _own_qualifiers(tokens[at + 1 : _closing(tokens, at)])
            tokens = tokens[:at]  # a parameter list
            break
    own: set[str] = set()
    for token in tokens:
        if token in ("*", "&", "&&"):
            own = set()
        elif token == "[":
            break
        elif token in _CV:
            own.add(token)
    return frozenset(own)


def _closing(tokens: Sequence[str], start: int) -> int:
    depth = 0
    for at in range(start, len(tokens)):
        depth += (tokens[at] == "(") - (tokens[at] == ")")
        if depth == 0:
            return at
    return len(tokens)


def _unqualified(tokens: Sequence[str]) -> list[str]:
    """*tokens* without the qualifiers of objects. The ones after a parameter
    list make another function type ([dcl.fct]/7) and stay."""
    return [
        token
        for before, token in zip(("", *tokens), tokens)
        if token not in _CV or before == ")"
    ]


@memoized(maxsize=65536)
def qualifiers_differ_behind_pointer(old: str | None, new: str | None) -> bool:
    """Whether two types differ, and only in qualifiers behind an indirection."""
    if not old or not new or old == new or "?" in old + new:
        return False
    before, after = _tokens(old), _tokens(new)
    if before is None or after is None or before == after:
        return False
    if _unqualified(before) != _unqualified(after):
        return False
    return _own_qualifiers(before) == _own_qualifiers(after)


def _object_pointee(spelling: str) -> tuple[str, frozenset[str]] | None:
    """``(pointee, its qualifiers)`` of a pointer to an object or ``void``."""
    tokens = _tokens(spelling) or []
    if tokens.count("*") != 1 or not {"(", "[", "&", "&&"}.isdisjoint(tokens):
        return None
    pointee = tokens[: tokens.index("*")]
    name = " ".join(token for token in pointee if token not in _CV)
    return name, frozenset(pointee) & _CV


def _void_pointer_grade(
    old: str, new: str, functions: frozenset[str], *, result: bool
) -> Verdict | None:
    before, after = _object_pointee(old), _object_pointee(new)
    if before is None or after is None or before[0] == after[0]:
        return None
    if "void" not in (before[0], after[0]) or functions & {before[0], after[0]}:
        return None
    if any("va_list" in name for name in (before[0], after[0])):
        # The callee walks the arguments behind a ``va_list``, and a callee that
        # takes a ``void *`` instead reads something else there.
        return None
    given, taken = (after, before) if result else (before, after)
    relaxed = taken[0] == "void" and given[1] <= taken[1]
    return Verdict.COMPATIBLE_WITH_RISK if relaxed else None


@memoized(maxsize=65536)
def _slot_grade(
    old: str, new: str, functions: frozenset[str] | None, *, result: bool
) -> tuple[Verdict, str] | None:
    """*functions* names the typedefs of function types, whose pointers are no
    object pointers. ``None`` for a function without C linkage, whose symbol
    states its parameter types."""
    if qualifiers_differ_behind_pointer(old, new):
        return Verdict.API_BREAK, _QUALIFIER
    if functions is None:
        return None
    grade = _void_pointer_grade(old, new, functions, result=result)
    return None if grade is None else (grade, _VOID)


def _function_typedefs(side: AbiSnapshot) -> frozenset[str]:
    return frozenset(n for n, t in side.declarations.typedefs.items() if "(" in t)


def _call_grade(
    change: Change,
    old: Function | None,
    new: Function | None,
    functions: frozenset[str] | None,
) -> tuple[Verdict, str] | None:
    """The grade of a changed signature: every changed slot must have one."""
    if old is None or new is None:
        return None
    if change.kind is ChangeKind.FUNC_RETURN_CHANGED:
        if old.return_pointer_depth != new.return_pointer_depth:
            return None
        return _slot_grade(old.return_type, new.return_type, functions, result=True)
    if len(old.params) != len(new.params):
        return None
    grades = []
    for before, after in zip(old.params, new.params, strict=True):
        if before.kind != after.kind:
            return None
        if before.type == after.type or func_signature_cv_only_differ(
            before.type, after.type
        ):
            continue
        grade = _slot_grade(before.type, after.type, functions, result=False)
        if grade is None:
            return None
        grades.append(grade)
    # A signature that differs in no parameter type changed in something else.
    return next((g for g in grades if g[0] is Verdict.API_BREAK), None) or (
        grades[0] if grades else None
    )


def _bound_grade(
    change: Change, old: AbiSnapshot, new: AbiSnapshot
) -> tuple[Verdict, str] | None:
    before = _OUTER_BOUND.match(canonicalize_type_name(change.old_value or ""))
    after = _OUTER_BOUND.match(canonicalize_type_name(change.new_value or ""))
    if before is None or after is None or bool(before[2]) == bool(after[2]):
        return None
    if (before[1], before[3]) != (after[1], after[3]):
        return None
    verdict = Verdict.COMPATIBLE if after[2] else Verdict.API_BREAK
    if (
        before[1] == "int"
        and not before[3]
        and (before[2] or after[2]).lstrip("0")
        and change.symbol in new.variable_map
        and darwin_declared_data(old, new, change.symbol)
    ):
        return verdict, _DECLARED_BOUND
    sizes = [_object_size(side, change.symbol) for side in (old, new)]
    if not (sizes[0] and sizes[0] == sizes[1]) and not same_defined_data(
        old, new, change.symbol, array=(before if before[2] else after)[0]
    ):
        return None
    return verdict, _BOUND


def _object_size(side: AbiSnapshot, symbol: str) -> int:
    """The size every exported version of *symbol* has, or 0 when they differ."""
    if side.elf is None or symbol not in exported_symbol_names(
        side.elf, VARIABLE_SYMBOL_TYPES
    ):
        return 0
    sizes = {alias.size for alias in side.elf.symbol_aliases.get(symbol, ())}
    return sizes.pop() if len(sizes) == 1 else 0


def grade_same_representation_retypes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes*, with each retype of this module's kinds graded in place."""
    for change in changes:
        if change.effective_verdict is not None:
            continue
        grade: tuple[Verdict, str] | None = None
        if change.kind in _CALL_KINDS:
            grade = _call_grade(
                change,
                old.function_map.get(change.symbol),
                new.function_map.get(change.symbol),
                _function_typedefs(old) | _function_typedefs(new)
                if not change.symbol.startswith(("_Z", "?"))
                else None,
            )
        elif change.kind in _VALUE_KINDS:
            if qualifiers_differ_behind_pointer(change.old_value, change.new_value):
                grade = Verdict.API_BREAK, _QUALIFIER
            elif change.kind is ChangeKind.VAR_TYPE_CHANGED:
                grade = _bound_grade(change, old, new)
        if grade is not None:
            change.effective_verdict, change.modulation_reason = grade
            change.modulation_rule = _RULES[grade[1]]
    return changes
