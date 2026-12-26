# SPDX-License-Identifier: Apache-2.0
"""Where each target passes a small aggregate made of decided scalars.

A convention is a tuple that differs between two aggregates of one size exactly
when a caller of the one puts the value where the other is not looked for.
``None`` means the rule leaves it undecided on this evidence. System V x86-64 is
in ``record_return_convention``, which also judges returned records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

from ..model import AbiSnapshot
from .record_return_convention import Piece

__all__ = ["ByUse", "Convention", "Rule", "differ", "rule_of"]

Convention = tuple[str, ...] | None
#: ``(size in bits, scalars, whether a union holds some of them)``.
Rule = Callable[[int, list[Piece], bool], Convention]

_GENERAL = ("general",)
_MEMORY = ("memory",)
#: A convention that places each scalar on its own: ``("at", "0:vector", ...)``.
_AT = "at"


@dataclass(frozen=True)
class ByUse:
    """A target that returns an aggregate by another rule than it takes one."""

    argument: Rule
    result: Rule


def differ(was: tuple[str, ...], now: tuple[str, ...]) -> bool:
    """Whether a caller of *was* and a callee of *now* disagree on a scalar.

    Where each scalar has a place of its own, one added in former padding moves
    none of the others.
    """
    if was[0] != _AT or now[0] != _AT:
        return was != now
    then, since = (dict(e.split(":") for e in side[1:]) for side in (was, now))
    return any(since[at] != then[at] for at in then.keys() & since.keys())


def _placed(pieces: list[Piece], in_vector: Callable[[Piece], bool]) -> Convention:
    return (
        _AT,
        *(f"{p.offset}:{'vector' if in_vector(p) else 'general'}" for p in pieces),
    )


def _homogeneous(
    size: int, pieces: list[Piece], most: int, vectors: tuple[int, ...]
) -> Convention:
    """An aggregate of 1 to *most* scalars of one floating or vector type."""
    kinds = {(piece.kind, piece.size) for piece in pieces}
    if len(kinds) != 1:
        return None
    kind, bits = next(iter(kinds))
    count = len({piece.offset for piece in pieces})
    if kind in ("INTEGER", "POINTER") or (kind == "VECTOR" and bits not in vectors):
        return None
    if count > most or size != count * bits:
        return None
    return ("vector", f"{count}x{bits}-bit")


def aapcs64(size: int, pieces: list[Piece], _union: bool) -> Convention:
    """AAPCS64 6.8.2: homogeneous aggregates of up to four members."""
    found = _homogeneous(size, pieces, 4, (64, 128))
    return found or (("memory",) if size > 128 else _GENERAL)


def aapcs_vfp(size: int, pieces: list[Piece], _union: bool) -> Convention:
    """AAPCS32 with the VFP variant: the same, in ``s0``-``s15``."""
    if any(piece.kind == "FLOAT" and piece.size < 32 for piece in pieces):
        return None  # GCC and Clang differ on a half-precision member
    return _homogeneous(size, pieces, 4, (64, 128)) or _GENERAL


def elfv2(size: int, pieces: list[Piece], _union: bool) -> Convention:
    """64-bit PowerPC ELFv2 2.2.2.3: up to eight members, 16-byte vectors."""
    found = _homogeneous(size, pieces, 8, (128,))
    if found is None:
        return _GENERAL
    # A vector and a floating-point register of 128 bits are different files.
    return (*found, pieces[0].kind)


def _flattened(float_bits: int, word: int = 64) -> Rule:
    """The RISC-V and LoongArch hard-float rule: one or two scalars, at least
    one of them floating, each travel in a register of their own kind. Neither
    compiler counts a pointer as an integer here."""

    def rule(size: int, pieces: list[Piece], union: bool) -> Convention:
        otherwise = _MEMORY if size > 2 * word else _GENERAL
        if union or len(pieces) > 2:
            return otherwise
        if any(p.kind == "FLOAT" and p.size < 32 for p in pieces):
            return None  # only with the half-precision extension
        kinds = [p.kind for p in pieces]
        fits = all(
            p.size <= (float_bits if p.kind == "FLOAT" else word)
            and p.kind in ("FLOAT", "INTEGER")
            for p in pieces
        )
        if not fits or "FLOAT" not in kinds:
            return otherwise
        return ("each", *kinds)

    return rule


def s390x(size: int, pieces: list[Piece], union: bool) -> Convention:
    """A structure of one ``float`` or ``double`` is passed as that scalar."""
    if any(piece.kind == "VECTOR" for piece in pieces):
        return None  # by the vector facility the caller was built for
    if size not in (8, 16, 32, 64):
        return ("memory",)
    if union or len(pieces) > 1 or pieces[0].kind != "FLOAT":
        return _GENERAL
    return ("vector",) if pieces[0].size == size else None


def _mips_argument(_size: int, pieces: list[Piece], _union: bool) -> Convention:
    """MIPS n64: a ``double`` that is itself a member and fills a doubleword."""
    return _placed(
        pieces,
        lambda p: (
            p.held == "own" and (p.kind, p.size) == ("FLOAT", 64) and p.offset % 64 == 0
        ),
    )


def _mips_result(size: int, pieces: list[Piece], _union: bool) -> Convention:
    """A structure of just one or two floating members returns in ``$f0``, ``$f2``."""
    if size > 128:
        return _MEMORY
    floating = len(pieces) <= 2 and all(
        p.held == "own" and p.kind in ("FLOAT", "X87") for p in pieces
    )
    return _placed(pieces, lambda _: floating)


def _sparc(most: int) -> Rule:
    """SPARC V9: each floating scalar in the register of its place."""

    def rule(size: int, pieces: list[Piece], union: bool) -> Convention:
        if size > most:
            return _MEMORY
        kinds = {p.kind for p in pieces}
        # GCC and Clang differ on a short vector and on a union's floating member.
        if "VECTOR" in kinds or (union and not kinds <= {"INTEGER", "POINTER"}):
            return None
        return _placed(
            pieces, lambda p: p.kind in ("FLOAT", "X87") and p.held != "array"
        )

    return rule


def _elfv1_argument(size: int, pieces: list[Piece], union: bool) -> Convention:
    """64-bit PowerPC ELFv1: a structure of one scalar is passed as it."""
    if len({(p.kind, p.size) for p in pieces}) > 1 or not (union or len(pieces) == 1):
        return _GENERAL
    kind, bits = pieces[0].kind, pieces[0].size
    if kind in ("INTEGER", "POINTER") or (kind, bits) == ("VECTOR", 64):
        return _GENERAL
    # GCC and Clang differ on a union of one floating or vector type.
    if union or size != bits or (kind, bits) == ("FLOAT", 128):
        return None
    return ("vector", kind)


def _in_memory(_size: int, _pieces: list[Piece], _union: bool) -> Convention:
    return _MEMORY


def _unmodeled(_size: int, _pieces: list[Piece], _union: bool) -> Convention:
    return None


def _undecided_overlap(rule: Rule) -> Rule:
    """*rule*, which treats a union apart, for scalars that share storage with no
    union in sight: debug info flattens an anonymous one into its record, and
    then says nothing about one that holds a single member either."""

    def checked(size: int, pieces: list[Piece], union: bool) -> Convention:
        ordered = sorted(pieces, key=lambda piece: piece.offset)
        if not union and any(
            before.offset + before.size > after.offset
            for before, after in pairwise(ordered)
        ):
            return None
        return rule(size, ordered, union)

    return checked


#: By the width of a floating register and of a general one.
_FLATTENED = {
    (bits, word): _undecided_overlap(_flattened(bits, word))
    for bits in (32, 64)
    for word in (32, 64)
}
_S390X = ByUse(_undecided_overlap(s390x), _in_memory)
_MIPS_N64 = ByUse(_undecided_overlap(_mips_argument), _undecided_overlap(_mips_result))
_SPARC_V9 = ByUse(_undecided_overlap(_sparc(128)), _undecided_overlap(_sparc(256)))
_ELFV1 = ByUse(_undecided_overlap(_elfv1_argument), _in_memory)
#: Targets that pass every aggregate of one size in one place.
_UNIFORM = {
    *(("EM_386", 32), ("EM_ARM", 32), ("EM_RISCV", 64), ("EM_LOONGARCH", 64)),
    # Soft-float RV32, MIPS o32, and two that take every aggregate by address.
    *(("EM_RISCV", 32), ("EM_MIPS", 32), ("EM_PPC", 32)),
    *(("EM_SPARC", 32), ("EM_SPARC32PLUS", 32)),
}
_MACHO: dict[str, Rule | str] = {
    "X86_64": "sysv",
    "ARM64": aapcs64,
    "ARM64E": aapcs64,
}


def rule_of(snap: AbiSnapshot) -> Rule | ByUse | str | None:
    """*snap*'s rule, ``"sysv"`` for System V x86-64, ``None`` for a target that
    passes every aggregate of one size in one place. A target with no model gets a
    rule that decides nothing."""
    elf = snap.elf
    if elf is None:
        cpu = snap.macho.cpu_type.upper() if snap.macho is not None else ""
        # Apple passes these aggregates by the same two rules.
        return _MACHO.get(cpu)
    flags = elf.e_flags
    target = (elf.machine, elf.elf_class)
    if elf.machine == "EM_X86_64":  # x32 classifies its aggregates the same way
        return "sysv"
    if elf.machine == "EM_AARCH64":
        return aapcs64
    if target == ("EM_ARM", 32) and flags & 0x400:  # EF_ARM_ABI_FLOAT_HARD
        return aapcs_vfp
    if target == ("EM_PPC64", 64) and flags & 3 == 2:  # EF_PPC64_ABI
        return elfv2
    if elf.machine == "EM_RISCV" and flags & 6 in (2, 4):  # EF_RISCV_FLOAT_ABI
        return _FLATTENED[32 if (flags & 6) == 2 else 64, elf.elf_class]
    if target == ("EM_LOONGARCH", 64) and flags & 7 in (2, 3):
        return _FLATTENED[32 if flags & 7 == 2 else 64, 64]
    if elf.machine == "EM_S390":
        return _S390X
    if target == ("EM_MIPS", 64) or (
        target == ("EM_MIPS", 32) and flags & 0x20  # EF_MIPS_ABI2: n32
    ):
        return _MIPS_N64
    if target == ("EM_SPARCV9", 64):
        return _SPARC_V9
    if target == ("EM_PPC64", 64) and flags & 3 == 1:
        return _ELFV1
    return None if target in _UNIFORM or not elf.machine else _unmodeled
