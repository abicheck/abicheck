# SPDX-License-Identifier: Apache-2.0
"""Report a class a client can no longer initialize member by member.

``Span s = {2, 7};`` initializes the members of a class that has no
constructor of its own ([dcl.init.aggr]). Any constructor the class provides
ends that, a default constructor too, and then the braces need a constructor
taking those values: one parameter per member, of the member's type and in the
member's place. A union takes its first member, and from C++17 on a class takes
its public base classes before its members. The binary does not change: the old
client stored the members itself.

No constructor replaces two other spellings. The braces of a member that is an
aggregate itself may be left out (``{1, 2, 3}`` for ``{{1, 2}, 3}``), and C++20
names the members (``{.lo = 2}``). The first is read from the member's class.
The second is reported where both headers were read as C++20 or later. There
any constructor the class declares ends the aggregate, ``= default`` or not.

Before C++20 only a user-provided or explicit constructor counts, and from C++17
on an inherited one: ``S() = default;`` leaves the class an aggregate.
One with ordinary parameters, or one that is not inline, must be user-provided.
For an inline default constructor the ``OWN_CONSTRUCTORS`` row of the Clang AST
decides, which CastXML has through its Clang join; without the row the case is not
reported. A class that also lost its implicit default constructor is reported by
that loss.

More cases are not reported. A constructor template may take the values.
A base class the headers do not define may have a virtual function, and then
the class never was an aggregate. A constructor whose parameters have the types
of the members but no names, or unrelated ones (``h`` for ``height``), is taken
to set them in order. What a constructor without parameters stores for ``= {}`` is
not known.
A member that is an instance of a class template (``std::array``) is not read
for its own braces. A designated initializer in a client newer than the headers
is not known.

The other way, Clang records the value of a default argument only where it is a
plain literal. A constructor with ``nullptr`` or ``T()`` as a default is reported
there though ``= {...}`` still means the same.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import canonicalize_type_name
from ..model.change_catalog.kinds import ChangeKind
from ..model.language_standard import language_standard_year
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import (
    OWN_CONSTRUCTORS,
    SPECIAL_MEMBERS,
    decode_mapping,
    family_rows,
)
from ..model.template_default_table import split_template_default_key
from ..model.vocabulary import AccessLevel, ScopeOrigin
from .aggregate_templates import lost_template_aggregates
from .constructor_replacement import constructed_class, copies_or_moves
from .member_types import INTEGER_BITS
from .special_member_owner import owner_names

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function, RecordType
    from ..model.change import Change
    from ..model.declarations import Param
    from ..model.entities import TypeField

__all__ = ["lost_aggregate_initialization", "stands_alone"]

#: Zero as a default argument, lower case: CastXML writes ``0.``, Clang ``False``.
_ZEROS = frozenset(("0 0. 0.0 0.f 0.0f 0u 0l 0ul false nullptr null '\\0'").split())
_LIST = re.compile(r"\binitializer_list<(?P<type>.*)>")


def _declared_constructors(side: AbiSnapshot) -> dict[str, list[Function]]:
    found: dict[str, list[Function]] = {}
    named = owner_names(side)
    for function in side.declarations.functions:
        if function.is_compiler_generated is True:
            continue
        if (owner := named(constructed_class(function))) is not None:
            found.setdefault(owner, []).append(function)
    return found


def stands_alone(record: RecordType) -> bool:
    """Whether *record* is known to have no base class and no virtual function."""
    facts = (record.bases_fact, record.virtual_bases_fact, record.vtable_fact)
    return all(f is not None and f.is_present and not f.value for f in facts)


@dataclass(frozen=True)
class _Element:
    """One value of ``= {...}``: a member, or a base class without a name."""

    name: str
    type: str
    identities: tuple[str, ...] | None = None
    default: str | None = None


def _identities(value: Param | TypeField) -> tuple[str, ...] | None:
    fact = value.type_identities_fact
    return tuple(fact.value or ()) if fact is not None and fact.is_present else None


def _bases(record: RecordType, records: Mapping[str, RecordType]) -> list[str] | None:
    """The bases of *record*, or ``None`` unless each is public, not virtual,
    and known to have no virtual function anywhere."""
    if not _never_dynamic(record, records) or record.bases_fact is None:
        return None
    names = list(record.bases_fact.value or ())
    if not names:
        return names
    known = record.base_access_fact
    access = (known.value if known.is_present else None) or {}
    return names if all(access.get(name) == "public" for name in names) else None


def _never_dynamic(record: RecordType, records: Mapping[str, RecordType]) -> bool:
    """Whether *record* is known to have no virtual function or base."""
    if stands_alone(record):
        return True
    facts = (record.virtual_bases_fact, record.vtable_fact)
    if any(f is None or not f.is_present or f.value for f in facts):
        return False
    bases = record.bases_fact
    return bases is not None and all(
        (base := records.get(name.rpartition("::")[2])) is not None
        and _never_dynamic(base, records)
        for name in bases.value or ()
    )


def _elements(record: RecordType, records: Mapping[str, RecordType]) -> list[_Element]:
    """The values ``= {...}`` gives *record*; none when anything but its
    constructors keeps it from being an aggregate."""
    if record.is_opaque or any(
        field.access is not AccessLevel.PUBLIC for field in record.fields
    ):
        return []
    bases = _bases(record, records)
    if bases is None:
        return []
    members = [
        _Element(f.name, f.type, _identities(f), f.default) for f in record.fields
    ]
    if record.is_union:
        return members[:1]
    return [_Element("", base) for base in bases] + members


def _user_provided(function: Function, owner: str) -> bool:
    if function.is_deleted:
        return False
    return not function.is_inline or bool(
        function.params and not copies_or_moves(function, owner)
    )


def _plain(spelling: str) -> tuple[str, bool]:
    """A type without references and qualifiers, and whether it is a pointer to
    something ``const``."""
    spelling = canonicalize_type_name(spelling.replace("&", " ")).replace("*", " * ")
    pointee, star, _ = spelling.rpartition("*")
    kept = [w for w in spelling.split() if w not in ("const", "volatile")]
    return "".join(kept) if star else " ".join(kept), "const" in pointee.split()


def _binds_any_value(spelling: str) -> bool:
    """Whether a parameter is no reference, or one to ``const``: ``T &`` rejects
    the value ``2`` and ``T &&`` rejects a variable."""
    referent, reference, _ = spelling.rpartition("&")
    top = referent.rpartition("*")[2]
    return not reference or ("const" in top.split() and "&" not in referent)


def _takes(spelling: str, given: tuple[str, ...] | None, value: _Element) -> bool:
    """Whether a parameter of type *spelling* takes *value* unchanged, as list
    initialization asks: no narrowing, and no conversion a header may hide."""
    if not _binds_any_value(spelling):
        return False
    (wanted, const), (held, held_const) = _plain(spelling), _plain(value.type)
    if not value.name:  # a base class, by its leaf name on one of the backends
        return wanted.rpartition("::")[2] == held.rpartition("::")[2]
    if wanted == held:
        return (const or not held_const) and (
            not given or not value.identities or given == value.identities
        )
    wide, narrow = INTEGER_BITS.get(wanted, 0), INTEGER_BITS.get(held, 0)
    signed = not wanted.startswith("u") or held.startswith("u")
    return bool(narrow) and wide > narrow and signed


def _leaf(name: str) -> str:
    return name.rpartition("::")[2]


def _defaults_like(param: Param, member: _Element) -> bool:
    """Whether leaving *member* out still gives it zero, or its initializer."""
    default = (param.default or "").strip()
    if default == (member.default or "").strip():
        return True
    if member.default is not None:
        return False
    # ``{}`` and ``T()`` make the value a member left out gets; ``next()`` is a call.
    made = default[:-2] if default.endswith(("{}", "()")) else None
    return default.lower() in _ZEROS or (
        made is not None and _leaf(made) in ("", _leaf(_plain(param.type)[0]))
    )


def _words(name: str) -> frozenset[str]:
    return frozenset(filter(None, name.lower().split("_")))


def _names_another(param: Param, value: _Element, names: Iterable[str]) -> bool:
    """Whether the name of *param* says that it sets another member than
    *value*: ``x`` names ``x``, ``X_`` and ``m_x``."""
    given, own = _words(param.name), _words(value.name)
    others = {words for name in names if (words := _words(name)) and words != own}
    if not given or given == own:
        return False
    return given in others or (
        not given <= own and any(given <= words for words in others)
    )


def _makes_one_without_values(function: Function) -> bool:
    return (
        function.access is AccessLevel.PUBLIC
        and not function.is_deleted
        and all(param.default is not None for param in function.params)
    )


def _accepts(function: Function, elements: Sequence[_Element], count: int) -> bool:
    """Whether ``= {...}`` with the first *count* values of *elements* selects
    *function* and means the same.

    A parameter named as another member holds that member's value instead."""
    values = elements[:count]
    if (
        function.is_explicit is True
        or function.access is not AccessLevel.PUBLIC
        or function.is_deleted
    ):
        return False
    params = function.params
    if values and params and (listed := _LIST.search(params[0].type)):
        return all(p.default is not None for p in params[1:]) and all(
            _takes(listed["type"], None, value) for value in values
        )
    names = [element.name for element in elements]
    if sum(p.default is None for p in params) > len(values):
        return False
    if len(values) > len(params) and function.is_variadic is not True:
        return False
    if not all(map(_defaults_like, params[count:], elements[count:])):
        return False
    return all(
        _takes(param.type, _identities(param), value)
        and not _names_another(param, value, names)
        for param, value in zip(params, values, strict=False)
    )


