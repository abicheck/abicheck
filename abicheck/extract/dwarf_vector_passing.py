# SPDX-License-Identifier: Apache-2.0
"""Where a unit's code takes and returns a 32- or 64-byte vector.

System V x86-64 (psABI 3.2.3) passes ``__m256`` in ``ymm`` only by code built
with AVX, and ``__m512`` in ``zmm`` only by code built with AVX-512F; other code
passes them in memory. So a rebuild with another ``-m`` switch moves the value
at an unchanged declaration, and a caller compiled before reads it elsewhere.
A structure that holds nothing else is passed as the vector is. GCC and Clang
differ on a union of one, which is left out.

i386 and 64-bit Windows never move a structure. A plain vector moves on i386,
where GCC takes a wider one from memory and Clang from several parts, and with
Clang on Windows, which passes the address of each part.

The switches are the ones each unit records (``unit_producer``): GCC writes them
by default, Clang only under ``-grecord-command-line``. A unit that records none
leaves the place unknown. A function with its own ``target`` attribute is passed by that
attribute, which DWARF does not carry.
"""

from __future__ import annotations

from itertools import islice
from typing import Any

from ..dwarf_utils import attr_int, resolve_type_die, unit_producer, vector_byte_size
from ..model.execution_cache import memoized
from ..model.producer_switches import producer_words
from .dwarf_optimizer_units import is_optimizer_producer
from .dwarf_value_abi_trait import VALUE_ABI_TRAIT_UNKNOWN

__all__ = [
    "VECTOR_SLOT",
    "DefinedPlaces",
    "passing_parts",
    "register_bytes",
    "wide_vector",
]

#: What marks a slot's vector place in a value-ABI trait fingerprint.
VECTOR_SLOT = "@vector"
_WIDE = (32, 64)
_MAX_DEPTH = 16
#: Targets as the readers name them, and the registers each passes vectors in.
_SYSV = "x64"
_REGISTERS = {_SYSV: 8, "x86": 3, "win64": 4}
_RECORDS = ("DW_TAG_structure_type", "DW_TAG_class_type")
_UNION = "DW_TAG_union_type"
_ATE_COMPLEX, _ATE_FLOAT, _ATE_DECIMAL = 0x03, 0x04, 0x0F
_CV = (
    "DW_TAG_typedef",
    "DW_TAG_const_type",
    "DW_TAG_volatile_type",
    "DW_TAG_restrict_type",
)

#: ``-march=`` names by the widest vector register each enables. Measured with
#: GCC 9 and 14 and Clang 14 and 20 (``tests/test_dwarf_vector_passing.py``).
_ARCH_BYTES = {
    name: width
    for width, names in {
        16: "i386 i486 i586 i686 pentium pentium-m pentium-mmx pentium2 pentium3 "
        "pentium3m pentium4 pentium4m pentiumpro prescott k6 athlon athlon-xp "
        "amdfam10 athlon-fx athlon64 athlon64-sse3 atom barcelona bonnell btver1 "
        "core2 corei7 eden-x2 eden-x4 goldmont goldmont-plus k8 k8-sse3 lujiazui nano "
        "nano-1000 nano-2000 nano-3000 nano-x2 nano-x4 nehalem nocona opteron "
        "opteron-sse3 penryn silvermont slm tremont westmere x86-64 x86-64-v2",
        32: "alderlake arrowlake arrowlake-s bdver1 bdver2 bdver3 bdver4 broadwell "
        "btver2 clearwaterforest core-avx-i core-avx2 corei7-avx gracemont "
        "grandridge haswell ivybridge lunarlake meteorlake pantherlake raptorlake "
        "sandybridge sierraforest skylake x86-64-v3 yongfeng znver1 znver2 znver3",
        64: "cannonlake cascadelake cooperlake diamondrapids emeraldrapids "
        "graniterapids graniterapids-d icelake-client icelake-server knl knm "
        "rocketlake sapphirerapids skx skylake-avx512 tigerlake x86-64-v4 znver4 "
        "znver5",
    }.items()
    for name in names.split()
}
#: Switches that enable AVX without naming it.
_IMPLY_AVX = frozenset("f16c fma fma4 sha512 sm3 sm4 sse5 xop".split())
#: GCC enables AVX with these from version 14 on, Clang always.
_MAY_IMPLY_AVX = ("vaes", "vpclmulqdq")
#: Switches whose ``-mno-`` form also disables AVX.
_AVX_NEEDS = frozenset("avx sse sse2 sse3 ssse3 sse4 sse4.1 sse4.2".split())

#: And, with Clang alone, AVX-512.
_AVX512_NEEDS = ("fma", "f16c")


