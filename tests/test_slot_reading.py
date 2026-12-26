# SPDX-License-Identifier: Apache-2.0
"""``compare/slot_reading.py`` against an oracle that never parses a type.

Two spellings come from derivations around a scalar, so the oracle knows the
answer: the same derivations, and at each end two scalars with the size and sign
that the host's C compiler gives them (``ctypes``). The old-client proof is in
``test_scalar_slot_rule.py``.
"""

from __future__ import annotations

import ctypes
import sys

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.compare.cxx_type_identity import FILE_SCOPE, CxxTypeNames, Slot
from abicheck.compare.slot_reading import plain_char_sign, reads_alike
from abicheck.compare.typedef_type_identity import CTypeNames
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.dwarf_facts import AdvancedDwarfMetadata
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.fact import Fact
from abicheck.policy.binary_gated_contract import demote_unproven_binary_api_breaks

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the oracle needs an LP64 host"
)

_SCALARS = {
    "signed char": ctypes.c_byte,
    "unsigned char": ctypes.c_ubyte,
    "short": ctypes.c_short,
    "unsigned short int": ctypes.c_ushort,
    "int": ctypes.c_int,
    "unsigned": ctypes.c_uint,
    "long int": ctypes.c_long,
    "unsigned long": ctypes.c_ulong,
    "long long": ctypes.c_longlong,
    "unsigned long long int": ctypes.c_ulonglong,
    "float": ctypes.c_float,
    "double": ctypes.c_double,
    "_Bool": ctypes.c_bool,
}
#: Two scalars in one derivation, so that a callback can differ in one of them.
_DERIVATIONS = [
    "{a} *",
    "const {a} *",
    "{a} **",
    "{a} &",
    "{a} &&",
    "{a}[3]",
    "{a}[4]",
    "{a}[3][4]",
    "{a}[3]*",
    "{a}*[3]",
    "{a} (*)({b})",
    "{a} (*)({b}, ...)",
    "{a} (*)({b} *)",
    "void (*)({a}, {b} (*)({a}))",
    "rec_t<{a}>",
]


def _reading(scalar: str) -> tuple[int, object]:
    ctype = _SCALARS[scalar]
    if ctype in (ctypes.c_float, ctypes.c_double, ctypes.c_bool):
        return ctypes.sizeof(ctype), ctype
    return ctypes.sizeof(ctype), ctype(-1).value < 0


_names = st.sampled_from(sorted(_SCALARS))
_shapes = st.sampled_from(_DERIVATIONS)


@settings(max_examples=400, deadline=None)
@given(_shapes, _shapes, _names, _names, _names, _names, st.booleans())
def test_types_read_alike_exactly_when_shape_and_scalars_do(
    shape: str, other: str, a: str, b: str, c: str, d: str, same_shape: bool
) -> None:
    other = shape if same_shape else other
    slots = CxxTypeNames(AbiSnapshot(library="l", version="1")).slots
    before = slots[Slot(shape.format(a=a, b=b), False, FILE_SCOPE)]
    after = slots[Slot(other.format(a=c, b=d), False, FILE_SCOPE)]
    pairs = [(a, c)] + ([(b, d)] if "{b}" in shape else [])
    expected = shape == other and all(_reading(x) == _reading(y) for x, y in pairs)
    # Nothing declares the template, so its instances prove nothing.
    expected = expected and "<" not in shape
    assert before is not None and after is not None
    assert reads_alike(before, after, None, None) is expected


@pytest.mark.parametrize("sign", list(FundamentalEncoding)[:2])
def test_a_plain_char_reads_as_the_build_says(sign: FundamentalEncoding) -> None:
    names = CTypeNames(AbiSnapshot(library="l", version="1"))
    char, schar, uchar = (
        names.types[f"{name} *", False]
        for name in ("char", "signed char", "unsigned char")
    )
    assert char and schar and uchar
    signed = sign is FundamentalEncoding.SIGNED
    assert reads_alike(char, schar, sign, sign) is signed
    assert reads_alike(uchar, char, sign, sign) is not signed
    # A sign that nothing states proves nothing, not even for one name.
    assert reads_alike(char, char, sign, sign)
    assert not reads_alike(char, char, None, None)
    assert not reads_alike(char, schar, None, None)
    assert not reads_alike(char, uchar, None, None)