def _omits_braces(
    elements: Sequence[_Element],
    records: Mapping[str, RecordType],
    declared: Mapping[str, list[Function]],
) -> bool:
    """Whether one of *elements* is an aggregate of its own, whose braces a
    client may leave out."""
    for element in elements:
        held = _plain(element.type)[0]
        record = records.get(_leaf(held))
        if (
            record is not None
            and "<" not in held
            and (record.qualified_name or record.name) not in declared
            and _elements(record, records)
        ):
            return True
    return False


def _with_constructor_template(side: AbiSnapshot) -> set[str]:
    """The classes with a constructor template."""
    found = set()
    for key in side.cxx_template_defaults or ():
        family, name = split_template_default_key(key)
        owner, _, member = name.partition("(")[0].rpartition("::")
        if family == "function" and owner and _leaf(owner) == member:
            found.add(owner)
    return found


@dataclass(frozen=True)
class _Constructors:
    """What one side states about the constructors of one class."""

    declared: Sequence[Function]
    templated: bool
    #: The ``OWN_CONSTRUCTORS`` row, or ``None`` when it was not recorded.
    row: str | None
    #: Whether the class offers a default constructor it does not declare.
    implicit_default: bool

    @property
    def exist(self) -> bool:
        return bool(self.declared) or self.templated or self.row == "inherited"

    def may_end_an_aggregate(self, owner: str, *, cxx17: bool, cxx20: bool) -> bool:
        """Whether a client of one of the standards sees no aggregate."""
        if cxx20 or self.row == "provided":
            return self.exist
        if cxx17 and self.row == "inherited":
            return True
        return any(
            f.is_explicit is True or _user_provided(f, owner) for f in self.declared
        )

    def leave_an_aggregate(self, owner: str, *, cxx20: bool) -> bool:
        """Whether the class is known to be an aggregate for some client."""
        if not self.exist:
            return True
        return (
            not cxx20
            and self.row == ""
            and not self.may_end_an_aggregate(owner, cxx17=True, cxx20=False)
        )

    @property
    def makes_one_without_values(self) -> bool:
        return (
            self.templated
            or any(map(_makes_one_without_values, self.declared))
            or (not self.declared and self.implicit_default)
        )


