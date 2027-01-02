# SPDX-License-Identifier: Apache-2.0
"""Let the positional template rows decide what changed in a template pattern.

A clang header record spells a pattern's types with the template parameter's
own name, so ``template <class T> T f(T)`` rewritten with ``U`` reads as a
changed signature, and its symbol is the bare name. The rows of
``model/source_name_table`` spell parameters by position and carry the
qualified name; ``compare/source_names`` compares them. A finding a record
comparison made about the same pattern is therefore

* dropped when both rows are equal: only a parameter name changed;
* dropped when both sides have a row, which ``compare/source_names`` then
  judged: it reported the change, or found every old call still valid (a
  parameter added with a default);
* dropped when it is about a class both sides have a row for, or about a member
  that row models (a static function or data member, an enumerator, a hidden
  friend): a record keeps one member per bare name, the row every one;
* dropped when ``compare/source_names`` reports the pattern as gone: one
  change, one finding, graded by a declaration no binary exports.

A finding about anything without a row keeps what its detector said. In the
other direction, a row finding is dropped when an instance or the template's
arity table states the same change with its own symbol.

A clang header record of a partial specialization is a pattern too: when
``compare/source_names`` reports the specialization, it graded the members the
selected definition lost, and the record's own findings restate that. So do the
findings of its ``TEMPLATE_CLASS`` row.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator, Mapping

from ..model import source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.export_entity_name import entity_name_components
from ..model.identity import EntityId, EntityKind, scope_names
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import CONSTRUCTOR
from .canonical_slot_types import drop_canonical_respellings
from .template_surface import strip_template_args

_CHANGED = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
        ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.FUNC_REMOVED,
        ChangeKind.PARAM_DEFAULT_VALUE_ADDED,
    }
)
#: Reported by record comparisons only, so a row change keeps them.
_RESPELLED_ONLY = frozenset({ChangeKind.FUNC_ADDED, ChangeKind.OVERLOAD_SET_REROUTED})
_ALIASES = frozenset({ChangeKind.TYPEDEF_BASE_CHANGED, ChangeKind.TYPEDEF_REMOVED})
#: What a ``TEMPLATE_CLASS`` or ``PATTERN_FACTS`` row states of the class.
_CLASSES = frozenset(
    {
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.TYPE_BASE_CHANGED,
        ChangeKind.TYPE_FIELD_ADDED,
        ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.FIELD_RENAMED,
        ChangeKind.TYPE_ALIGNMENT_CHANGED,
        ChangeKind.TYPE_BECAME_ABSTRACT,
        ChangeKind.TYPE_BECAME_FINAL,
        ChangeKind.TYPE_VTABLE_CHANGED,
    }
)
#: The ones about where the class keeps its data.
_STORAGE = _CLASSES & {
    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
    ChangeKind.TYPE_BASE_CHANGED,
    ChangeKind.TYPE_FIELD_ADDED,
    ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
    ChangeKind.TYPE_FIELD_REMOVED,
    ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
}
#: How clang records and ``TEMPLATE_CLASS`` rows spell a parameter, by its kind.
#: One that ends another comes after it.
_PARAMETERS = (
    "class-non-type-parameter-0-",
    "auto-pointer-non-type-parameter-0-",
    "auto-non-type-parameter-0-",
    "non-type-parameter-0-",
    "template-parameter-0-",
    "type-parameter-0-",
)
#: What a ``PATTERN_FACTS`` row states of the class's members.
_MEMBERS = frozenset(
    {
        ChangeKind.FUNC_STATIC_CHANGED,
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.VAR_ALIGNMENT_CHANGED,
        ChangeKind.VAR_BECAME_CONST,
        ChangeKind.VAR_LOST_CONST,
        ChangeKind.VAR_REMOVED,
        ChangeKind.ENUM_MEMBER_REMOVED,
        ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
        ChangeKind.CTOR_EXPLICIT_ADDED,
    }
)
#: What a hidden friend's entry in its class's row answers for.
_FRIENDS = _CHANGED | {
    ChangeKind.HIDDEN_FRIEND_REMOVED,
    ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
    ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
}
#: What a ``TEMPLATE_FUNCTION`` row says; without an entity it is the row's own.
_FUNCTION_ROWS = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.PARAM_DEFAULT_VALUE_ADDED,
    }
)
_SAME_TYPE = ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED
_KINDS = (
    _CLASSES
    | _MEMBERS
    | _FRIENDS
    | _RESPELLED_ONLY
    | _ALIASES
    | {
        _SAME_TYPE,
        ChangeKind.TYPE_REMOVED,
        ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED,
    }
)


def _scope(entity: EntityId) -> list[str]:
    return [name.partition("<")[0] for name in scope_names(entity.scope)]


def _in_an_instance(entity: EntityId) -> bool:
    """Whether *entity* is a member of ``H<int>``, not of a pattern of ``H``."""
    return any(
        "<" in name and "type-parameter-" not in name
        for name in scope_names(entity.scope)
    )


def _row_key(change: Change, table: Mapping[str, str]) -> str | None:
    """The row a record finding is about, or ``None`` for a non-pattern."""
    entity = change.entity_id
    if change.kind is ChangeKind.OVERLOAD_SET_REROUTED:
        # A constructor's overload set is named by its class.
        named = f"{keys.TEMPLATE_FUNCTION}{change.symbol}"
        return named if named in table else f"{named}::{CONSTRUCTOR}"
    if entity is None or not entity.leaf_name:
        return None
    scope = _scope(entity)
    if change.kind in _ALIASES:
        return keys.TEMPLATE_ALIAS + "::".join((*scope, entity.leaf_name))
    # A retyped field can keep its layout yet lose an implicit conversion.
    # The pattern's layout row does not answer for that concrete instance.
    conversion = (
        change.kind is _SAME_TYPE
        and entity.kind is EntityKind.TYPE
        and change.effective_verdict is Verdict.API_BREAK
    )
    if (change.kind in _CLASSES or conversion) and _in_an_instance(entity):
        return None  # the row leaves a layout both sides measured to it
    if (
        change.kind in _CLASSES
        or change.kind is ChangeKind.TYPE_REMOVED
        or (change.kind is _SAME_TYPE and entity.kind is EntityKind.TYPE)
    ):
        return keys.TEMPLATE_CLASS + "::".join((*scope, entity.leaf_name))
    if change.kind in _MEMBERS:
        return None  # the row of its class answers, see ``_member_owner``
    # A pattern's record is keyed by its bare name; a mangled one is concrete.
    if entity.extra[:1] != ("sig",) or change.symbol != entity.leaf_name:
        return None
    leaf = entity.leaf_name
    if scope and leaf.startswith(f"~{scope[-1]}"):
        return keys.TEMPLATE_CLASS + "::".join(scope)
    if scope and leaf.partition("<")[0] == scope[-1]:
        leaf = CONSTRUCTOR
    return keys.TEMPLATE_FUNCTION + "::".join((*scope, leaf))


def _symbol(row: str) -> str:
    """The symbol ``compare/source_names`` gives a finding about *row*."""
    name = row.split(" ", 1)[1]
    if name.endswith(f"::{CONSTRUCTOR}"):
        owner = name.rpartition("::")[0]
        return f"{owner}::{owner.rsplit('::', 1)[-1]}"
    return name


def _member_owner(change: Change) -> str | None:
    """The row of the class template a record finding's member belongs to.

    A scope that spells arguments is a specialization, a class of its own."""
    entity = change.entity_id
    member = change.kind in _MEMBERS or (
        change.kind is _SAME_TYPE
        and entity is not None
        and entity.kind is EntityKind.VARIABLE
    )
    if not member or entity is None or not entity.leaf_name:
        return None
    names = [getattr(part, "name", None) for part in entity.scope]
    if not names or any(name and "<" in name for name in names):
        return None
    return keys.PATTERN_FACTS + "::".join(_scope(entity))


def _row_constant(row: str, leaf: str) -> str:
    """The value a ``PATTERN_FACTS`` row gives the static member *leaf*."""
    return str(json.loads(row).get("variables", {}).get(leaf, ["", ""])[1])


def _row_states_constant(
    change: Change, old: Mapping[str, str], new: Mapping[str, str]
) -> bool:
    """Whether the pattern's rows give the value of an instance's constant.

    An instance keeps the initializer as written, ``1 << 2``; the row has its
    value. A constant with one value on both sides, or two, is settled there."""
    owner, _, leaf = change.symbol.rpartition("::")
    if "<" not in owner or any(
        keys.TEMPLATE_SPECIALIZATION + owner in table for table in (old, new)
    ):
        return False
    row = keys.PATTERN_FACTS + strip_template_args(owner)
    if row not in old or row not in new:
        return False
    before, after = _row_constant(old[row], leaf), _row_constant(new[row], leaf)
    return bool(before and after) and (
        before != after or not before.startswith("expr:")
    )


def _hidden_friends(snapshot: AbiSnapshot) -> set[str]:
    """The bare names under which a class template's friends are recorded."""
    table = snapshot.cxx_source_names or {}
    return {
        function.mangled
        for function in snapshot.declarations.functions
        if function.mangled == function.name
        and function.hidden_friend_owner
        and keys.TEMPLATE_CLASS + strip_template_args(function.hidden_friend_owner)
        in table
    }


