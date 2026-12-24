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

from typing import Any

from ..dwarf_utils import attr_int, resolve_type_die, unit_producer, vector_byte_size
from ..model.execution_cache import memoized
from .dwarf_value_abi_trait import VALUE_ABI_TRAIT_UNKNOWN

__all__ = ["VECTOR_SLOT", "passing_parts", "register_bytes", "wide_vector"]

#: What marks a slot's vector place in a value-ABI trait fingerprint.
VECTOR_SLOT = "@vector"
_WIDE = (32, 64)
_MAX_DEPTH = 16
#: Targets as the readers name them, and the registers each passes vectors in.
_SYSV = "x64"
_REGISTERS = {_SYSV: 8, "x86": 3, "win64": 4}
_RECORDS = ("DW_TAG_structure_type", "DW_TAG_class_type")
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


@memoized(maxsize=4096)
def register_bytes(producer: str | None) -> tuple[int, int] | None:
    """The least and the most the widest vector register *producer*'s switches
    enable can hold, or ``None`` when it records no x86 switches."""
    switches = (producer or "").split()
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
            elif name in ("avx2", "avx512f"):
                least, most = min(least, 32), min(most, 32)
            elif name == "evex512":
                least = min(least, 32)
        elif name == "avx10.1-256":
            least = max(least, 32)
            most = 64
        elif name.startswith(("avx512", "avx5124", "avx10")):
            least = most = 64
        elif name.startswith("avx") or name in _IMPLY_AVX:
            least, most = max(least, 32), max(most, 32)
        elif name in _MAY_IMPLY_AVX:
            most = max(most, 32)
    if (least, most) == (16, 64):
        return None
    return least, most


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


def passing_parts(slot: str, trait: str, cu: Any, arch: str) -> list[str]:
    """The fingerprint parts of *slot*, whose type has *trait*: its triviality,
    ``@vector`` and a width, or both. *arch* is the binary's."""
    triviality, _, width = trait.partition(VECTOR_SLOT)
    parts = [f"{slot}:{triviality}"] if triviality else []
    registers = _REGISTERS.get(arch)
    if not width or registers is None or (triviality and arch != _SYSV):
        return parts
    if slot != "ret" and int(slot[1:]) >= registers:
        return parts  # in memory once the earlier ones took the registers
    producer = unit_producer(cu.get_top_DIE())
    split = arch != _SYSV and "clang" in producer
    if arch == "win64" and not split:
        return parts
    place = _place(int(width), register_bytes(producer), split)
    return [*parts, f"{slot}{VECTOR_SLOT}:{place}"]


def _place(width: int, held: tuple[int, int] | None, split: bool) -> str:
    least, most = held or (0, max(_WIDE))
    if width <= least:
        return "register"
    if width <= most or (split and least != most):
        return VALUE_ABI_TRAIT_UNKNOWN
    return f"{width // most} parts" if split else "memory"