def _constructors(
    side: AbiSnapshot, declared: Mapping[str, Sequence[Function]]
) -> Callable[[str], _Constructors]:
    templated = _with_constructor_template(side)
    rows = family_rows(side.cxx_source_names or {}, OWN_CONSTRUCTORS)
    special = family_rows(side.cxx_source_names or {}, SPECIAL_MEMBERS)
    return lambda owner: _Constructors(
        declared.get(owner, []),
        owner in templated,
        rows.get(owner),
        decode_mapping(special.get(owner)).get("default") in ("implicit", "unknown"),
    )


def lost_aggregate_initialization(
    old: AbiSnapshot, new: AbiSnapshot
) -> Iterator[Change]:
    if not (old.from_headers and new.from_headers):
        return
    reported: set[str] = set()
    declared = _declared_constructors(old)
    before = _constructors(old, declared)
    after = _constructors(new, _declared_constructors(new))
    current = _public_records(new.declarations.types)
    leaves = _by_leaf(old.declarations.types)
    years = _standard_years(old, new)
    # Only a recorded older standard on both sides says that no client is C++17.
    since_cxx17 = any(year is None or year >= 2017 for year in years)
    since_cxx20 = all(year is not None and year >= 2020 for year in years)
    for owner, record in sorted(_public_records(old.declarations.types).items()):
        own = after(owner)
        if not own.exist or not before(owner).leave_an_aggregate(
            owner, cxx20=since_cxx20
        ):
            continue
        elements = _elements(record, leaves)
        if (
            owner not in current
            # It takes whatever its parameters deduce.
            or (own.templated and not since_cxx20)
            or not elements
            or not (since_cxx17 or elements[0].name)
            or not own.may_end_an_aggregate(owner, cxx17=since_cxx17, cxx20=since_cxx20)
            or not own.makes_one_without_values
        ):
            continue
        sizes = range(len(elements) + 1)
        if (
            not since_cxx20
            and not _omits_braces(elements, leaves, declared)
            and all(any(_accepts(f, elements, n) for f in own.declared) for n in sizes)
        ):
            continue
        members = ", ".join(f"{e.type} {e.name}".strip() for e in elements)
        yield make_change(
            ChangeKind.INLINE_FUNCTION_REMOVED,
            symbol=f"{owner}::{{{members}}}",
            name=f"{owner}{{{members}}}",
            description=(
                f"{owner} has a constructor now and no longer offers aggregate "
                f"initialization from {{{members}}}"
            ),
            old_value=f"{{{members}}}",
            new_value=None,
            entity_id=record.entity_id,
            **public_reachability(True),
        )
        reported.add(owner.partition("<")[0])
    yield from lost_template_aggregates(
        old.cxx_source_names or {},
        new.cxx_source_names or {},
        reported,
        cxx17=since_cxx17,
        cxx20=since_cxx20,
    )


def _public_records(records: Iterable[RecordType]) -> dict[str, RecordType]:
    return {
        r.qualified_name or r.name: r
        for r in records
        if r.origin is ScopeOrigin.PUBLIC_HEADER
    }


def _by_leaf(records: Iterable[RecordType]) -> dict[str, RecordType]:
    """*records* by unqualified name, without the names two of them share."""
    found: dict[str, RecordType | None] = {}
    for record in records:
        leaf = (record.qualified_name or record.name).rpartition("::")[2]
        found[leaf] = None if leaf in found else record
    return {leaf: record for leaf, record in found.items() if record is not None}


def _standard_years(*sides: AbiSnapshot) -> list[int | None]:
    """The language standard each header was read as, where it was chosen."""
    return [language_standard_year(side.ast_resolved_standard) for side in sides]
