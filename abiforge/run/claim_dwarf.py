# SPDX-License-Identifier: Apache-2.0
"""Record, enum and signature facts from GNU readelf's DWARF dump.

abicheck reads DWARF through pyelftools and headers through CastXML or Clang.
This reader shares neither: binutils decodes the sections and the text below
is all that is parsed. An entity this parser cannot name or place contributes
no fact and shows up in ``gaps``, so a miss cannot pass for an absence.
"""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from abiforge.model.claims import Evidence, Key, Profile, Side, Value
from abiforge.model.sysv_return import Kind, Scalar, returned_in

_DIE = re.compile(r"\s*<(\d+)><([0-9a-f]+)>: Abbrev Number: \d+ \((DW_TAG_\w+)\)")
_NULL = re.compile(r"\s*<([0-9a-f]+)><([0-9a-f]+)>: Abbrev Number: 0")
_ATTR = re.compile(r"\s*<[0-9a-f]+>\s+(DW_AT_\w+)\s*:\s?(.*)")
# binutils 2.42 prefixes the form (``(data1) 4``). Older releases do not.
_FORM = re.compile(
    r"^\((?:addrx?\d?|block\d?|data\d+|sdata|udata|implicit_const|string|strp"
    r"|strx?\d?|line_strp|ref\w+|sec_offset|exprloc|flag\w*|GNU_\w+)\)\s+"
)
_INDIRECT = re.compile(r"^\((?:indirect|indexed|alt|offset)[^)]*\):\s*")
_REF = re.compile(r"<0x([0-9a-f]+)>")
_SLOT = re.compile(r"DW_OP_constu: (\d+)|DW_OP_lit(\d+)")

_SCOPES = {
    "DW_TAG_namespace",
    "DW_TAG_structure_type",
    "DW_TAG_class_type",
    "DW_TAG_union_type",
}
_RECORDS = _SCOPES - {"DW_TAG_namespace"}
_WRAPPERS = {
    "DW_TAG_const_type",
    "DW_TAG_volatile_type",
    "DW_TAG_restrict_type",
    "DW_TAG_typedef",
}
_POINTERS = {
    "DW_TAG_pointer_type": "*",
    "DW_TAG_reference_type": "&",
    "DW_TAG_rvalue_reference_type": "&&",
}


@dataclass
class _Die:
    offset: int
    tag: str
    parent: _Die | None
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_Die] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.attrs.get("DW_AT_name", "")

    def number(self, attribute: str) -> int | None:
        text = self.attrs.get(attribute, "").split("\t")[0].strip()
        try:
            return int(text, 0)
        except ValueError:
            return None

    def ref(self, attribute: str) -> int | None:
        match = _REF.search(self.attrs.get(attribute, ""))
        return int(match[1], 16) if match else None


def _parse(text: str) -> dict[int, _Die]:
    dies: dict[int, _Die] = {}
    stack: list[_Die] = []
    current: _Die | None = None
    for line in text.splitlines():
        if match := _DIE.match(line):
            depth = int(match[1])
            del stack[depth:]
            current = _Die(int(match[2], 16), match[3], stack[-1] if stack else None)
            if current.parent:
                current.parent.children.append(current)
            stack.append(current)
            dies[current.offset] = current
        elif _NULL.match(line):
            current = None
        elif current is not None and (match := _ATTR.match(line)):
            current.attrs.setdefault(
                match[1], _INDIRECT.sub("", _FORM.sub("", match[2].strip())).strip()
            )
    return dies


