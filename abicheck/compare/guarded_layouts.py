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
"""Say which layouts rest on a macro that no evidence states.

A stripped library does not tell which processor or feature macros it was built
with. When a public record has a field, or an alignment, that depends on one, a
comparison of headers alone reads the same layout on both sides whatever the
builds did. That is less assurance, not a finding: nothing was observed to change.

The headers do say what the layout is under each macro. When that changes and the
layout under the parser's own setting does not, it is a finding (ADR-095 D7).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import NamedTuple

from ..diff_helpers import make_change
from ..model.arithmetic_type_spellings import is_arithmetic_spelling
from ..model.c_array_declarators import fixed_array
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.debug_evidence import debug_info_evidence
from ..model.entities import RecordType
from ..model.fundamental_type import is_fundamental_type_spelling
from ..model.guarded_layout import (
    SCAN,
    MeasuredLayout,
    layout_change,
    layout_keys,
    layout_scan,
    measured_layouts,
    open_macros,
    plain_layout,
    sources_compared,
    unit_layouts,
)
from ..model.pointer_declarator import is_pointer_spelling
from ..model.snapshot import AbiSnapshot

__all__ = ["guarded_layout_changes", "guarded_layout_warnings"]

_SHOWN = 5


def _listed(names: list[str]) -> str:
    more = len(names) - _SHOWN
    shown = ", ".join(names[:_SHOWN])
    return f"{shown} and {more} more" if more > 0 else shown


def _sizes(snap: AbiSnapshot, record: str) -> str:
    """`` (32 bytes, 64 with __AVX512F__)``, empty when nothing was measured."""
    known = layout_keys(snap).get(record)
    if known is None or known.size_bits is None:
        return ""
    others = [
        f"{layout['size'] // 8} with the other setting of {macro}"
        for macro, layout in sorted(measured_layouts(snap, record).items())
        if layout["size"] != known.size_bits
    ][:_SHOWN]
    if not others:
        return ""
    return f" ({', '.join([f'{known.size_bits // 8} bytes', *others])})"


def _split_records(side: str, snap: AbiSnapshot) -> list[str]:
    if not snap.conditional_fields:
        return []
    split = [
        f"{record} ({_by_options(layouts)})"
        for record in sorted(layout_keys(snap))
        if (layouts := unit_layouts(snap, record))
    ]
    if not split:
        return []
    return [
        f"{side} side: sources that include the headers lay out {_listed(split)}. "
        "A source, or a consumer, reads such a type wrongly when the code it calls "
        "was built with other options"
    ]


def _by_options(layouts: dict[str, MeasuredLayout]) -> str:
    """The size under each source's options, and what differs besides it."""
    sizes = ", ".join(
        f"{layout['size'] // 8} bytes with {options}"
        for options, layout in sorted(layouts.items())
    )
    if len({layout["size"] for layout in layouts.values()}) > 1:
        return sizes
    first, *others = (layouts[options] for options in sorted(layouts))
    what = next((w for other in others if (w := layout_change(first, other))), [])
    return f"{sizes}, {', '.join(what[:_SHOWN])}"


def guarded_layout_warnings(old: AbiSnapshot | None, new: AbiSnapshot) -> list[str]:
    """One line per side whose record layouts rest on an unstated macro."""
    lines = []
    for side, snap in (("old", old), ("new", new)):
        lines += _split_records(side, snap) if snap is not None else []
        macros = open_macros(snap) if snap is not None else {}
        if snap is None or not macros:
            continue
        records = sorted({record for names in macros.values() for record in names})
        shown = [record + _sizes(snap, record) for record in records[:_SHOWN]]
        lines.append(
            f"{side} side: the layout of {_listed([*shown, *records[_SHOWN:]])} "
            f"depends on {_listed(sorted(macros))}, and no build data says whether "
            "the library was built with it. The headers were read with the parser's "
            "own setting, so a build that chose the other one is not seen. Pass "
            "--build-info with compile_commands.json, or the macro as a compiler "
            "option."
        )
    return lines


def _parsed(record: RecordType) -> MeasuredLayout | None:
    if record.size_bits is None or record.alignment_bits is None:
        return None
    return {
        "size": record.size_bits,
        "align": record.alignment_bits,
        "fields": {
            f.name: [f.offset_bits]
            for f in record.fields
            if f.offset_bits is not None and not f.is_bitfield
        },
    }


#: The setting of a snapshot that does not say which ones it was measured with.
_OTHER = "the other setting"


def _under(
    snap: AbiSnapshot, record: str, macro: str, plain: MeasuredLayout
) -> dict[str, MeasuredLayout] | None:
    """The layout of *record* by the setting of *macro*, as far as it is known.

    ``None`` when the layout is *plain* under every setting. A header that turns a
    default round has the old other setting as its own.
    """
    scan = layout_scan(snap)
    here, other = "", _OTHER
    if scan is not None:
        here, other = scan.get("settings", {}).get(macro) or (here, other)
    found = measured_layouts(snap, record).get(macro)
    if found is not None:
        return {here: plain, other: found}
    if scan is None:
        return {}
    if record in scan["same"].get(macro, ()):
        return {here: plain, other: plain}
    if record in scan["depends"].get(macro, ()) or not scan["complete"]:
        return {}
    return None  # The headers do not test it for this record.