@memoized(maxsize=4096)
def register_bytes(producer: str | None) -> tuple[int, int] | None:
    """The least and the most the widest vector register *producer*'s switches
    enable can hold, or ``None`` when it records no x86 switches."""
    if is_optimizer_producer(producer):
        return None  # of the whole link
    switches = _effective(producer_words(producer or ""))
    clang = "clang" in switches
    recorded = any(s.startswith("-grecord-") for s in switches)
    arch = [s[len("-march=") :] for s in switches if s.startswith("-march=")]
    known = _ARCH_BYTES.get(arch[-1]) if arch else 16 if recorded else None
    least, most = (known, known) if known is not None else (16, 64)
    for switch in switches:
        if not switch.startswith("-m") or "=" in switch:
            continue
        name = switch[2:]
        if name.startswith("no-"):
            name = name[3:]
            if name in _AVX_NEEDS:
                least = most = 16
            elif name in ("avx2", "avx512f") or clang and name in _AVX512_NEEDS:
                least, most = min(least, 32), min(most, 32)
            elif name == "evex512":
                least = min(least, 32)
        elif name == "avx10.1-256":
            least = max(least, 32)
            most = 64
        elif name.startswith(("avx512", "avx5124", "avx10")):
            least = most = 64
        elif name.startswith("avx256-"):
            continue  # tunes code that uses AVX already
        elif name.startswith("avx") or name in _IMPLY_AVX:
            least, most = max(least, 32), max(most, 32)
        elif name in _MAY_IMPLY_AVX:
            most = max(most, 32)
    if (least, most) == (16, 64):
        return None
    return least, most


def _effective(switches: list[str]) -> list[str]:
    """*switches* without each ``-mNAME`` or ``-mno-NAME`` a later one repeats
    or reverses: compilers apply the last alone, and none of the first's effects."""
    last = {s.replace("-mno-", "-m", 1): at for at, s in enumerate(switches)}
    return [
        s
        for at, s in enumerate(switches)
        if not s.startswith("-m") or last[s.replace("-mno-", "-m", 1)] == at
    ]


def wide_vector(die: Any, cu: Any, depth: int = 0) -> int | None:
    """The bytes of the one wide vector the type *die* is passed as, if any."""
    while die is not None and die.tag in _CV and depth < _MAX_DEPTH:
        die, depth = resolve_type_die(die, cu), depth + 1
    if die is None or depth >= _MAX_DEPTH:
        return None
    if die.tag == "DW_TAG_array_type":
        element = resolve_type_die(die, cu)
        while element is not None and element.tag in _CV and depth < _MAX_DEPTH:
            element, depth = resolve_type_die(element, cu), depth + 1
        if element is None:
            return None
        if "DW_AT_GNU_vector" in die.attributes:
            size = vector_byte_size(die, attr_int(element, "DW_AT_byte_size"))
            return size if size in _WIDE else None
        # An array has no such size of its own: a structure holding it does.
        size = wide_vector(element, cu, depth + 1) if depth else None
        return size if size and vector_byte_size(die, size) == size else None
    if die.tag not in _RECORDS or attr_int(die, "DW_AT_byte_size") not in _WIDE:
        return None
    member = None
    for child in die.iter_children():
        if child.tag == "DW_TAG_inheritance":
            return None
        if child.tag != "DW_TAG_member" or "DW_AT_external" in child.attributes:
            continue
        if member is not None:
            return None
        member = child
    if member is None:
        return None
    size = wide_vector(resolve_type_die(member, cu), cu, depth + 1)
    return size if size == attr_int(die, "DW_AT_byte_size") else None


def passing_parts(slot: str, trait: str, die: Any, cu: Any, arch: str) -> list[str]:
    """The fingerprint parts of *slot* of the function *die*, whose type has
    *trait*: its triviality, ``@vector`` and a width, or both. *arch* is the
    binary's."""
    triviality, _, width = trait.partition(VECTOR_SLOT)
    parts = [f"{slot}:{triviality}"] if triviality else []
    if not width or arch not in _REGISTERS or (triviality and arch != _SYSV):
        return parts
    target = _Target(arch, unit_producer(cu.get_top_DIE()))
    if arch == "win64" and not target.split:
        return parts
    taken = (0, 0) if slot == "ret" else _taken(int(slot[1:]), die, cu, target)
    return [*parts, f"{slot}{VECTOR_SLOT}:{target.place(int(width), taken)}"]


