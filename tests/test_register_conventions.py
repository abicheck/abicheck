# SPDX-License-Identifier: Apache-2.0
"""Where each psABI puts a small aggregate, from the published rules.

The compilers' own answer is ``test_value_passing_integration.py``. This table
is read from the documents, so it runs where no cross compiler does.
"""

from __future__ import annotations

import pytest

from abicheck.compare.record_return_convention import Piece, return_convention
from abicheck.compare.register_conventions import ByUse, differ, rule_of
from abicheck.compare.value_passing import passing_side
from abicheck.elf_metadata import ElfMetadata
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.lp64_scalars import lp64_scalar

_TARGETS = {
    "aarch64": ("EM_AARCH64", 64, 0),
    "armhf": ("EM_ARM", 32, 0x400),
    "ppc64le": ("EM_PPC64", 64, 2),
    "riscv64d": ("EM_RISCV", 64, 4),
    "riscv64f": ("EM_RISCV", 64, 2),
    "loongarch64d": ("EM_LOONGARCH", 64, 3),
    "loongarch64f": ("EM_LOONGARCH", 64, 2),
    "s390x": ("EM_S390", 64, 0),
    "mips64": ("EM_MIPS", 64, 0x80000007),
    "sparc64": ("EM_SPARCV9", 64, 0),
    "ppc64v1": ("EM_PPC64", 64, 1),
    "riscv32d": ("EM_RISCV", 32, 4),
    "riscv32f": ("EM_RISCV", 32, 2),
    "aarch64ilp32": ("EM_AARCH64", 32, 0),
    "s390": ("EM_S390", 32, 0),
    "mipsn32": ("EM_MIPS", 32, 0x80000027),
}
_SCALARS = {
    "f": ("FLOAT", 32),
    "d": ("FLOAT", 64),
    "h": ("FLOAT", 16),
    "i": ("INTEGER", 32),
    "l": ("INTEGER", 64),
    "p": ("POINTER", 64),
    "V": ("VECTOR", 128),
}


def _snapshot(machine: str, elf_class: int, flags: int) -> AbiSnapshot:
    snap = AbiSnapshot(library="l.so", version="1")
    snap.elf = ElfMetadata(machine=machine, elf_class=elf_class, e_flags=flags)
    return snap