def _is_fixed_size(type_name: str) -> bool:
    """Whether no header of the library can change the size of *type_name*."""
    if is_pointer_spelling(type_name) or is_fundamental_type_spelling(type_name):
        return True
    element, _count = fixed_array(type_name) or (type_name, 1)
    return is_arithmetic_spelling(element.replace("std::", ""))


def _with_sizes(
    plain: MeasuredLayout,
    record: RecordType,
    other: RecordType,
    measured: MeasuredLayout | None,
) -> MeasuredLayout:
    """*plain* with the member sizes measured on the other side.

    A parse knows no member sizes. A member of the same type has the same one,
    if that type is not the library's own, which can have changed itself.
    """
    if measured is None:
        return plain
    types = {f.name: f.type for f in other.fields}
    fields = dict(plain["fields"])
    for f in record.fields:
        known = measured["fields"].get(f.name, [])
        if types.get(f.name) != f.type:
            continue
        if record is not other and not _is_fixed_size(f.type):
            continue
        if f.name in fields and len(known) == 2:
            fields[f.name] = [fields[f.name][0], known[1]]
    return {**plain, "fields": fields}


def _assumed(snap: AbiSnapshot) -> bool:
    return (
        snap.from_headers
        and not snap.parsed_with_build_context
        and not snap.build_context_defines
        and not debug_info_evidence(snap).any
    )


class _Pair(NamedTuple):
    """One record on both sides: its key, the record and its parsed layout."""

    old_key: str
    before: RecordType
    old_plain: MeasuredLayout
    new_key: str
    after: RecordType
    new_plain: MeasuredLayout


def _in_both(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[_Pair]:
    """Each record of both sides that was measured under other options and whose
    parsed layout is the same, by its key there."""
    measured = [s.conditional_fields.keys() - {SCAN} for s in (old, new)]
    if not measured[0] and not measured[1]:
        return
    old_records = {
        r.qualified_name or r.name: (key, r) for key, r in layout_keys(old).items()
    }
    for new_key, after in layout_keys(new).items():
        found = old_records.get(after.qualified_name or after.name)
        if found is None:
            continue
        if found[0] not in measured[0] and new_key not in measured[1]:
            continue
        one, two = _parsed(found[1]), _parsed(after)
        if one is not None and two is not None and not layout_change(one, two):
            yield _Pair(*found, one, new_key, after, two)


def _finding(before: RecordType, after: RecordType, what: str, why: str) -> Change:
    return make_change(
        ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
        symbol=after.name,
        name=after.name,
        new=what,
        description=f"{after.name!r}: {what}. {why}" if why else None,
        qualified_name=after.qualified_name or after.name,
        entity_id=before.entity_id or after.entity_id,
    )


def guarded_layout_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Records whose layout changes only under other options than the parse had."""
    pairs = list(_in_both(old, new))
    if not pairs:
        return []
    assumed = _assumed(old) and _assumed(new)
    changes = []
    for pair in pairs:
        if what := _split_change(old, new, pair):
            changes.append(_finding(pair.before, pair.after, what, _UNKNOWN_SOURCES))
        if assumed:
            changes += [
                _finding(pair.before, pair.after, what, "")
                for what in _macro_changes(old, new, pair)
            ]
    return changes


def _macro_changes(old: AbiSnapshot, new: AbiSnapshot, pair: _Pair) -> Iterator[str]:
    one_side = measured_layouts(old, pair.old_key)
    before, after = pair.before, pair.after
    answers = plain_layout(old, pair.old_key), plain_layout(new, pair.new_key)
    old_plain = _with_sizes(pair.old_plain, before, after, answers[1])
    old_plain = _with_sizes(old_plain, before, before, answers[0])
    new_plain = _with_sizes(pair.new_plain, after, before, answers[0])
    new_plain = _with_sizes(new_plain, after, after, answers[1])
    for macro in sorted(one_side.keys() | measured_layouts(new, pair.new_key).keys()):
        one = _under(old, pair.old_key, macro, old_plain)
        two = _under(new, pair.new_key, macro, new_plain)
        defaults = {next(iter(known)) for known in (one, two) if known}
        for setting in sorted({**(one or {}), **(two or {})}):
            first = old_plain if one is None else one.get(setting)
            second = new_plain if two is None else two.get(setting)
            if first is None or second is None:
                continue  # Not known under this setting on both sides.
            if first is old_plain and second is new_plain:
                continue
            if what := layout_change(first, second):
                named = (
                    setting if setting in defaults else f"the other setting of {macro}"
                )
                yield (
                    f"with {named}, {', '.join(what)}, while the "
                    "layout under the parser's setting is unchanged"
                )


_UNKNOWN_SOURCES = (
    "The headers are read with one set of options, and the build data names sources "
    "with others. It does not say which of them belong to the library, so this is a "
    "risk and not a proven break."
)


def _split_change(old: AbiSnapshot, new: AbiSnapshot, pair: _Pair) -> str:
    """Whether the sources of the new library alone lay the record out differently,
    or its layout changed under the options of some sources."""
    one, two = unit_layouts(old, pair.old_key), unit_layouts(new, pair.new_key)
    if not two:
        return ""
    if not one and not sources_compared(old):
        return ""  # Nobody looked, so nothing says that its sources agreed.
    if not one:
        return f"its layout now depends on the source: {_by_options(two)}"
    return "; ".join(
        f"with {options}, {', '.join(change)}"
        for options in sorted(one.keys() & two.keys())
        if (change := layout_change(one[options], two[options]))
    )
