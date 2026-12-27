"""Reserved bytes put into use, retired, or divided another way.

The oracle is ``ctypes``: it lays both versions of a structure out with the
platform's own C rules, and the expected answer is read from those offsets.
"""

from __future__ import annotations

import ctypes
import itertools

import pytest

from abicheck.compare.reserved_space import (
    Slot,
    reserved_space_uses,
    value_classes,
)
from abicheck.compare.type_layout_diff import diff_struct_layouts
from abicheck.diff_types import _diff_type_fields
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout

_C = {
    "char": ctypes.c_char,
    "short": ctypes.c_short,
    "int": ctypes.c_int,
    "float": ctypes.c_float,
    "double": ctypes.c_double,
    "long long": ctypes.c_longlong,
    "void *": ctypes.c_void_p,
    "void (*)(int)": ctypes.CFUNCTYPE(None, ctypes.c_int),
}
C_SNAPSHOTS = tuple(
    AbiSnapshot(library="l", version=v, language_profile="c") for v in "12"
)
USED = ChangeKind.USED_RESERVED_FIELD
#: What a field edit in added padding or reserved bytes may be called.
HARMLESS = {USED, ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE}

Field = tuple[str, str, int]  # name, element type, count (0: no array)


def _layout(fields: tuple[Field, ...]):
    def member(element: str, count: int):
        return _C[element] * count if count else _C[element]

    return type(
        "S",
        (ctypes.Structure,),
        {"_fields_": [(n, member(t, c)) for n, t, c in fields]},
    )


def _spelling(element: str, count: int) -> str:
    return f"{element}[{count}]" if count else element


def _record(fields: tuple[Field, ...], **facts) -> RecordType:
    layout = _layout(fields)
    return RecordType(
        name="S",
        kind="struct",
        size_bits=ctypes.sizeof(layout) * 8,
        alignment_bits=ctypes.alignment(layout) * 8,
        fields=[
            TypeField(name=n, type=_spelling(t, c), offset_bits=_at(layout, n) * 8)
            for n, t, c in fields
        ],
        **facts,
    )


def _at(layout, name: str) -> int:
    return getattr(layout, name).offset


def _bytes(layout, name: str) -> set[int]:
    field = getattr(layout, name)
    return set(range(field.offset, field.offset + field.size))


def _debug(fields: tuple[Field, ...], *, alignment: bool) -> DwarfMetadata:
    layout = _layout(fields)
    struct = StructLayout(
        name="S",
        byte_size=ctypes.sizeof(layout),
        alignment=ctypes.alignment(layout) if alignment else 0,
        fields=[
            FieldInfo(n, _spelling(t, c), _at(layout, n), getattr(layout, n).size)
            for n, t, c in fields
        ],
    )
    return DwarfMetadata(structs={"S": struct}, has_dwarf=True)


def _header(old, new, snapshots=C_SNAPSHOTS):
    return [
        c.kind for c in _diff_type_fields("S", _record(old), _record(new), snapshots)
    ]


def _dwarf(old, new, *, alignment=True):
    return [
        c.kind
        for c in diff_struct_layouts(
            _debug(old, alignment=alignment),
            _debug(new, alignment=alignment),
            snapshots=C_SNAPSHOTS,
        )
    ]


_NAMED = ("a", "char", 0), ("z", "int", 0)
_RESERVED = [(t, c) for t in ("char", "short", "int") for c in (0, 2, 3, 4)]
_NEW_RUNS = [
    run
    for size in (1, 2, 3)
    for run in itertools.product(
        [("char", 0), ("short", 0), ("int", 0), ("char", 3), ("short", 2)], repeat=size
    )
]


def _runs():
    for (element, count), run in itertools.product(_RESERVED, _NEW_RUNS):
        for keep in range(len(run) + 1):
            # The last *keep* pieces stay reserved, the others are new fields.
            split = len(run) - keep
            names = [f"n{i}" if i < split else f"reserved{i}" for i in range(len(run))]
            new = tuple((n, t, c) for n, (t, c) in zip(names, run))
            for last in (True, False):
                tail = () if last else (_NAMED[1],)
                yield (
                    (_NAMED[0], ("reserved", element, count), *tail),
                    (_NAMED[0], *new, *tail),
                )


