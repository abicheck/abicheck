# SPDX-License-Identifier: Apache-2.0
"""Read ABI layout and call traits from CastXML record nodes."""

from __future__ import annotations

from xml.etree.ElementTree import Element

from ....model.native_record_layout import (
    ARGUMENT_PASSING_KINDS,
    VTABLE_NUMERIC_FIELDS,
    NativeRecordLayout,
    VirtualTableGroup,
    VirtualTableSlot,
)
from .context import CastxmlParserContext
from .location import optional_int_attr, qualified_name


def native_argument_passing(node: Element) -> str | None:
    value = node.get("arg_passing", "")
    return value if value in ARGUMENT_PASSING_KINDS else None


def native_call_trait(node: Element) -> bool | None:
    kind = native_argument_passing(node)
    return None if kind is None else kind == "can-pass-in-registers"


def _target(ctx: CastxmlParserContext, node: Element, attribute: str) -> str | None:
    key = node.get(attribute)
    if key is None:
        return None
    target = ctx.resolve(key)
    if target is None:
        raise ValueError("unresolved CastXML layout target")
    name = target.get("symbol") or target.get("mangled")
    if not name and target.tag in {"Class", "Struct", "Union"}:
        name = qualified_name(ctx, target)
    if not name:
        raise ValueError("unnamed CastXML layout target")
    return name


def _number(node: Element, attribute: str) -> int:
    return int(node.attrib[attribute])


def _tables(ctx: CastxmlParserContext, node: Element) -> tuple[VirtualTableGroup, ...]:
    try:
        tables = tuple(
            VirtualTableGroup(
                group.attrib["abi"],
                _number(group, "index"),
                _number(group, "address_point"),
                tuple(
                    (_target(ctx, point, "type"), _number(point, "offset"))
                    for point in group.iterfind("AddressPoint")
                ),
                tuple(
                    VirtualTableSlot(
                        _number(slot, "index"),
                        slot.attrib["kind"],
                        _target(ctx, slot, "target"),
                        tuple(
                            (key, _number(slot, key))
                            for key in VTABLE_NUMERIC_FIELDS
                            if key in slot.attrib
                        ),
                    )
                    for slot in group.iterfind("VTableSlot")
                ),
            )
            for group in node.iterfind("VTable")
        )
    except (KeyError, ValueError):
        return ()
    if len({group.table_index for group in tables}) != len(tables) or any(
        group.abi not in {"itanium", "microsoft"}
        or group.table_index < 0
        or group.address_point < 0
        or not group.slots
        for group in tables
    ):
        return ()
    return tuple(sorted(tables, key=lambda group: group.table_index))


def _virtual_bases(
    ctx: CastxmlParserContext, node: Element
) -> tuple[tuple[str, int], ...]:
    try:
        bases = tuple(
            (_target(ctx, base, "type") or "", _number(base, "offset") * 8)
            for base in node.iterfind("VirtualBase")
        )
    except (KeyError, ValueError):
        return ()
    if any(not name or offset < 0 for name, offset in bases):
        return ()
    return tuple(sorted(bases))


def native_layout(
    ctx: CastxmlParserContext, node: Element
) -> NativeRecordLayout | None:
    if node.get("incomplete") == "1":
        return None
    size = optional_int_attr(node, "size")
    data_size = optional_int_attr(node, "dsize")
    if size is None or (data_size is not None and data_size > size):
        data_size = None
    layout = NativeRecordLayout(
        native_argument_passing(node),
        _virtual_bases(ctx, node),
        _tables(ctx, node),
        data_size,
    )
    return layout if any(layout[:3]) or data_size is not None else None
