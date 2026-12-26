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

"""A DWARF variable's declared alignment, including the default one.

DWARF 5 (§2.24) gives a declaration ``DW_AT_alignment`` only when its
alignment is not the default for its type: ``int v __attribute__((aligned(64)))``
carries ``DW_AT_alignment 64`` and ``int v`` carries nothing. So in a DWARF 5
unit an absent attribute *states* the default -- the type's own alignment --
and is not unknown. Reading it as unknown made a raised alignment invisible
(``int v`` -> ``int v __attribute__((aligned(64)))`` compared ``None`` with
``512`` and reported nothing), although consumers that copy-relocate ``v``
place it at the old alignment while the library may now assume 64.

The default is recorded only where DWARF states it unambiguously:

* a typedef or qualifier on the way carries its own ``DW_AT_alignment``
  (``typedef int al16 __attribute__((aligned(16)))``): that is the type's
  alignment;
* a base type, an enum over one, an ``_Atomic`` scalar or a vector
  (``dwarf_abi_fact``), whose alignment is its size -- but only up to the
  unit's address size: the i386 ABI aligns an 8-byte ``double``/``long long``
  to 4 while compilers place a global at 8, so beyond the address size the
  declared default is not a single number;
* a pointer, a reference or a pointer to a member, aligned like an address;
* an array, whose alignment is its element's.

A record without ``DW_AT_alignment`` has the alignment of its most aligned
member (:class:`RecordAlignments`), unless a member's offset or the
record's size shows it is packed. A packed record whose layout looks natural is
not told apart: producers write no word for ``packed``. ``-fpack-struct`` leaves
every record undecided; GCC names it, and for a Clang build it is known only when
the dump was given the option too (:func:`build_packing_scoped`). A variable of such a
record type, and any variable of a DWARF 4 unit, stays ``None`` (unknown).

The default is *declared* (``Fact`` PRESENT) only on a standalone definition,
one DIE that both compilers annotate. GCC splits ``extern int v;`` (the
header) and ``int v __attribute__((aligned(64))) = 1;`` (the unit) into a
declaration DIE and a definition DIE linked by ``DW_AT_specification``, and
writes a specifier spelled only on the definition nowhere (gcc 13: neither
DIE carries ``DW_AT_alignment``; a specifier on the declaration stays on the
declaration). A definition completing a declaration, and a declaration-only
DIE, therefore record the default as a lower bound (PARTIAL):
``VAR_ALIGNMENT_CHANGED`` still sees a specifier added to the header, while
the address-placement veto never trusts the value
(``compare/declared_alignment``).
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar, cast

from .._compiler_options import split_gcc_options
from ..dwarf_utils import attr_int, decode_member_location, resolve_type_die
from ..model.fact import Fact
from .dwarf_abi_fact import dwarf_fundamental, dwarf_type_abi_fact

if TYPE_CHECKING:
    from ..model import RecordType

__all__ = [
    "RecordAlignments",
    "build_packing_scoped",
    "dwarf_variable_alignment_bits",
    "dwarf_variable_alignment_fact",
    "dwarf_variable_layout_facts",
    "omits_union_members",
    "record_alignment",
]

_THROUGH = frozenset(
    {
        "DW_TAG_typedef",
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
    }
)
_MAX_DEPTH = 16
_GNU = re.compile(r"GNU \S+ (\d+)\b")
_ASSEMBLY = "GNU AS "
#: DW_LANG codes new in DWARF 5: C++03, C++11, C11 and C++14.
_LANGUAGES_5 = {0x19, 0x1A, 0x1D, 0x21}
_RECORDS = frozenset(
    {"DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"}
)
_ADDRESSES = frozenset(
    {
        "DW_TAG_pointer_type",
        "DW_TAG_reference_type",
        "DW_TAG_rvalue_reference_type",
        "DW_TAG_ptr_to_member_type",
    }
)

_LOWER_BOUND = (
    "the type's default alignment, read from a declaration or a definition "
    "completing one: GCC writes a specifier spelled only on the definition "
    "nowhere, so this is a lower bound"
)


def _unit_header(cu: Any, key: str) -> int:
    try:
        return int(cu.header[key])
    except (AttributeError, KeyError, TypeError, ValueError):
        return 0


def _type_default_bytes(
    die: Any,
    cu: Any,
    address_size: int,
    depth: int,
    records: RecordAlignments | None = None,
) -> int | None:
    if die is None or depth > _MAX_DEPTH:
        return None
    own = attr_int(die, "DW_AT_alignment")
    if own > 0:
        return own
    if die.tag in _THROUGH or (
        die.tag == "DW_TAG_array_type" and "DW_AT_GNU_vector" not in die.attributes
    ):
        return _type_default_bytes(
            resolve_type_die(die, cu), cu, address_size, depth + 1, records
        )
    if die.tag in _ADDRESSES:
        return address_size or None
    if die.tag in _RECORDS:
        return (records.of(die) or None) if records is not None else None
    fundamental = dwarf_fundamental(die, cu)
    if fundamental is None:
        return None
    if not fundamental.lanes and fundamental.align > address_size:
        return None
    return fundamental.align


def _states_alignments(cu: Any) -> bool:
    """Whether *cu*'s producer writes each alignment that is not the default.

    A DWARF 5 unit does. Before that the attribute is an extension, which
    ``-gstrict-dwarf`` turns off. GCC names that option in the producer; Clang
    since 18 shows its absence by a DWARF 5 language code. A type unit or a dwz
    partial unit names no producer and is judged by the units that do.
    """
    if _unit_header(cu, "version") >= 5:
        return True
    stated = _extends_alignment(cu)
    if stated is not None:
        return stated
    try:
        dwarf = cu.dwarfinfo
        known: bool | None = getattr(dwarf, "_abicheck_extends_alignment", None)
        if known is None:
            answers = {_extends_alignment(unit) for unit in dwarf.iter_CUs()}
            known = dwarf._abicheck_extends_alignment = answers - {None} == {True}
    except Exception:  # noqa: BLE001 - the walk meets and reports the defect
        return False
    return known


_F = TypeVar("_F", bound=Callable[..., Any])
_BUILD_PACKS: ContextVar[bool] = ContextVar("abicheck_build_packs", default=False)


def _packs(gcc_options: str | None, tokens: Iterable[str]) -> bool:
    """Whether a command line packs every record.

    ``-fno-pack-struct`` takes back the bare option only: GCC and Clang keep
    the limit an earlier ``-fpack-struct=N`` set.
    """
    try:
        written = split_gcc_options(gcc_options or "")
    except ValueError:  # malformed --gcc-options must not abort the dump
        written = []
    spelled = [
        option
        for option in (*written, *tokens)
        if option.startswith(("-fpack-struct", "-fno-pack-struct"))
    ]
    if any(option.startswith("-fpack-struct=") for option in spelled):
        return True
    return bool(spelled) and spelled[-1] == "-fpack-struct"


def build_packing_scoped(reader: _F) -> _F:
    """Tell the DWARF readers under *reader* whether its options pack records.

    The options are *reader*'s own keywords, or those of its ``compile`` context.
    """

    @functools.wraps(reader)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        context = kwargs.get("compile")
        own = kwargs if context is None else vars(context)
        options = own.get("gcc_options"), own.get("gcc_option_tokens") or ()
        token = _BUILD_PACKS.set(_packs(*options))
        try:
            return reader(*args, **kwargs)
        finally:
            _BUILD_PACKS.reset(token)

    return cast("_F", wrapper)


def _packs_records(cu: Any) -> bool:
    """Whether every record of *cu* is packed (``-fpack-struct``), as the dump's
    own options or GCC's producer say: no member then shows the alignment of its
    record."""
    if _BUILD_PACKS.get():
        return True
    try:
        producer = cu.get_top_DIE().attributes.get("DW_AT_producer")
    except Exception:  # noqa: BLE001 - the walk meets and reports the defect
        return False
    raw = b"" if producer is None else producer.value
    return (b"-fpack-struct" if isinstance(raw, bytes) else "-fpack-struct") in raw


def record_alignment(die: Any) -> int:
    """The alignment in bytes of the record *die* defines, ``0`` for unknown."""
    own = attr_int(die, "DW_AT_alignment")
    unit = getattr(die, "cu", None)
    if own > 0 or unit is None:
        return max(own, 0)
    known = getattr(unit, "_abicheck_alignments", None)
    if known is None:
        known = unit._abicheck_alignments = RecordAlignments()
    return known.of(die)


def alignment_beyond_members(die: Any) -> int:
    """The alignment in bytes the record *die* states if the types of its
    members do not already give it, ``0`` otherwise."""
    own = attr_int(die, "DW_AT_alignment")
    if own <= 0:
        return 0
    held = [
        _member_type(child, getattr(die, "cu", None))
        for child in die.iter_children()
        if child.tag == "DW_TAG_member"
    ]
    given = [
        record_alignment(target)
        if target is not None and target.tag in _RECORDS
        else _type_bytes(target)
        for target in held
    ]
    return own if 0 in given or own > max(given, default=1) else 0


def _extends_alignment(cu: Any) -> bool | None:
    """:func:`_states_alignments` for a unit before DWARF 5 that names its
    producer, ``None`` for one that does not."""
    attributes = cu.get_top_DIE().attributes
    producer = attributes.get("DW_AT_producer")
    if producer is None:
        return None
    raw = producer.value
    name = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    if name.startswith(_ASSEMBLY):
        return None  # declares nothing
    gnu = _GNU.match(name)
    if gnu is not None:
        return (
            int(gnu[1]) >= 8 and " -g" in name and "-gstrict-dwarf" not in name.split()
        )
    language = attributes.get("DW_AT_language")
    return "clang" in name and language is not None and language.value in _LANGUAGES_5


@dataclass
class _Shape:
    """What one record's members say about its alignment, in bytes."""

    size: int
    #: The widest member that is no record; ``0`` when a member is undecided.
    widest: int = 1
    #: Record members and bases: where each starts and what defines its type.
    records: list[tuple[int | None, Any]] = field(default_factory=list)
    #: A member spells an alignment, so its producer writes them.
    spelled: bool = False