def test_every_small_split_of_a_reserved_field_agrees_with_the_c_layout():
    accepted = declined = 0
    for old, new in _runs():
        before, after = _layout(old), _layout(new)
        named = [name for name, _, _ in old if name != "reserved"]
        same_shape = (ctypes.sizeof(before), ctypes.alignment(before)) == (
            ctypes.sizeof(after),
            ctypes.alignment(after),
        )
        kept = all(_at(before, name) == _at(after, name) for name in named)
        inside = all(
            _bytes(after, name) <= _bytes(before, "reserved")
            for name, _, _ in new
            if name not in named
        )
        header, dwarf = _header(old, new), _dwarf(old, new)
        if same_shape and kept and inside:
            accepted += 1
            assert set(header) == {USED} or old == new, (old, new, header)
            assert set(dwarf) == {USED}, (old, new, dwarf)
        if not (same_shape and kept):
            declined += 1
            assert USED not in dwarf or not same_shape, (old, new, dwarf)
            assert not set(header) <= {USED} or _is_exact(old, new), (old, new)
    assert accepted > 100 and declined > 100


def _is_exact(old, new) -> bool:
    """The slot's own type under a new name at the same offset: the size and
    alignment detectors report what else changed in the record."""
    return any(
        (t, c) == old[1][1:] and _at(_layout(new), n) == _at(_layout(old), "reserved")
        for n, t, c in new
    )


R = "reserved"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ([(R, "void *", 0)], [("cb", "void (*)(int)", 0)]),
        ([(R, "void *", 4)], [("cb", "void (*)(int)", 0), (R, "void *", 3)]),
        ([("n", "int", 0), ("_pad", "char", 4)], [("n", "int", 0), ("m", "int", 0)]),
        (
            [("reserved1", "int", 0), ("n", "int", 0), ("reserved2", "int", 0)],
            [("x", "int", 0), ("n", "int", 0), ("y", "short", 0), ("pad", "short", 0)],
        ),
        ([("n", "int", 0), (R, "int", 4)], [("n", "int", 0), (R, "short", 8)]),
    ],
    ids=["callback", "pointer-array", "pad", "two-regions", "redivided"],
)
def test_reserved_bytes_in_use_are_not_a_break(old, new):
    old, new = tuple(old), tuple(new)
    assert set(_header(old, new)) == {USED}
    assert set(_dwarf(old, new)) == {USED}


def test_a_reserved_field_that_keeps_its_name_is_retyped():
    """``void *reserved`` as ``struct p *reserved`` took no reserved bytes: it is
    the same field with another type (catalog case187)."""
    old, new = (((R, "void *", 0),), ((R, "void (*)(int)", 0),))
    assert USED not in _header(old, new)
    assert USED not in _dwarf(old, new)
    assert _header(old, new) and _dwarf(old, new)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # A named field moves, is retyped or disappears.
        (
            [("n", "int", 0), (R, "int", 2), ("t", "int", 0)],
            [("n", "int", 0), (R, "int", 1), ("t", "int", 0), ("x", "int", 0)],
        ),
        (
            [("n", "int", 0), (R, "int", 2), ("t", "int", 0)],
            [("n", "int", 0), ("x", "int", 0), (R, "int", 2)],
        ),
        (
            [("t", "int", 0), (R, "int", 2)],
            [("t", "float", 0), ("x", "int", 0), (R, "int", 0)],
        ),
        # A used field that only looks like the reserved one.
        ([("n", "int", 0), ("data", "int", 4)], [("n", "int", 0), ("data", "int", 3)]),
        # A register-sized record whose slot changes register class.
        (
            [(R, "long long", 0), ("a", "double", 0)],
            [("b", "double", 0), ("a", "double", 0)],
        ),
        (
            [("a", "double", 0), (R, "double", 0)],
            [("a", "double", 0), ("n", "long long", 0)],
        ),
    ],
    ids=["moved", "consumed", "retyped", "not-reserved", "to-sse", "to-integer"],
)
def test_a_real_edit_beside_reserved_bytes_stays_a_break(old, new):
    for kinds in (_header(tuple(old), tuple(new)), _dwarf(tuple(old), tuple(new))):
        assert not set(kinds) <= HARMLESS