def _named(change: Change) -> str:
    """What a finding is about, without template arguments or parameters."""
    if (parsed := entity_name_components(change.symbol)) is not None:
        return "::".join(parsed.components)
    return strip_template_args(change.symbol).partition("(")[0]


def _is_row_finding(change: Change, table: Mapping[str, str]) -> bool:
    if change.entity_id is not None:
        return False
    owner = change.symbol.partition("(")[0]
    while owner:
        if keys.TEMPLATE_CLASS + owner in table:
            return True
        owner = owner.rpartition("::")[0]
    return False


def _is_specialization(change: Change) -> bool:
    """Whether a layout finding is about a partial specialization. A record
    states its parameters by position; an instance has none."""
    if change.kind not in _CLASSES:
        return False
    if change.entity_id is None:
        return change.symbol.endswith(">")
    return "<" in change.symbol and "parameter-" in change.symbol


def _record_names(change: Change) -> str:
    """The qualified name of the class a record finding is about."""
    scope = () if change.entity_id is None else _scope(change.entity_id)
    return "::".join((*scope, change.symbol))


def _row_fields(row: str) -> list[str]:
    """The member names a ``TEMPLATE_CLASS`` row states."""
    return [name for name, _ in json.loads(row)[1]]


class _Specializations:
    """The members of each side's template specializations, by either reader.

    The rows and the records can spell the arguments of one specialization
    differently (``enable_if_t<B>``, a parameter's own name); its template and
    its members are then what the two findings have in common."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._sides = tuple(
            (
                side.cxx_source_names or {},
                {
                    record.qualified_name or record.name: [
                        field.name for field in record.fields
                    ]
                    for record in side.declarations.types
                    if "<" in record.name
                },
            )
            for side in (old, new)
        )

    def members(self, name: str, *, row: bool) -> tuple[str, str] | None:
        """The member names of *name* on each side, ``None`` when unknown."""
        sides = []
        for table, records in self._sides:
            if not row:
                fields = records.get(name)
            elif (value := table.get(keys.TEMPLATE_CLASS + name)) is not None:
                fields = _row_fields(value)
            else:
                fields = None
            if fields is None:
                return None
            sides.append(";".join(fields))
        return sides[0], sides[1]


def _specialized_once(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without a row finding about a specialization whose record
    finding, which names the member, was kept."""
    recorded = [
        change
        for change in changes
        if change.entity_id is not None and _is_specialization(change)
    ]
    if not recorded:
        return changes
    names = {_record_names(change) for change in recorded}
    sides = _Specializations(old, new)
    edits: Counter[tuple[str, tuple[str, str] | None]] = Counter(
        (name.partition("<")[0], members)
        for name in names
        if (members := sides.members(name, row=False)) is not None
    )
    kept = []
    for change in changes:
        if change.entity_id is None and _is_specialization(change):
            if change.symbol in names:
                continue
            edit = (
                change.symbol.partition("<")[0],
                sides.members(change.symbol, row=True),
            )
            if edits[edit] > 0:
                edits[edit] -= 1
                continue
        kept.append(change)
    return kept