class RecordAlignments:
    """One dump's record alignments.

    :meth:`add` reads a record from the child list the walk already holds, and
    :meth:`finish` answers once the records inside others are known.
    """

    def __init__(self) -> None:
        self._shapes: dict[tuple[int, int], _Shape] = {}
        self._natural: dict[tuple[int, int], int] = {}
        self._units: dict[int, tuple[Any, bool]] = {}
        self._packs: dict[int, tuple[Any, bool]] = {}
        self._open: list[tuple[RecordType, Any]] = []

    def add(self, record: RecordType, die: Any, children: Iterable[Any]) -> None:
        """Note *record*, which *die* defines."""
        own = attr_int(die, "DW_AT_alignment")
        if own > 0:
            record.alignment_bits = own * 8
            return
        self._open.append((record, die))
        self._shapes[self._key(die)] = _shape(die, children)

    def finish(self) -> None:
        """Set the alignment of each noted record that its members decide."""
        for record, die in self._open:
            record.alignment_bits = self.of(die) * 8 or None
        self._open.clear()

    def of(self, die: Any) -> int:
        """The alignment in bytes the members of *die* decide, ``0`` for none."""
        key = self._key(die)
        shape = self._shapes.get(key)
        if shape is None:
            shape = self._shapes[key] = _shape(die, die.iter_children())
        stated = self._stated(die.cu)
        return self._default(die) if shape.spelled or stated else 0

    def _key(self, die: Any) -> tuple[int, int]:
        return id(getattr(die, "cu", None)), die.offset

    def _stated(self, cu: Any) -> bool:
        if id(cu) not in self._units:
            self._units[id(cu)] = (cu, _states_alignments(cu))
        return self._units[id(cu)][1]

    def _packed(self, cu: Any) -> bool:
        if id(cu) not in self._packs:
            self._packs[id(cu)] = (cu, _packs_records(cu))
        return self._packs[id(cu)][1]

    def _default(self, die: Any) -> int:
        key = self._key(die)
        if key in self._natural:
            return self._natural[key]
        self._natural[key] = 0  # a record inside itself is malformed: undecided
        shape = self._shapes.get(key)
        if shape is None:  # a second definition, which the walk skipped
            self._stated(die.cu)  # keeps the unit, whose identity is in the key
            shape = _shape(die, die.iter_children())
        widest = 0 if self._packed(die.cu) else shape.widest
        for offset, target in shape.records if widest else ():
            aligned = attr_int(target, "DW_AT_alignment")
            if aligned <= 0:
                aligned = self._default(target)
            if not aligned or offset is None or offset % aligned:
                return 0
            widest = max(widest, aligned)
        if widest and shape.size > 0 and shape.size % widest == 0:
            self._natural[key] = widest
        return self._natural[key]