def test_a_large_record_is_never_in_registers_so_its_slots_may_change_class():
    old = (("n", "long long", 16), (R, "long long", 2))
    new = (("n", "long long", 16), ("x", "double", 0), (R, "long long", 0))
    assert _header(old, new) == [USED]


def test_missing_evidence_keeps_the_field_findings():
    old = (("n", "int", 0), (R, "int", 4))
    new = (("n", "int", 0), ("t", "int", 0), (R, "int", 3))
    assert _header(old, new) == [USED]
    for drop, sides in itertools.product(("size_bits", "alignment_bits"), (1, 2)):
        a, b = _record(old), _record(new)
        for record in (a, b)[:sides]:
            setattr(record, drop, None)
        if (drop, sides) == ("alignment_bits", 2):
            continue  # bounded by the old members, see below
        kinds = {c.kind for c in _diff_type_fields("S", a, b, C_SNAPSHOTS)}
        assert ChangeKind.TYPE_FIELD_TYPE_CHANGED in kinds
    # Without the language nobody knows whether a derived class owns the tail.
    kinds = {c.kind for c in _diff_type_fields("S", _record(old), _record(new))}
    assert ChangeKind.TYPE_FIELD_TYPE_CHANGED in kinds
    # The same with a data size on both sides is known again.
    sized = [_record(f, data_size_bits=160) for f in (old, new)]
    assert [c.kind for c in _diff_type_fields("S", *sized)] == [USED]


def _packed_header(old, new):
    """What a dump of ``-fpack-struct`` records holds: no alignment."""
    records = [_record(old), _record(new)]
    for record in records:
        record.alignment_bits = None
    return [c.kind for c in _diff_type_fields("S", *records, C_SNAPSHOTS)]


@pytest.mark.parametrize("element", ["char", "short", "int"])
@pytest.mark.parametrize("added", ["char", "short", "int"])
def test_an_unstated_header_alignment_is_bounded_by_the_old_members(element, added):
    size = {"char": 1, "short": 2, "int": 4}
    old = (("n", element, 0), (R, "char", 16), ("t", element, 0))
    kept = 16 - size[added]
    new = (("n", element, 0), ("x", added, 0), (R, "char", kept), ("t", element, 0))
    if _at(_layout(new), "x") != _at(_layout(old), R):
        pytest.skip("the new field does not start where the reserved bytes did")
    if size[added] <= size[element]:
        assert _packed_header(old, new) == [USED]
    else:
        assert not set(_packed_header(old, new)) <= HARMLESS