def _without_parameters(change: Change) -> bool:
    return change.symbol.partition("(")[2] == "...)"


def _stated_once(changes: list[Change], table: Mapping[str, str]) -> list[Change]:
    """*changes* without a row finding another finding states with a symbol."""
    once = _MEMBERS | {ChangeKind.FIELD_RENAMED}
    concrete = {
        (change.kind, _named(change))
        for change in changes
        if change.kind in once and not _is_row_finding(change, table)
    }
    counted = {
        change.symbol
        for change in changes
        if change.kind is ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED
        and not _from_head(change)
    }
    # ``castxml_source_contracts`` spells the parameters in the description only.
    explicit = Counter(
        _named(change)
        for change in changes
        if change.kind is ChangeKind.CTOR_EXPLICIT_ADDED
        and not _without_parameters(change)
        and change.entity_id is None
    )
    kept = []
    for change in changes:
        if (
            change.kind is ChangeKind.CTOR_EXPLICIT_ADDED
            and _without_parameters(change)
            and explicit[_named(change)] > 0
        ):
            explicit[_named(change)] -= 1
            continue
        if change.kind in once and _is_row_finding(change, table):
            if (change.kind, _named(change)) in concrete:
                continue
        elif (
            change.kind is ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED
            and _from_head(change)
            and change.symbol in counted
        ):
            continue
        kept.append(change)
    return kept


