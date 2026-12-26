"""Edits of records, bases, enums, typedefs, unions and callbacks."""

from __future__ import annotations

from collections.abc import Callable

from abiforge.model.pairs.changes import (
    Change,
    Edit,
    all_of,
    drop,
    insert,
    pop,
    put,
    replace_entry,
    set_member,
    set_record,
    swap,
)
from abiforge.model.pairs.release import (
    Enum,
    Field,
    Gone,
    Record,
)


def _item(
    enum: str, change_items: Callable[[list[tuple[str, int | None]]], None]
) -> Change:
    return lambda r: change_items(r.enum(enum).items)


def _item_at(items: list[tuple[str, int | None]], name: str) -> int:
    for i, (n, _) in enumerate(items):
        if n == name:
            return i
    raise Gone(name)


def _enum_edits(
    construct: str, enum: str, old: str, prefix: str, mid: str, last: str
) -> list[Edit]:
    low = construct

    def renamed(items: list[tuple[str, int | None]]) -> None:
        i = _item_at(items, mid)
        items[i] = (prefix + "center", items[i][1])

    def revalued(items: list[tuple[str, int | None]]) -> None:
        items[_item_at(items, last)] = (last, 7)

    def removed(items: list[tuple[str, int | None]]) -> None:
        # What follows keeps its value.
        i = _item_at(items, last)
        del items[i]

    def inserted(items: list[tuple[str, int | None]]) -> None:
        items.insert(1, (prefix + "added", None))

    def add(
        name: str, value: int | None
    ) -> Callable[[list[tuple[str, int | None]]], None]:
        return lambda items: items.append((prefix + name, value))

    def swapped(items: list[tuple[str, int | None]]) -> None:
        i, j = _item_at(items, mid), _item_at(items, last)
        items[i], items[j] = (mid, 3), (last, 2)

    def e(cls: str, change: Change) -> Edit:
        return Edit(f"{low}_{cls}", (f"{construct}/{cls}",), change)

    key = {"enum": "enum", "enum_fixed_underlying": "enum", "enum_class": "enum class"}[
        construct
    ]
    under = {"enum": "", "enum_fixed_underlying": "int", "enum_class": ""}[construct]
    new = Enum("PcNew_" + construct, [(prefix + "fresh", 1)], key, under)
    out = [
        e("enumerator_inserted", _item(enum, inserted)),
        e("enumerator_appended", _item(enum, add("appended", 40))),
        e("enumerator_alias_added", _item(enum, add("alias", 1))),
        e("enumerator_renamed", _item(enum, renamed)),
        e("enumerator_values_swapped", _item(enum, swapped)),
        e("enumerator_value_changed", _item(enum, revalued)),
        e("enumerator_removed", _item(enum, removed)),
        e("underlying_type_change", lambda r: setattr(r.enum(enum), "under", "long")),
        e("enum_added", put("enums", new.name, new)),
        e("enum_removed", pop("enums", old)),
        Edit(
            f"{low}_enumerator_appended_again",
            (f"{construct}/enumerator_appended",),
            _item(enum, add("appended_too", 41)),
        ),
        e(
            "scoped_change",
            all_of(
                lambda r: setattr(
                    r.enum(enum),
                    "key",
                    "enum" if construct == "enum_class" else "enum class",
                ),
                lambda r: setattr(r.enum(enum), "under", r.enum(enum).under or "int"),
            ),
        ),
    ]
    if construct != "enum":
        out.append(
            e(
                "became_opaque",
                all_of(
                    pop("enums", old),
                    put(
                        "texts",
                        f"early:{old}",
                        f"{key} {old}{' : int' if under else ''};",
                    ),
                ),
            )
        )
    return out