@pytest.mark.parametrize(
    ("header", "debug", "expected"),
    [
        (None, set(), None),
        ("signed", set(), "signed"),
        (None, {8}, "unsigned"),
        ("unsigned", {8}, "unsigned"),
        ("signed", {8}, None),  # the two sources disagree
        (None, {6, 8}, None),  # two translation units disagree
        ("signed", {6, 8}, None),  # the header target settles neither of them
    ],
)
def test_the_sign_of_plain_char_needs_agreeing_evidence(
    header: str | None, debug: set[int], expected: str | None
) -> None:
    snap = AbiSnapshot(library="l", version="1")
    if header:
        snap.ast_toolchain = {"sysv_plain_char_encoding": header}
    snap.declarations.debug_advanced = AdvancedDwarfMetadata(plain_char_encodings=debug)
    found = plain_char_sign(snap)
    assert (found.value if found else None) == expected


@pytest.mark.parametrize(
    ("other", "proven"),
    [
        ("void *", True),
        ("struct S *", True),
        ("double", True),
        ("union U *", True),
        ("_Bool", True),
        # Compiler options: -mlong-double-64, -fshort-wchar, -fshort-enums.
        ("enum E *", False),
        ("enum E", False),
        # Nothing declares this name.
        ("T *", False),
        ("long double", False),
        ("long double _Complex *", False),
        ("wchar_t", False),
    ],
)
def test_an_equal_name_proves_nothing_where_an_option_defines_it(
    other: str, proven: bool
) -> None:
    names = CTypeNames(AbiSnapshot(library="l", version="1"))
    before = names.types[f"void (*)({other}, long)", False]
    after = names.types[f"void (*)({other}, long long)", False]
    assert before is not None and after is not None
    assert reads_alike(before, after, None, None) is proven


_X87 = AbiFundamental(FundamentalEncoding.X87_EXTENDED, 16, 16)
_BINARY64 = AbiFundamental(FundamentalEncoding.FLOAT, 8, 8)


@pytest.mark.parametrize("changed", ["none", "parameter", "return"])
@pytest.mark.parametrize("retyped", ["parameter", "return"])
def test_a_slot_with_the_same_spelling_can_still_break_the_call(
    retyped: str, changed: str
) -> None:
    """``-mlong-double-64`` changes a ``long double`` slot and no spelling."""

    def side(version: str, pointer: str, wide: dict[str, AbiFundamental]):
        fact = {k: Fact.present(v, producer="castxml") for k, v in wide.items()}
        in_params = retyped == "parameter"
        return AbiSnapshot(
            library="l",
            version=version,
            elf=ElfMetadata(machine="EM_X86_64", elf_class=64),
            from_headers=True,
            functions=[
                Function(
                    name="take",
                    mangled="take",
                    is_extern_c=True,
                    declared_in_headers_fact=Fact.present(True, producer="castxml"),
                    return_type="long double" if in_params else pointer,
                    return_type_abi_fact=fact["return"] if in_params else None,
                    params=[
                        Param(
                            name="w",
                            type="long double",
                            type_abi_fact=fact["parameter"],
                        ),
                        *([Param(name="p", type=pointer)] if in_params else []),
                    ],
                )
            ],
        )

    before = {"parameter": _X87, "return": _X87}
    after = before | ({changed: _BINARY64} if changed != "none" else {})
    result = compare(side("1", "long *", before), side("2", "long long *", after))
    kind = (
        ChangeKind.FUNC_PARAMS_CHANGED
        if retyped == "parameter"
        else ChangeKind.FUNC_RETURN_CHANGED
    )
    (found,) = [c for c in result.changes if c.kind is kind]
    # A retyped return leaves only the parameter as an unchanged slot.
    broken = changed == "parameter" or (changed == "return" and retyped == "parameter")
    assert found.binary_preserved is not broken