def _from_head(change: Change) -> bool:
    return str(change.old_value).startswith("<")


def _positional(name: str) -> str:
    """*name* with its parameters spelled as a specialization's row does."""
    for parameter in _PARAMETERS:
        name = name.replace(parameter, "type-param-")
    return name


def _record_spelling(name: str) -> str:
    """*name* of a record with its type parameters spelled as the row does. One
    with a value parameter stays apart: only its record says whether a contract
    reaches the pattern, so its findings are kept beside the row's."""
    return name.replace("type-parameter-0-", "type-param-")


def _patterns_around(change: Change) -> Iterator[str]:
    """The partial specializations *change*'s entity is or sits in, spelled as
    the rows spell them."""
    if (entity := change.entity_id) is None:
        # A row finding names its class, or a member of it, in the symbol.
        owner = change.symbol.partition("(")[0]
        while "-parameter-" in owner:
            yield _positional(owner)
            owner = owner.rpartition("::")[0]
        return
    path = [*scope_names(entity.scope), entity.leaf_name or ""]
    for index, name in enumerate(path):
        if "type-parameter-" in name:
            yield "::".join((*path[:index], _record_spelling(name)))


def _is_pattern_of(full: str, name: str) -> bool:
    return full.partition("<")[0] == name and "-parameter-" in full


def _field_names(row: str) -> set[str]:
    """The fields of a ``TEMPLATE_CLASS`` row."""
    return {field[0] for field in json.loads(row)[1]}


def _written_otherwise(snap: AbiSnapshot, name: str) -> dict[str, str]:
    """Pattern records and class rows of the template *name* -> the row of the
    specialization, where that one resolved an alias: ``enable_if_t<...>`` is
    ``enable_if<...>::type``.

    Such a pair is told by elimination: the only row none of them spells whose
    members include every field.
    """
    table = snap.cxx_source_names or {}
    rows = keys.decode_member_names(table.get(keys.TEMPLATE_MEMBERS + name))
    patterns = {
        f"{name}<{arguments}>": set(members)
        for arguments, members in rows.items()
        if keys.is_partial(arguments)
    }
    records = {
        _record_spelling(full): {member.name for member in record.fields}
        for record in snap.declarations.types
        if _is_pattern_of(full := record.qualified_name or record.name, name)
    }
    classes = {
        _positional(full): _field_names(body)
        for full, body in keys.family_rows(table, keys.TEMPLATE_CLASS).items()
        if _is_pattern_of(full, name)
    }
    out = {}
    for spellings in (records, classes):
        for spelled in spellings.keys() - patterns.keys():
            found = [
                pattern
                for pattern in patterns.keys() - spellings.keys()
                if spellings[spelled] <= patterns[pattern]
            ]
            if len(found) == 1:
                out[spelled] = found[0]
    return out