TYPES: tuple[Edit, ...] = (
    # -- records: the one every call takes, and the one inside it --
    Edit("head_removed", ("struct/remove_head_shifts",), drop("PcRec", "id")),
    Edit("middle_removed", ("struct/remove_middle_shifts",), drop("PcRec", "num")),
    Edit("tail_removed", ("struct/remove_tail_shifts",), drop("PcRec", "last")),
    Edit(
        "cell_middle_removed",
        ("struct/remove_middle_absorbed",),
        drop("PcCell", "sub"),
    ),
    Edit("cell_tail_removed", ("struct/remove_tail_absorbed",), drop("PcCell", "edge")),
    Edit(
        "head_inserted",
        ("struct/insert_head_shifts",),
        insert("PcRec", "tag", Field("fresh_first", "unsigned", 0)),
    ),
    Edit(
        "middle_inserted",
        ("struct/insert_middle_shifts",),
        insert("PcRec", "count", Field("fresh_middle", "int", 0)),
    ),
    Edit(
        "gap_filled",
        ("struct/insert_middle_absorbed",),
        insert("PcRec", "num", Field("fresh_gap", "char", 0)),
    ),
    Edit(
        "tail_inserted",
        ("struct/insert_tail_shifts",),
        insert("PcRec", None, Field("fresh_last", "int", 0)),
    ),
    Edit(
        "cell_tail_filled",
        ("struct/insert_tail_absorbed",),
        insert("PcCell", None, Field("fresh_edge", "unsigned short", 0)),
    ),
    Edit("members_swapped", ("struct/reorder",), swap("PcRec", "tag", "kind")),
    Edit(
        "member_grown",
        ("struct/retype_grows",),
        set_member("PcRec", "count", type="long"),
    ),
    Edit(
        "cell_member_grown",
        ("struct/retype_grows",),
        set_member("PcCell", "size", type="long"),
    ),
    Edit(
        "member_shrunk",
        ("struct/retype_shrinks",),
        set_member("PcRec", "id", type="short"),
    ),
    Edit(
        "cell_member_shrunk",
        ("struct/retype_shrinks",),
        set_member("PcCell", "key", type="int"),
    ),
    Edit(
        "cell_member_refit",
        ("struct/retype_same_layout",),
        set_member("PcCell", "len", type="float"),
    ),
    Edit(
        "base_member_refit",
        ("struct/retype_same_layout",),
        set_member("PcSide", "side", type="float"),
    ),
    Edit(
        "member_aligned",
        ("struct/retype_align_only",),
        set_member("PcRec", "tag", align=16),
    ),
    Edit(
        "cell_member_aligned",
        ("struct/retype_align_only",),
        set_member("PcCell", "sub", align=4),
    ),
    Edit(
        "array_grown",
        ("struct/array_grow_shifts",),
        set_member("PcRec", "text", array="PC_LEN + 4"),
    ),
    Edit(
        "array_filled_gap",
        ("struct/array_grow_absorbed",),
        set_member("PcRec", "text", array="PC_LEN + 1"),
    ),
    Edit(
        "array_shrunk",
        ("struct/array_shrink_shifts",),
        set_member("PcRec", "text", array="PC_LEN - 2"),
    ),
    Edit(
        "array_left_gap",
        ("struct/array_shrink_absorbed",),
        set_member("PcRec", "text", array="PC_LEN - 1"),
    ),
    Edit(
        "became_bitfield",
        ("struct/field_to_bitfield",),
        set_member("PcRec", "count", bits=20),
    ),
    Edit(
        "lost_bitfield",
        ("struct/bitfield_to_field",),
        set_member("PcRec", "hi", bits=0),
    ),
    Edit(
        "bits_widened",
        ("struct/bitfield_width_absorbed",),
        set_member("PcRec", "hi", bits=6),
    ),
    Edit(
        "bits_moved",
        ("struct/bitfield_width_shifts",),
        set_member("PcRec", "hi", bits=30),
    ),
    Edit(
        "member_renamed",
        ("struct/member_rename",),
        set_member("PcRec", "tag", name="mark"),
    ),
    Edit(
        "cell_member_renamed",
        ("struct/member_rename",),
        set_member("PcCell", "code", name="cipher"),
    ),
    Edit(
        "member_const",
        ("struct/member_cv_change",),
        set_member("PcRec", "count", const=True),
    ),
    Edit(
        "member_private",
        ("struct/member_access_change", "class/field_access_narrowed"),
        set_member("PcRec", "id", access="private"),
    ),
    Edit("cell_packed", ("struct/packing_change",), set_record("PcCell", packed=True)),
    Edit(
        "record_aligned", ("struct/record_align_change",), set_record("PcRec", align=32)
    ),
    Edit(
        "record_nontrivial",
        ("struct/record_triviality_change",),
        set_record("PcRec", dtor=True),
    ),
    Edit("info_opaque", ("struct/record_opaque",), set_record("PcInfo", visible=False)),
    Edit("spare_removed", ("struct/record_removed",), pop("records", "PcSpare")),
    Edit(
        "record_added",
        ("struct/record_added",),
        put("records", "PcFresh", Record("PcFresh", [Field("fresh", "int", 0)])),
    ),
    Edit(
        "record_added_again",
        ("struct/record_added",),
        put(
            "records",
            "PcFreshTwo",
            Record("PcFreshTwo", [Field("fresh_two", "int", 0)]),
        ),
    ),
    Edit(
        "member_initialized",
        ("class/member_initializer_added",),
        set_member("PcRec", "count", init="1"),
    ),
    # -- bases --
    Edit(
        "base_removed",
        ("inheritance/base_remove",),
        lambda r: r.record("PcRec").bases.remove(("", "PcBase")),
    ),
    Edit(
        "base_added",
        ("inheritance/base_add_nonvirtual",),
        all_of(
            put("texts", "early:extra", "struct PcExtra { int extra; };"),
            lambda r: r.record("PcRec").bases.insert(0, ("", "PcExtra")),
        ),
    ),
    Edit(
        "bases_swapped",
        ("inheritance/base_reorder",),
        lambda r: r.record("PcRec").bases.reverse(),
    ),
    Edit(
        "base_grown",
        ("inheritance/base_layout_changed",),
        insert("PcSide", None, Field("fresh_side", "int", 0)),
    ),
    Edit(
        "base_private",
        ("inheritance/base_access_changed",),
        lambda r: r.record("PcRec").bases.__setitem__(
            -1, ("private", r.record("PcRec").bases[-1][1])
        ),
    ),
    # -- enums --
    *_enum_edits("enum", "PcKind", "PcOldKind", "PC_", "PC_B", "PC_C"),
    *_enum_edits(
        "enum_fixed_underlying", "PcLevel", "PcOldLevel", "PC_L_", "PC_MID", "PC_TOP"
    ),
    *_enum_edits("enum_class", "PcMode", "PcOldMode", "", "even", "fast"),
    # -- typedefs, forward declarations and unions --
    Edit(
        "typedef_grown",
        ("typedef/retarget_size_change",),
        replace_entry("typedefs", "PcNum", "typedef long PcNum;"),
    ),
    Edit(
        "typedef_retargeted",
        ("typedef/retarget_same_size",),
        replace_entry("typedefs", "PcNum", "typedef unsigned PcNum;"),
    ),
    Edit(
        "typedef_pointee",
        ("typedef/retarget_pointee",),
        replace_entry("typedefs", "PcLink", "typedef PcRec *PcLink;"),
    ),
    Edit("typedef_removed", ("typedef/typedef_removed",), pop("typedefs", "PcSame")),
    Edit(
        "typedef_added",
        ("typedef/typedef_added",),
        put("typedefs", "PcFreshNum", "typedef PcNum PcFreshNum;"),
    ),
    Edit(
        "typedef_added_for_record",
        ("typedef/typedef_added",),
        put("typedefs", "PcSpare", "typedef PcTwin PcSpare;"),
        "spare_removed",
    ),
    Edit(
        "typedef_added_for_union",
        ("typedef/typedef_added",),
        put("typedefs", "PcOldData", "typedef PcTwinData PcOldData;"),
        "union_removed",
    ),
    Edit(
        "forward_removed",
        ("forward_declaration/forward_removed",),
        lambda r: r.forwards.remove("PcLost"),
    ),
    Edit(
        "forward_added",
        ("forward_declaration/forward_added",),
        lambda r: r.forwards.append("PcFound"),
    ),
    Edit(
        "handle_retargeted",
        ("forward_declaration/handle_retargeted",),
        all_of(
            lambda r: r.forwards.append("PcOther"),
            replace_entry("typedefs", "PcHandle", "typedef struct PcOther *PcHandle;"),
        ),
    ),
    Edit(
        "union_added_absorbed",
        ("union/union_member_added_absorbed",),
        insert("PcData", None, Field("fresh_half", "short", 0)),
    ),
    Edit(
        "union_added_grows",
        ("union/union_member_added_grows",),
        insert("PcData", None, Field("fresh_wide", "double", 0)),
    ),
    Edit(
        "union_removed_absorbed",
        ("union/union_member_removed_absorbed",),
        drop("PcData", "real"),
    ),
    Edit(
        "union_retyped",
        ("union/union_member_retyped_same_size",),
        set_member("PcData", "real", type="unsigned"),
    ),
    Edit(
        "union_resized",
        ("union/union_member_resized",),
        set_member("PcData", "real", type="double"),
    ),
    Edit(
        "union_renamed",
        ("union/union_member_renamed",),
        set_member("PcData", "real", name="decimal"),
    ),
    Edit("union_removed", ("union/union_removed",), pop("records", "PcOldData")),
    Edit(
        "union_added",
        ("union/union_added",),
        put(
            "records",
            "PcFreshData",
            Record("PcFreshData", [Field("fresh_int", "int", 0)], key="union"),
        ),
    ),
    # -- callbacks --
    Edit(
        "callback_param_added",
        ("callback/callback_param_added",),
        replace_entry("typedefs", "PcHook", "typedef int (*PcHook)(int v, int w);"),
    ),
    Edit(
        "callback_param_removed",
        ("callback/callback_param_removed",),
        replace_entry("typedefs", "PcHook", "typedef int (*PcHook)();"),
    ),
    Edit(
        "callback_param_retyped",
        ("callback/callback_param_retyped",),
        replace_entry("typedefs", "PcHook", "typedef int (*PcHook)(double v);"),
    ),
    Edit(
        "callback_return_changed",
        ("callback/callback_return_changed",),
        replace_entry("typedefs", "PcHook", "typedef double (*PcHook)(int v);"),
    ),
    Edit(
        "callback_typedef_removed",
        ("callback/callback_typedef_removed",),
        pop("typedefs", "PcOldHook"),
    ),
    Edit(
        "callback_typedef_added",
        ("callback/callback_typedef_added",),
        put("typedefs", "PcFreshHook", "typedef int (*PcFreshHook)(int v);"),
    ),
    Edit(
        "slot_appended",
        ("callback/ops_slot_appended",),
        insert("PcTab", None, Field("fresh_slot", "PcHook", 0)),
    ),
    Edit(
        "slot_inserted",
        ("callback/ops_slot_inserted",),
        insert("PcTab", "stop", Field("fresh_step", "PcHook", 0)),
    ),
    Edit(
        "slot_reserved_used",
        ("callback/ops_reserved_slot_used",),
        all_of(
            drop("PcTab", "reserved"),
            insert("PcTab", "stop", Field("fresh_used", "PcHook", 0)),
        ),
    ),
)