def test_a_frozen_namespace_is_not_reported_as_demoted() -> None:
    sides = [
        _side(v, s, headers=False, machine="EM_X86_64")
        for v, s in (("1", "long *"), ("2", "long long *"))
    ]
    (change,) = [c for c in compare(*sides).changes if c.binary_preserved]
    change.modulation_reason = change.modulation_rule = None
    assert demote_unproven_binary_api_breaks([change], *sides) == [change]
    change.modulation_reason = change.modulation_rule = None
    change.frozen_namespace_violation = "take"
    assert demote_unproven_binary_api_breaks([change], *sides) == []
    assert change.modulation_rule is None


def _side(version: str, spelling: str, *, headers: bool, machine: str) -> AbiSnapshot:
    declared = {"declared_in_headers_fact": Fact.present(True, producer="castxml")}
    return AbiSnapshot(
        library="l",
        version=version,
        elf=ElfMetadata(machine=machine, elf_class=64),
        from_headers=headers,
        functions=[
            Function(
                name="take",
                mangled="take",
                return_type="void",
                params=[Param(name="v", type=spelling)],
                **(declared if headers else {}),
            )
        ],
    )


@pytest.mark.parametrize(
    ("old", "new", "headers", "machine", "verdict"),
    [
        ("long *", "long long *", True, "EM_X86_64", Verdict.API_BREAK),
        ("long *", "long long *", False, "EM_X86_64", Verdict.COMPATIBLE_WITH_RISK),
        # ``long`` has 4 bytes elsewhere, so another target proves nothing.
        ("long *", "long long *", True, "EM_386", Verdict.BREAKING),
        ("long *", "unsigned long *", True, "EM_X86_64", Verdict.BREAKING),
        ("long *", "const long long *", True, "EM_X86_64", Verdict.BREAKING),
        ("long *", "long long **", True, "EM_X86_64", Verdict.BREAKING),
    ],
)
def test_a_source_only_change_needs_source_evidence_and_the_target(
    old: str, new: str, headers: bool, machine: str, verdict: Verdict
) -> None:
    sides = [
        _side(v, s, headers=headers, machine=machine)
        for v, s in (("1", old), ("2", new))
    ]
    result = compare(*sides)
    found = [c for c in result.changes if c.kind is ChangeKind.FUNC_PARAMS_CHANGED]
    assert len(found) == 1
    assert result.verdict is verdict
    assert found[0].binary_preserved is (verdict is not Verdict.BREAKING)


def test_a_name_from_a_scope_is_not_resolved_by_its_spelling() -> None:
    """Inside a namespace ``row`` may be another typedef; ``long`` may not."""

    def side(version: str, spelling: str) -> AbiSnapshot:
        return AbiSnapshot(
            library="l",
            version=version,
            elf=ElfMetadata(machine="EM_X86_64", elf_class=64),
            typedefs={"row": spelling},
            types=[
                RecordType(
                    name="n::Rec",
                    qualified_name="n::Rec",
                    kind="struct",
                    size_bits=128,
                    fields=[
                        TypeField(name="direct", type=f"{spelling} *", offset_bits=0),
                        TypeField(
                            name="mixed",
                            type=f"void (*)(row, {spelling} *)",
                            offset_bits=64,
                        ),
                    ],
                )
            ],
        )

    result = compare(side("1", "long"), side("2", "long long"))
    preserved = {
        c.field_name: c.binary_preserved
        for c in result.changes
        if c.kind is ChangeKind.TYPE_FIELD_TYPE_CHANGED
    }
    assert preserved == {"direct": True, "mixed": False}