class DwarfReader:
    """Facts of one artifact built with ``-g`` (DWARF 4 or 5, no split units)."""

    def __init__(self, text: str) -> None:
        self.dies = _parse(text)
        self.gaps: list[str] = []
        self.rows: dict[Key, Value] = {}
        self._disagree: set[str] = set()

    def _target(self, die: _Die, attribute: str = "DW_AT_type") -> _Die | None:
        ref = die.ref(attribute)
        return self.dies.get(ref) if ref is not None else None

    def _attr_die(self, die: _Die, attribute: str) -> _Die:
        """*die*, or the declaration or abstract origin that has *attribute*."""
        seen = set()
        while attribute not in die.attrs and die.offset not in seen:
            seen.add(die.offset)
            origin = self._target(die, "DW_AT_specification") or self._target(
                die, "DW_AT_abstract_origin"
            )
            if origin is None:
                break
            die = origin
        return die

    def qualified(self, die: _Die) -> str | None:
        """``ns::Outer::Leaf``. ``None`` when any enclosing scope is unnamed."""
        die = self._attr_die(die, "DW_AT_name")
        parts = [die.name]
        scope = die.parent
        while scope is not None:
            if scope.tag in _SCOPES:
                parts.append(scope.name)
            elif scope.tag in ("DW_TAG_subprogram", "DW_TAG_lexical_block"):
                return None
            scope = scope.parent
        return "::".join(reversed(parts)) if all(parts) else None

    def _peel(self, die: _Die | None) -> _Die | None:
        while die is not None and die.tag in _WRAPPERS:
            die = self._target(die)
        return die

    def spell(self, die: _Die | None, depth: int = 0, written: bool = False) -> str:
        """A canonical type: class and width for scalars, name for the rest.

        Typedefs and cv qualifiers vanish, so an equivalent respelling yields
        an equal fact. ``*`` prefixes read outside in. With *written* a typedef
        stays the name it is, which shows whether the declaration was edited.
        """
        while written and die is not None and die.tag in _WRAPPERS:
            if die.tag == "DW_TAG_typedef":
                return f"alias:{self.qualified(die)}"
            die = self._target(die)
        die = self._peel(die)
        if die is None:
            return "void"
        if depth > 16:
            return "deep"
        if die.tag in _POINTERS:
            return _POINTERS[die.tag] + self.spell(
                self._target(die), depth + 1, written
            )
        size = die.number("DW_AT_byte_size")
        if die.tag == "DW_TAG_base_type":
            encoding = re.search(r"\((.*)\)", die.attrs.get("DW_AT_encoding", ""))
            kind = {
                "signed": "signed",
                "signed char": "signed",
                "unsigned": "unsigned",
                "unsigned char": "unsigned",
                "boolean": "bool",
                "float": "float",
            }.get(encoding[1] if encoding else "", "scalar")
            return f"{kind}:{(size or 0) * 8}"
        if die.tag == "DW_TAG_array_type":
            bounds = []
            for child in die.children:
                if child.tag == "DW_TAG_subrange_type":
                    upper = child.number("DW_AT_upper_bound")
                    count = child.number("DW_AT_count")
                    bounds.append(
                        str(count if count is not None else upper + 1)
                        if count is not None or upper is not None
                        else "?"
                    )
            return "".join(f"[{b}]" for b in bounds) + self.spell(
                self._target(die), depth + 1, written
            )
        if die.tag == "DW_TAG_subroutine_type":
            args = ",".join(p for p, _ in self._params(die, depth + 1, written))
            return f"fn({args})->{self.spell(self._target(die), depth + 1, written)}"
        name = self.qualified(die)
        if name is None and die.tag in _RECORDS and not die.name:
            # An unnamed record is what it holds.
            members = ";".join(
                f"{child.name}:{self.spell(self._target(child), depth + 1, written)}"
                for child in die.children
                if child.tag == "DW_TAG_member"
            )
            name = f"{{{members}}}"
        name = name or "<unnamed>"
        if die.tag == "DW_TAG_enumeration_type":
            return f"enum:{name}"
        return f"{'union' if die.tag == 'DW_TAG_union_type' else 'record'}:{name}"

    def _param_types(self, die: _Die) -> Iterator[_Die]:
        for child in die.children:
            if child.tag == "DW_TAG_formal_parameter":
                if (
                    "DW_AT_artificial"
                    in self._attr_die(child, "DW_AT_artificial").attrs
                ):
                    continue
                yield self._attr_die(child, "DW_AT_type")

    def _params(
        self, die: _Die, depth: int = 0, written: bool = False
    ) -> Iterator[tuple[str, int]]:
        for typed in self._param_types(die):
            yield self._typed(typed, depth, written)

    def _typed(
        self, die: _Die, depth: int = 0, written: bool = False
    ) -> tuple[str, int]:
        spelled = self.spell(self._target(die), depth, written)
        return spelled, len(spelled) - len(spelled.lstrip("*"))

    def _aliases(self, die: _Die) -> tuple[Value, ...]:
        """How *die*'s type is written, then every typedef that goes into it."""
        found: dict[str, None] = {}
        todo, seen = [self._target(die)], set()
        through = {*_WRAPPERS, *_POINTERS, "DW_TAG_array_type"}
        while todo:
            target = todo.pop(0)
            if target is None or target.offset in seen:
                continue
            seen.add(target.offset)
            if target.tag == "DW_TAG_typedef" and (name := self.qualified(target)):
                found[name] = None
            if target.tag == "DW_TAG_subroutine_type":
                todo += [
                    self._target(c)
                    for c in target.children
                    if c.tag == "DW_TAG_formal_parameter"
                ]
            elif target.tag not in through:
                continue
            todo.append(self._target(target))
        if not found:
            return ()
        return self.spell(self._target(die), written=True), *found

    def _put(
        self, entity: str, rows: dict[Key, Value], whole: tuple[str, ...] = ()
    ) -> None:
        """Record one definition. A second one must agree, or the entity goes.

        *whole* names the aspect groups that *rows* lists in full, so a member
        only one of two definitions has is a disagreement in either order.
        Units may write one type with different typedefs. Only the spellings
        they share are kept.
        """
        written = {k: rows.pop(k) for k in [*rows] if k.aspect.endswith(".alias")}
        if entity in self._disagree:
            return
        known = {
            k: v
            for k, v in self.rows.items()
            if k in rows
            or (
                k.entity == entity
                and k.aspect.startswith(whole)
                and not k.aspect.endswith(".alias")
            )
        }
        if known and known != rows:
            self._disagree.add(entity)
            self.gaps.append(f"definitions disagree: {entity}")
            for key in [k for k in self.rows if k.entity == entity]:
                del self.rows[key]
            return
        if known:
            groups = {k.aspect.partition(".")[0] for k in rows}
            for key in [
                k
                for k in self.rows
                if k.entity == entity
                and k.aspect.endswith(".alias")
                and k.aspect.partition(".")[0] in groups
            ]:
                if self.rows[key] != written.get(key):
                    del self.rows[key]
            return
        self.rows.update(rows | written)

    def _record(self, die: _Die) -> None:
        name = self.qualified(die)
        size = die.number("DW_AT_byte_size")
        if "DW_AT_declaration" in die.attrs:
            return
        if name is None or size is None:
            self.gaps.append(f"unplaced record at 0x{die.offset:x}")
            return
        rows: dict[Key, Value] = {Key(name, "record.size"): size * 8}
        bases: list[Value] = []
        virtual: list[Value] = []
        for child in die.children:
            if child.tag == "DW_TAG_inheritance":
                target = self._peel(self._target(child))
                base = self.qualified(target) if target else None
                if base is None:
                    self.gaps.append(f"unnamed base of {name}")
                    return
                if "DW_AT_virtuality" in child.attrs:
                    virtual.append(base)
                    continue
                bases.append(base)
                if (at := child.number("DW_AT_data_member_location")) is not None:
                    rows[Key(name, "base.offset", base)] = at * 8
        if (gap := self._members(name, die, rows)) is not None:
            self.gaps.append(gap)
            return
        rows[Key(name, "record.bases")] = tuple(bases)
        rows[Key(name, "record.virtual_bases")] = tuple(virtual)
        self._put(name, rows, ("record.", "field.", "base."))

    def _members(
        self,
        name: str,
        die: _Die,
        rows: dict[Key, Value],
        prefix: str = "",
        base: int = 0,
    ) -> str | None:
        """Add *die*'s data members to *rows*, or say what could not be read.

        A record without a name is no entity. Its members belong to the named
        record around it: ``second.gap`` through a named member, and plain
        ``gap`` through an unnamed one, which is how a consumer writes them.
        """
        union = die.tag == "DW_TAG_union_type"
        for child in die.children:
            if (
                child.tag != "DW_TAG_member"
                or "DW_AT_external" in child.attrs
                or "DW_AT_artificial" in child.attrs
                or child.name.startswith("_vptr")
            ):
                continue
            slot = prefix + child.name
            bit = child.number("DW_AT_data_bit_offset")
            at = child.number("DW_AT_data_member_location")
            start = bit if bit is not None else None if at is None else at * 8
            if start is None and union:
                start = 0
            if start is None:
                return f"no offset for {name}::{slot}"
            start += base
            held = self._peel(self._target(child))
            nested = held is not None and held.tag in _RECORDS and not held.name
            if child.name:
                key = Key(name, "field.offset", slot)
                if key in rows:
                    return f"member stated twice: {name}::{slot}"
                rows[key] = start
                width = child.number("DW_AT_bit_size")
                if width is not None:
                    rows[Key(name, "field.width", slot)] = width
                rows[Key(name, "field.type", slot)] = self._typed(child)[0]
                if aliases := self._aliases(child):
                    rows[Key(name, "field.alias", slot)] = aliases
                if held and (bytes_ := held.number("DW_AT_byte_size")) is not None:
                    rows[Key(name, "field.size", slot)] = bytes_ * 8
            elif not nested:
                return f"unnamed member of {name}"
            if nested:
                assert held is not None
                inner = f"{slot}." if child.name else prefix
                gap = self._members(name, held, rows, inner, start)
                if gap is not None:
                    return gap
        return None

    def _enum(self, die: _Die) -> None:
        name = self.qualified(die)
        if "DW_AT_declaration" in die.attrs:
            return
        if name is None:
            self.gaps.append(f"unplaced enum at 0x{die.offset:x}")
            return
        rows: dict[Key, Value] = {}
        if (size := die.number("DW_AT_byte_size")) is not None:
            rows[Key(name, "enum.size")] = size * 8
        for child in die.children:
            value = child.number("DW_AT_const_value")
            if child.tag == "DW_TAG_enumerator" and value is not None:
                rows[Key(name, "enum.value", child.name)] = value
        self._put(name, rows, ("enum.",))

    def _function(self, die: _Die) -> None:
        if "DW_AT_external" not in self._attr_die(die, "DW_AT_external").attrs:
            return
        linked = self._attr_die(die, "DW_AT_linkage_name")
        name = self.qualified(die)
        symbol = linked.attrs.get("DW_AT_linkage_name", "") or name
        if not name or not symbol:
            return
        slot = _SLOT.search(
            self._attr_die(die, "DW_AT_vtable_elem_location").attrs.get(
                "DW_AT_vtable_elem_location", ""
            )
        )
        if slot:
            self._put(symbol, {Key(symbol, "method.slot"): int(slot[1] or slot[2])})
        # Constructors and destructors come as an abstract instance plus clones.
        if "DW_AT_low_pc" not in die.attrs and "DW_AT_ranges" not in die.attrs:
            return
        params = tuple(self._params(die))
        returned = self._attr_die(die, "DW_AT_type")
        spelled, depth = self._typed(returned)
        rows: dict[Key, Value] = {
            Key(symbol, "function.name"): name,
            Key(symbol, "function.params"): tuple(p for p, _ in params),
            Key(symbol, "function.return"): spelled,
            Key(symbol, "function.return_depth"): depth,
            Key(symbol, "function.inline"): self._is_inline(die),
            Key(symbol, "function.variadic"): any(
                c.tag == "DW_TAG_unspecified_parameters" for c in die.children
            ),
        }
        for i, (_, level) in enumerate(params):
            rows[Key(symbol, "function.param_depth", str(i))] = level
        typed_slots = {"return": returned}
        typed_slots |= {str(i): d for i, d in enumerate(self._param_types(die))}
        for place, typed in typed_slots.items():
            if aliases := self._aliases(typed):
                rows[Key(symbol, "function.alias", place)] = aliases
        target = self._peel(self._target(returned))
        if target is not None and target.tag in _RECORDS:
            if (way := self._returned_in(target)) is not None:
                rows[Key(symbol, "function.return_abi")] = way
        self._put(symbol, rows)

    def _returned_in(self, record: _Die) -> str | None:
        """How the record travels, or None when DWARF does not settle it."""
        size = record.number("DW_AT_byte_size")
        if size is None:
            return None
        if size > 16:
            return "memory"
        # Clang states whether a class is trivial for calls. GCC does not.
        stated = record.number("DW_AT_calling_convention")
        if stated == 4:
            return "memory"
        scalars: list[Scalar] = []
        if not self._flatten(record, 0, scalars, trivial=stated == 5):
            return None
        return returned_in(size * 8, scalars)

    def _flatten(
        self, die: _Die, at: int, out: list[Scalar], trivial: bool, depth: int = 0
    ) -> bool:
        """Add the scalars of *die* at bit *at*. False: something is not modelled."""
        size = (die.number("DW_AT_byte_size") or 0) * 8
        if depth > 8 or len(out) > 64:
            return False
        if die.tag in _POINTERS or die.tag == "DW_TAG_enumeration_type":
            out.append(Scalar(at, size or 64, size or 64, "INTEGER"))
            return True
        if die.tag == "DW_TAG_base_type":
            real = "(float)" in die.attrs.get("DW_AT_encoding", "")
            if size not in (8, 16, 32, 64) and not (real and size == 128):
                return False
            kind: Kind = "INTEGER" if not real else "SSE" if size <= 64 else "X87"
            if die.name in ("__float128", "_Float128"):
                return False
            out.append(Scalar(at, size, size, kind))
            return True
        if die.tag == "DW_TAG_array_type":
            element = self._peel(self._target(die))
            ranges = [c for c in die.children if c.tag == "DW_TAG_subrange_type"]
            if element is None or len(ranges) != 1:
                return False
            upper, count = (
                ranges[0].number(a) for a in ("DW_AT_upper_bound", "DW_AT_count")
            )
            count = count if count is not None else None if upper is None else upper + 1
            step = (element.number("DW_AT_byte_size") or 8) * 8
            return (
                count is not None
                and 0 < count <= 16
                and all(
                    self._flatten(element, at + i * step, out, trivial, depth + 1)
                    for i in range(count)
                )
            )
        if die.tag not in _RECORDS:
            return False
        for child in die.children:
            if child.tag in ("DW_TAG_subprogram", "DW_TAG_inheritance"):
                # A copy constructor, destructor or base may forbid registers.
                if not trivial or child.tag == "DW_TAG_inheritance":
                    return False
            if child.tag != "DW_TAG_member" or "DW_AT_external" in child.attrs:
                continue
            held = self._peel(self._target(child))
            bit = child.number("DW_AT_data_bit_offset")
            byte = child.number("DW_AT_data_member_location")
            start = bit if bit is not None else (byte or 0) * 8
            width = child.number("DW_AT_bit_size")
            if width is not None:
                out.append(Scalar(at + start, width, 0, "INTEGER"))
            elif held is None or not self._flatten(
                held, at + start, out, trivial, depth + 1
            ):
                return False
        return True

    def _is_inline(self, die: _Die) -> bool:
        """Declared inline or implicit, so each user emits its own copy."""
        holder = self._attr_die(die, "DW_AT_inline")
        implicit = self._attr_die(die, "DW_AT_artificial")
        # 2 and 3: declared inline, whether or not it was inlined.
        return holder.number("DW_AT_inline") in (2, 3) or (
            "DW_AT_artificial" in implicit.attrs
        )

    def _object(self, die: _Die) -> None:
        if "DW_AT_location" not in die.attrs:
            return
        name = self.qualified(die)
        linked = self._attr_die(die, "DW_AT_linkage_name").attrs.get(
            "DW_AT_linkage_name", ""
        )
        typed = self._attr_die(die, "DW_AT_type")
        if name:
            self._put(
                linked or name,
                {Key(linked or name, "object.type"): self._typed(typed)[0]},
            )

    def read(self) -> dict[Key, Value]:
        handlers = {
            **dict.fromkeys(_RECORDS, self._record),
            "DW_TAG_enumeration_type": self._enum,
            "DW_TAG_subprogram": self._function,
            "DW_TAG_variable": self._object,
        }
        for die in self.dies.values():
            if handler := handlers.get(die.tag):
                handler(die)
        return self.rows


def dwarf_evidence(
    library: Path, side: Side, profile: Profile
) -> tuple[Evidence, list[str]]:
    """Every fact readelf states about *library*, with what could not be placed."""
    text = subprocess.run(
        ["readelf", "-W", "--debug-dump=info", str(library)],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    ).stdout
    reader = DwarfReader(text)
    facts = reader.read()
    if "X86-64" not in profile.machine or profile.pointer_bits != 64:
        facts = {k: v for k, v in facts.items() if k.aspect != "function.return_abi"}
    if not facts:
        return Evidence(side, "dwarf", profile, {}), ["no debug information"]
    groups = defaultdict(set)
    for key in facts:
        groups[key.aspect].add(key.entity)
    closed = {
        "field.offset",
        "field.width",
        "field.type",
        "field.size",
        "base.offset",
        "enum.value",
        "function.param_depth",
    }
    # Whole-artifact closure needs a dump without unplaced entities.
    if not reader.gaps:
        closed |= {"*function.name", "*method.slot"}
    return Evidence(side, "dwarf", profile, facts, frozenset(closed)), reader.gaps