def _place(target: str, shape: str) -> str:
    """``fp``, ``general``, ``memory`` or ``undecided``; ``u:`` marks a union."""
    rule = rule_of(_snapshot(*_TARGETS[target]))
    rule = rule.argument if isinstance(rule, ByUse) else rule
    assert callable(rule)
    union, members = shape.startswith("u:"), shape.removeprefix("u:")
    pieces, at, end = [], 0, 0
    for letter in members:
        kind, size = _SCALARS[letter]
        at = 0 if union else (at + size - 1) // size * size
        pieces.append(Piece(at, size, kind, size))
        at += size
        end = max(end, at)
    align = max(piece.align for piece in pieces)
    found = rule((end + align - 1) // align * align, pieces, union)
    if found is None:
        return "undecided"
    if found[0] == "vector" or "FLOAT" in found:
        return "fp"
    return "memory" if found == ("memory",) else "general"


@pytest.mark.parametrize(
    ("target", "places"),
    [
        # AAPCS64 6.8.2: up to four members of one type; over 16 bytes by address.
        (
            "aarch64",
            {
                "fp": "f dddd ffff VV u:ff",
                "general": "fd fi ii u:fi",
                "memory": "ddddd iiiii",
            },
        ),
        # AAPCS32 VFP: the same, anything else in core registers and on the stack.
        ("armhf", {"fp": "f dddd", "general": "fi ddddd ii", "undecided": "h hf"}),
        # ELFv2 2.2.2.3: up to eight members.
        ("ppc64le", {"fp": "f dddddddd VV", "general": "fd ddddddddd ll"}),
        # RISC-V and LoongArch hard float: one or two scalars, one of them
        # floating, each no wider than its register; a union never.
        *(
            (name, {"fp": "f d ff dd fi id", "general": "fff ii pp u:f u:fi"})
            for name in ("riscv64d", "loongarch64d")
        ),
        *(
            (name, {"fp": "f ff fi", "general": "d fd dd"})
            for name in ("riscv64f", "loongarch64f")
        ),
        ("riscv64d", {"memory": "ddd llll", "undecided": "h"}),
        # RV32: the same with a 4-byte word, so 8 bytes fit general registers.
        (
            "riscv32d",
            {"fp": "f d ff dd fi di", "general": "ii u:f", "memory": "dl fff"},
        ),
        ("riscv32f", {"fp": "f ff fi", "general": "d", "memory": "dd di ll"}),
        ("aarch64ilp32", {"fp": "f dddd", "general": "fi di", "memory": "iiiii"}),
        ("s390", {"fp": "f d", "general": "ff i u:f", "memory": "dd iii"}),
        # s390x: a structure of one float or double; 1, 2, 4 or 8 bytes in a
        # general register; any other size by address.
        (
            "s390x",
            {
                "fp": "f d",
                "general": "ff i p u:f u:di",
                "memory": "dd iii",
                "undecided": "V",
            },
        ),
    ],
)
def test_each_shape_is_where_the_psabi_puts_it(
    target: str, places: dict[str, str]
) -> None:
    for place, shapes in places.items():
        for shape in shapes.split():
            assert _place(target, shape) == place, shape


@pytest.mark.parametrize(
    "target",
    [
        ("EM_ARM", 32, 0),  # soft float
        ("EM_RISCV", 64, 0),
        ("EM_386", 32, 0),
        ("EM_RISCV", 32, 0),
        ("EM_MIPS", 32, 0x70001007),  # o32
        ("EM_PPC", 32, 0),
        ("EM_SPARC32PLUS", 32, 0x100),
    ],
)
def test_a_target_without_the_distinction_has_no_rule(
    target: tuple[str, int, int],
) -> None:
    assert rule_of(_snapshot(*target)) is None


#: Read from the MIPSpro n64 ABI handbook, SPARC compliance definition 2.4 and
#: 64-bit PowerPC ELF 1.9, and checked against GCC's and Clang's output. One
#: letter per scalar: ``v`` floating or vector register, ``g`` general; ``M``
#: memory, ``?`` undecided. Upper case holds an array element or nested member.
@pytest.mark.parametrize(
    ("target", "argument", "result"),
    [
        ("mips64", "d:v f:g ff:gg dd:vv ddd:vvv id:gv df:vg", "d:v f:v ff:vv dd:vv"),
        ("mipsn32", "d:v f:g ff:gg dd:vv id:gv df:vg", "d:v f:v ff:vv dd:vv ddd:M"),
        # A structure is always returned in memory, whatever it holds.
        ("s390x", "f:v d:v ff:g i:g dd:M", "f:M d:M i:M ff:M dd:M"),
        ("s390", "f:v d:v ff:g i:g dd:M", "f:M d:M i:M ff:M dd:M"),
        ("mips64", "D:g Di:gg u:d:g u:di:gg [d:g [dd:gg", "ddd:M id:gg df:vv D:g"),
        ("sparc64", "f:v ff:vv fff:vvv id:gv fi:vg ii:gg", "ddd:vvv iii:ggg dd:vv"),
        ("sparc64", "D:v u:di:? u:ip:gg [dd:gg V:? ddd:M", "ddddd:M u:d:?"),
        ("ppc64v1", "f:v d:v D:v V:v i:g p:g dd:g ff:g fi:g", "f:M d:M ii:M"),
        ("ppc64v1", "u:d:? u:di:g u:dd:?", "u:d:M"),
    ],
)
def test_the_value_and_the_result_go_where_the_psabi_puts_them(
    target: str, argument: str, result: str
) -> None:
    rules = rule_of(_snapshot(*_TARGETS[target]))
    assert isinstance(rules, ByUse)
    for rule, cases in ((rules.argument, argument), (rules.result, result)):
        for case in cases.split():
            shape, _, expected = case.rpartition(":")
            union, members = shape.startswith("u:"), shape.removeprefix("u:")
            pieces, at, end = [], 0, 0
            for letter in members.removeprefix("["):
                nested = letter.isupper() and letter != "V"
                kind, size = _SCALARS[letter.lower() if nested else letter]
                held = "nested" if nested or union else "own"
                held = "array" if members[0] == "[" else held
                at = 0 if union else (at + size - 1) // size * size
                pieces.append(Piece(at, size, kind, size, held))
                at += size
                end = max(end, at)
            align = max(piece.align for piece in pieces)
            found = rule((end + align - 1) // align * align, pieces, union)
            if found is None:
                seen = "?"
            elif found[0] == "at":
                seen = "".join(place.split(":")[1][0] for place in found[1:])
            else:
                seen = {"memory": "M", "general": "g", "vector": "v"}[found[0]]
            assert seen == expected, (case, found)


def test_a_scalar_added_in_padding_moves_no_other() -> None:
    before = ("at", "0:vector", "64:general")
    assert not differ(before, (*before, "96:vector"))
    assert differ(before, ("at", "0:general", "64:general"))
    assert differ(before, ("memory",))
    assert differ(("regs", "SSE"), ("regs", "INTEGER"))


@pytest.mark.parametrize("target", [("EM_IA_64", 64, 0), ("EM_PARISC", 32, 0)])
def test_an_unmodeled_target_decides_nothing(target: tuple[str, int, int]) -> None:
    """Never ``None``: that would read as a target where nothing moves."""
    rule = rule_of(_snapshot(*target))
    assert callable(rule)
    assert rule(64, [Piece(0, 64, "FLOAT", 64)], False) is None


def _field(spelling: str, at: int, abi: AbiFundamental | None) -> TypeField:
    field = TypeField("m", spelling, at)
    if abi is not None:
        field.type_abi_fact = Fact.present(abi)
    return field


_X87 = AbiFundamental(FundamentalEncoding.FLOAT, 16, 16)


@pytest.mark.parametrize(
    ("size", "members", "expected"),
    [
        (128, [("double", 0), ("long", 64)], ("regs", "SSE", "INTEGER")),
        (64, [("float", 0), ("int", 32)], ("regs", "INTEGER")),
        (128, [("_Complex double", 0)], ("regs", "SSE", "SSE")),
        (64, [("_Complex float", 0)], ("regs", "SSE")),
        (128, [("long double", 0)], ("x87",)),
        # Steps 4 and 5: X87 merged with SSE is MEMORY, with INTEGER is INTEGER
        # and leaves an X87UP without its X87.
        (128, [("long double", 0), ("double", 0)], ("memory",)),
        (128, [("long double", 0), ("int", 0)], ("memory",)),
        (96, [("int", 0), ("double", 32)], ("memory",)),  # unaligned
        (192, [("long", 0), ("long", 64), ("long", 128)], ("memory",)),
        (128, [("long", 0)], None),  # the second eightbyte is not described
    ],
)
def test_system_v_classes(
    size: int, members: list[tuple[str, int]], expected: tuple[str, ...] | None
) -> None:
    fields = [
        _field(
            spelling, at, _X87 if spelling == "long double" else lp64_scalar(spelling)
        )
        for spelling, at in members
    ]
    assert return_convention(size, fields) == expected


@pytest.mark.parametrize(
    ("spellings", "size"),
    [
        ("char, signed char, unsigned char, bool, _Bool, char8_t", 1),
        ("short, unsigned short int, short int, char16_t", 2),
        ("int, unsigned, signed, unsigned int, const int, char32_t, float", 4),
        ("long, long unsigned int, long long, unsigned long long int, double", 8),
        (
            "long double, wchar_t, unsigned bool, signed unsigned int, struct S, long*",
            0,
        ),
    ],
)
def test_lp64_scalar_sizes(spellings: str, size: int) -> None:
    for spelling in spellings.split(", "):
        abi = lp64_scalar(spelling)
        assert (abi.size if abi else 0) == size, spelling


def _x32_record(*members: tuple[str, int, AbiFundamental | None]) -> RecordType:
    fields = [_field(spelling, at, abi) for spelling, at, abi in members]
    return RecordType(name="R", kind="struct", size_bits=64, fields=fields)


def test_a_pointer_is_as_wide_as_the_library_says() -> None:
    """x32: the pointer after an ``int`` or ``float`` shares its eightbyte."""
    for spelling, encoding, expected in (
        ("float", FundamentalEncoding.FLOAT, ("regs", "INTEGER")),
        ("int", FundamentalEncoding.SIGNED, ("regs", "INTEGER")),
    ):
        first = AbiFundamental(encoding=encoding, size=4, align=4)
        snap = _snapshot("EM_X86_64", 32, 0)
        snap.declarations.types = [
            _x32_record((spelling, 0, first), ("void *", 32, None))
        ]
        side = passing_side(snap)
        assert side is not None
        assert side.convention(side.records_by_name["R"]) == expected


@pytest.mark.parametrize("elf_class", [32, 64])
def test_an_array_of_long_is_as_wide_as_the_data_model(elf_class: int) -> None:
    """RISC-V passes ``{float; long[1]}`` in one register of each file."""
    abi = AbiFundamental(encoding=FundamentalEncoding.FLOAT, size=4, align=4)
    word = elf_class
    fields = [_field("float", 0, abi), _field("long[1]", word, None)]
    snap = _snapshot("EM_RISCV", elf_class, 4)
    snap.declarations.types = [
        RecordType(name="R", kind="struct", size_bits=2 * word, fields=fields)
    ]
    side = passing_side(snap)
    assert side is not None
    assert side.convention(side.records_by_name["R"]) == ("each", "FLOAT", "INTEGER")