def omits_union_members(die: Any, children: Iterable[Any]) -> bool:
    """Whether *die* is a union that has a size and names no member.

    GCC describes a variant of an unnamed union, such as the one
    ``typedef union {...} T __attribute__((transparent_union))`` makes, by a
    second DIE without its members. An empty union has size 0 in C and 1 in C++.
    """
    return (
        getattr(die, "tag", None) == "DW_TAG_union_type"
        and attr_int(die, "DW_AT_byte_size") > 1
        and not any(child.tag == "DW_TAG_member" for child in children)
    )


def _shape(die: Any, children: Iterable[Any]) -> _Shape:
    shape = _Shape(attr_int(die, "DW_AT_byte_size"))
    members = [c for c in children if c.tag in ("DW_TAG_member", "DW_TAG_inheritance")]
    if omits_union_members(die, members):
        shape.widest = 0
    for child in members:
        own = child.attributes
        if "DW_AT_external" in own or "DW_AT_declaration" in own:
            continue  # a static member takes no room
        aligned = attr_int(child, "DW_AT_alignment")
        shape.spelled = shape.spelled or aligned > 0
        location = own.get("DW_AT_data_member_location")
        offset = decode_member_location(getattr(location, "value", None))
        if attr_int(child, "DW_AT_virtuality") > 0:
            shape.widest = 0
        if aligned <= 0:
            target = _member_type(child, getattr(die, "cu", None))
            if target is not None and target.tag in _RECORDS:
                shape.records.append((offset, target))
                continue
            aligned = _type_bytes(target)
        placed = "DW_AT_bit_size" in own or (
            offset is not None and aligned > 0 and offset % aligned == 0
        )
        # Otherwise packed, or placed by an expression.
        shape.widest = max(shape.widest, aligned) if placed and shape.widest else 0
        if aligned <= 0:
            shape.widest = 0
    return shape