def _is_stronger(change: Change, stated: Verdict | None) -> bool:
    """Whether the row finding *change* says what a specialization's finding
    graded *stated* does not: that one speaks of storage and lost members."""
    if change.entity_id is not None or change.kind not in _CLASSES:
        return False
    return change.kind not in _STORAGE or stated is Verdict.API_BREAK


def _without_restated_patterns(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without other findings of a reported partial specialization."""
    reported = {
        change.symbol: change.effective_verdict
        for change in changes
        if change.kind is ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED
        and "type-param-" in change.symbol
    }
    if not reported:
        return changes
    for name in {symbol.partition("<")[0] for symbol in reported}:
        for side in (old, new):
            for spelled, pattern in _written_otherwise(side, name).items():
                if pattern in reported:
                    reported.setdefault(spelled, reported[pattern])
    return [
        change
        for change in changes
        if change.kind is ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED
        or all(
            _is_stronger(change, reported[pattern])
            for pattern in _patterns_around(change)
            if pattern in reported
        )
    ]


def defer_to_pattern_rows(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the record findings the pattern rows answer."""
    changes = _without_restated_patterns(changes, old, new)
    if not any(change.kind in _KINDS for change in changes):
        return changes
    before, after = old.cxx_source_names, new.cxx_source_names
    if not before or not after:
        return changes
    if any(keys.TEMPLATES_MODELLED not in table for table in (before, after)):
        return changes
    # A row finding has no entity id; a record finding of a pattern has one.
    reported = {
        change.symbol
        for change in changes
        if change.entity_id is None and change.kind in _CHANGED | _ALIASES
    }
    laid_out = {
        change.symbol
        for change in changes
        if change.entity_id is None and change.kind in _CLASSES
    }
    gone = {
        change.symbol
        for change in changes
        if change.entity_id is None and change.kind is ChangeKind.TYPE_REMOVED
    }
    friends = (
        _hidden_friends(old) & _hidden_friends(new)
        if any(change.kind in _FRIENDS for change in changes)
        else set()
    )
    templates = {
        row.rpartition("::")[2].rpartition(" ")[2]
        for row in before.keys() & after.keys()
        if row.startswith(keys.TEMPLATE_FUNCTION)
    }
    kept = []
    for change in changes:
        if change.kind not in _KINDS:
            kept.append(change)
            continue
        if change.kind in _FRIENDS and change.symbol in friends:
            if change.entity_id is not None or (
                "<" in str(change.old_value) and change.kind not in _FUNCTION_ROWS
            ):
                continue
        if (
            change.kind is ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED
            and change.entity_id is None
            and change.symbol in templates
        ):
            continue  # a pattern's bare name; its rows compared the parameters
        owner = _member_owner(change)
        if owner is not None and owner in before and owner in after:
            continue
        if change.kind is ChangeKind.CONSTANT_CHANGED and _row_states_constant(
            change, before, after
        ):
            continue
        row = _row_key(change, before)
        if row is not None and change.entity_id is not None:
            if change.kind is ChangeKind.TYPE_REMOVED and _symbol(row) in gone:
                continue
            answered = row in before and row in after
            if answered and _is_specialization(change) and _symbol(row) in laid_out:
                kept.append(change)
                continue
            if answered and change.kind not in _RESPELLED_ONLY | {
                ChangeKind.TYPE_REMOVED
            }:
                continue
        if row is not None and row in before:
            if before[row] == after.get(row):
                continue
            # Every old overload still has one that takes its calls.
            if (
                change.kind is ChangeKind.OVERLOAD_SET_REROUTED
                and row in after
                and _symbol(row) not in reported
            ):
                continue
            if change.kind in _CHANGED | _ALIASES and change.entity_id is not None:
                if _symbol(row) in reported:
                    continue
        kept.append(change)
    kept = _specialized_once(_stated_once(kept, before), old, new)
    return drop_canonical_respellings(kept, old, new)