def _placed(fields, *, size: int, debug: bool):
    """The kinds for a record of *size* bytes given as ``(name, type, bit offset,
    size in bits, whether it is a bit-field)``, with no alignment stated."""
    if debug:
        sides = [
            DwarfMetadata(
                has_dwarf=True,
                structs={
                    "S": StructLayout(
                        "S",
                        size,
                        fields=[
                            FieldInfo(n, t, at // 8, 4, 0, bits)
                            if is_bits
                            else FieldInfo(n, t, at // 8, bits // 8)
                            for n, t, at, bits, is_bits in side
                        ],
                    )
                },
            )
            for side in fields
        ]
        return [c.kind for c in diff_struct_layouts(*sides, snapshots=C_SNAPSHOTS)]
    records = [
        RecordType(
            name="S",
            kind="struct",
            size_bits=size * 8,
            fields=[
                TypeField(
                    n,
                    t,
                    at,
                    is_bitfield=is_bits,
                    bitfield_bits=bits if is_bits else None,
                )
                for n, t, at, bits, is_bits in side
            ],
        )
        for side in fields
    ]
    return [c.kind for c in _diff_type_fields("S", *records, C_SNAPSHOTS)]


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize(("size", "in_registers"), [(16, True), (256, False)])
@pytest.mark.parametrize("offset", [8, 9, 10, 12])
def test_a_misaligned_field_sends_a_small_record_to_memory(
    offset, size, in_registers, debug
):
    """gcc 13 reads ``f(struct S)`` from the stack once ``int x`` is at 9."""
    head = ("n", "long long", 0, 64, False)
    room = size - 8
    old = (head, (R, f"char[{room}]", 64, room * 8, False))
    new = [head, ("x", "int", offset * 8, 32, False)]
    if before := offset - 8:
        new.insert(1, (R, f"char[{before}]", 64, before * 8, False))
    after = size - offset - 4
    if after:
        new.append(("reserved2", f"char[{after}]", (offset + 4) * 8, after * 8, False))
    kinds = _placed((old, tuple(new)), size=size, debug=debug)
    moved = in_registers and offset % 4 != 0
    assert (kinds == [USED]) is not moved


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize("packed_type", ["unsigned int", "unsigned char"])
def test_a_bit_field_bounds_the_alignment_of_no_other_field(debug, packed_type):
    """``unsigned n:1 __attribute__((packed))`` leaves the record at alignment 1,
    and ``int x`` raises it to 4."""
    flag = ("n", packed_type, 0, 1, True)
    old = (flag, (R, "char[7]", 8, 56, False))
    wide = (flag, (R, "char[3]", 8, 24, False), ("x", "int", 32, 32, False))
    narrow = (flag, ("x", "char", 8, 8, False), (R, "char[6]", 16, 48, False))
    assert USED not in _placed((old, wide), size=8, debug=debug)
    assert _placed((old, narrow), size=8, debug=debug) == [USED]


def test_an_unstated_debug_alignment_is_bounded_by_the_old_members():
    old = (("n", "int", 0), (R, "char", 16), ("t", "int", 0))
    fits = (("n", "int", 0), ("x", "int", 0), (R, "char", 12), ("t", "int", 0))
    assert _dwarf(old, fits, alignment=False) == [USED]
    raises = (("n", "short", 0), (R, "char", 16), ("t", "short", 0))
    wide = (("n", "short", 0), (R, "char", 2), ("x", "int", 0), ("p", "int", 0))
    kinds = _dwarf(raises, (*wide, ("t", "short", 0)), alignment=False)
    assert ChangeKind.STRUCT_FIELD_TYPE_CHANGED in kinds


def test_only_plain_values_may_fill_reserved_bytes():
    def snapshot(**facts):
        inner = RecordType(
            name="H", kind="struct", fields=[TypeField("p", "void *")], **facts
        )
        return AbiSnapshot(library="l", version="1", types=[inner])

    trivially_copied = Fact.present(True)
    assert value_classes(snapshot(is_trivially_copyable_fact=trivially_copied), "H")
    assert value_classes(snapshot(), "H") is None
    assert value_classes(snapshot(), "Unknown") is None
    assert value_classes(None, "int &") is None
    assert value_classes(None, "int[]") is None


def test_overlapping_or_unplaced_fields_are_declined():
    general = frozenset({"general"})
    old = [Slot(R, "int[2]", 0, 64, general)]
    good = [Slot("a", "int", 0, 32, general), Slot("b", "int", 32, 32, general)]
    assert reserved_space_uses(old, good, 64, tail_is_private=True)
    for bad in (
        [good[0], Slot("b", "int", 0, 32, general)],
        [good[0], Slot("b", "int", None, 32, general)],
        [good[0], Slot("b", "Class", 32, 32, None)],
        [good[0], Slot("b", "long", 32, 64, general)],
    ):
        assert not reserved_space_uses(old, bad, 64, tail_is_private=True)


@pytest.mark.parametrize("old_type", ["int", "void *"])
@pytest.mark.parametrize("placeholder", ["reserved", "_pad1", "unused"])
def test_a_field_retired_to_reserved_space_is_one_rename(old_type, placeholder):
    old = (("n", "int", 0), ("data", old_type, 0))
    new = (("n", "int", 0), (placeholder, old_type, 0))
    assert _header(old, new) == [ChangeKind.FIELD_RENAMED]
    assert _dwarf(old, new) == [ChangeKind.FIELD_RENAMED]
    # Another type in its place: the field is gone.
    other = (("n", "int", 0), (placeholder, "double", 0))
    assert ChangeKind.TYPE_FIELD_REMOVED in _header(old, other)
    assert ChangeKind.STRUCT_FIELD_REMOVED in _dwarf(old, other)


def test_a_renumbered_reserved_field_is_not_a_public_rename():
    old, new = (("reserved1", "int", 0),), (("reserved2", "int", 0),)
    assert ChangeKind.FIELD_RENAMED not in _header(old, new)