def _member_type(member: Any, cu: Any) -> Any:
    """The type that decides *member*'s alignment: through typedefs, qualifiers
    and arrays, up to one that carries its own."""
    die = member
    for _ in range(_MAX_DEPTH):
        die = resolve_type_die(die, cu)
        if die is None or attr_int(die, "DW_AT_alignment") > 0:
            return die
        if die.tag not in _THROUGH and (
            die.tag != "DW_TAG_array_type" or "DW_AT_GNU_vector" in die.attributes
        ):
            return die
    return None


def _type_bytes(die: Any) -> int:
    """The default alignment of a type that is no record; ``0``: undecided."""
    if die is None:
        return 0
    own = attr_int(die, "DW_AT_alignment")
    if own > 0:
        return own
    return (
        _type_default_bytes(die, die.cu, _unit_header(die.cu, "address_size"), 0) or 0
    )


def dwarf_variable_alignment_bits(
    die: Any, cu: Any, records: RecordAlignments | None = None
) -> int | None:
    """The declared alignment, in bits, of the variable *die* declares.

    Its own ``DW_AT_alignment`` when present; in a DWARF 5 unit otherwise its
    type's default alignment where DWARF states it (module docstring);
    ``None`` when unknown.
    """
    own = attr_int(die, "DW_AT_alignment")
    if own > 0:
        return own * 8
    if _unit_header(cu, "version") < 5:
        return None
    address_size = _unit_header(cu, "address_size")
    if address_size <= 0:
        return None
    default = _type_default_bytes(
        resolve_type_die(die, cu), cu, address_size, 0, records
    )
    return default * 8 if default else None


def dwarf_variable_alignment_fact(
    die: Any, cu: Any, records: RecordAlignments | None = None
) -> Fact[int | None]:
    """:func:`dwarf_variable_alignment_bits` as a fact: an explicit
    ``DW_AT_alignment``, or a default on a standalone definition, is PRESENT;
    a default read from a declaration or a definition completing one is
    PARTIAL (module docstring); unknown is PRESENT ``None``, as before."""
    bits = dwarf_variable_alignment_bits(die, cu, records)
    if bits is None or attr_int(die, "DW_AT_alignment") > 0:
        return Fact.present(bits)
    attrs = die.attributes
    if "DW_AT_specification" in attrs or "DW_AT_declaration" in attrs:
        return Fact.partial(bits, _LOWER_BOUND, producer="dwarf")
    return Fact.present(bits)


def dwarf_variable_layout_facts(
    die: Any, cu: Any, records: RecordAlignments | None = None
) -> dict[str, Any]:
    """The ``Variable`` layout fields a ``DW_TAG_variable`` states: its type's
    ABI fact (``dwarf_abi_fact``) and its declared alignment (above)."""
    return {
        "type_abi_fact": dwarf_type_abi_fact(die, cu),
        "alignment_bits_fact": dwarf_variable_alignment_fact(die, cu, records),
    }