class _Target:
    """How one unit's code passes vectors."""

    def __init__(self, arch: str, producer: str) -> None:
        self.arch = arch
        self.registers = _REGISTERS[arch]
        self.split = arch != _SYSV and "clang" in producer
        self.least, self.most = register_bytes(producer) or (0, max(_WIDE))

    def place(self, width: int, taken: tuple[int, int]) -> str:
        """Where a vector goes once *taken* registers, at least and at most, are."""
        if width > self.most and not self.split or taken[0] >= self.registers:
            return "memory"
        if width > self.least and (width <= self.most or self.least != self.most):
            return VALUE_ABI_TRAIT_UNKNOWN
        needed = max(1, width // self.least)
        if taken[1] + needed > self.registers and taken[0] != taken[1]:
            return VALUE_ABI_TRAIT_UNKNOWN
        return "register" if needed == 1 else f"{needed} parts"


def _taken(index: int, die: Any, cu: Any, target: _Target) -> tuple[int, int]:
    """The least and the most vector registers the parameters of *die* before
    the *index*-th occupy."""
    least = most = 0
    if target.arch == "win64":
        # Each value takes a position, as does the address of a returned structure.
        result = _plain(resolve_type_die(die, cu), cu)
        most = int(result is not None and result.tag in (*_RECORDS, _UNION))
    earlier = (c for c in die.iter_children() if c.tag == "DW_TAG_formal_parameter")
    for parameter in islice(earlier, index):
        fewest, greatest = _occupied(parameter, cu, target, (least, most))
        least, most = least + fewest, most + greatest
    return least, most


def _occupied(
    parameter: Any, cu: Any, target: _Target, taken: tuple[int, int]
) -> tuple[int, int]:
    type_die = _plain(resolve_type_die(parameter, cu), cu)
    record = type_die is not None and type_die.tag in (*_RECORDS, _UNION)
    wide = None if record and target.arch != _SYSV else wide_vector(type_die, cu)
    if wide:
        place = target.place(wide, taken)
        split = max(1, wide // max(16, target.least)) if target.split else 1
        if target.arch == "win64":
            return 1, split
        if place == "memory":
            return 0, 0
        sure = place != VALUE_ABI_TRAIT_UNKNOWN and not record
        return split if sure else 0, split
    if target.arch == "win64":
        return 1, 1
    if type_die is None:
        return 0, 2
    size = attr_int(type_die, "DW_AT_byte_size")
    if "DW_AT_GNU_vector" in type_die.attributes:
        element = resolve_type_die(type_die, cu)
        held = attr_int(element, "DW_AT_byte_size") if element is not None else 0
        size = vector_byte_size(type_die, held) or 0
        if target.arch == _SYSV:
            return int(size == 16), 1
        return 0, int(size == 16)
    if target.arch != _SYSV:
        return 0, 0
    if record:
        return 0, 2 if size <= 16 else 0
    if type_die.tag != "DW_TAG_base_type":
        return 0, 0
    # A long double is passed in memory and a __float128 in a register.
    encoding = attr_int(type_die, "DW_AT_encoding")
    if encoding == _ATE_COMPLEX:
        return int(size <= 8), 2 if size == 16 else int(size <= 8)
    if encoding in (_ATE_FLOAT, _ATE_DECIMAL):
        return int(size <= 8), 1
    return 0, 0


def _plain(die: Any, cu: Any) -> Any:
    """*die* without its typedefs and qualifiers."""
    for _ in range(_MAX_DEPTH):
        if die is None or die.tag not in _CV:
            return die
        die = resolve_type_die(die, cu)
    return None


class DefinedPlaces:
    """The vector places of one unit's functions, stated by their definitions.

    A caller's unit declares the same function under its own switches, and a
    class declares its members in every unit that includes it. Only the unit
    that holds the code says where that code takes a value.
    """

    def __init__(self) -> None:
        self._declared: dict[int, tuple[str, list[str]]] = {}
        self._completed: set[int] = set()

    def record(
        self, traits: dict[str, str], key: str, parts: list[str], die: Any
    ) -> None:
        """Add *key*'s *parts*, read from *die*, to *traits*."""
        placed = [part for part in parts if VECTOR_SLOT in part]
        if "DW_AT_declaration" in die.attributes:
            if placed:
                self._declared[die.offset] = key, placed
                placed = []
        _merge(traits, key, [p for p in parts if VECTOR_SLOT not in p], placed)

    def completes(self, die: Any, cu: Any) -> None:
        """Note the declaration in this unit that *die* is the definition of."""
        named = die.attributes.get("DW_AT_specification")
        if named is not None:
            base = 0 if named.form == "DW_FORM_ref_addr" else cu.cu_offset
            self._completed.add(named.value + base)

    def settle(self, traits: dict[str, str]) -> None:
        """State the places of the members this unit defines."""
        for offset in self._completed & self._declared.keys():
            key, placed = self._declared[offset]
            _merge(traits, key, [], placed)


def _merge(
    traits: dict[str, str], key: str, plain: list[str], placed: list[str]
) -> None:
    """Two definitions that disagree, as inline ones can, leave a place unknown."""
    known = [part for part in traits.get(key, "").split("|") if part]
    slots = dict(p.split(":", 1) for p in known if VECTOR_SLOT in p)
    for slot, place in (part.split(":", 1) for part in placed):
        same = slots.get(slot, place) == place
        slots[slot] = place if same else VALUE_ABI_TRAIT_UNKNOWN
    plain = plain or [part for part in known if VECTOR_SLOT not in part]
    parts = [*plain, *(f"{slot}:{place}" for slot, place in slots.items())]
    if parts:
        traits[key] = "|".join(sorted(parts, key=_slot_order))


def _slot_order(part: str) -> tuple[int, bool]:
    slot = part.partition(":")[0].partition("@")[0]
    return (-1 if slot == "ret" else int(slot[1:])), VECTOR_SLOT in part
