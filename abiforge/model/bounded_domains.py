# SPDX-License-Identifier: Apache-2.0
"""Small ABI domains enumerated in full, with their exact sizes.

Each domain is complete up to the stated bound and nothing is claimed beyond
it. ``CARDINALITY`` pins the number of cases, so a domain that shrinks fails
instead of passing with less. ``run.bounded_domains`` holds these models to
compiled code and to the Lean export.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import product

from abiforge.model.call_plan import INTEGER, SSE, Word
from abiforge.model.claims import Key, Value

SCALARS = {"char": 1, "short": 2, "int": 4, "double": 8}
MAX_FIELDS = 3
#: Seven integers and nine vectors exhaust their registers. Nine arguments
#: reach the first stack word of either bank and three of the integer bank.
MAX_ARGUMENTS = 9

CARDINALITY = {
    "records": 168,  # (4 + 4^2 + 4^3) field lists, natural and packed
    "record_pairs": 28_224,  # every ordered pair of them, equal pairs included
    "calls": 1023,  # 2^0 + ... + 2^9 argument lists
    "call_pairs": 1_046_529,
    "compiled_pairs": 1600,  # ordered pairs of the 40 records with <= 2 fields
}


@dataclass(frozen=True)
class Record:
    fields: tuple[str, ...]
    packed: bool

    def layout(self) -> tuple[int, int, tuple[int, ...]]:
        """(size, alignment, offsets) in bytes."""
        end, widest, offsets = 0, 1, []
        for name in self.fields:
            size = SCALARS[name]
            align = 1 if self.packed else size
            end += -end % align
            offsets.append(end)
            end += size
            widest = max(widest, align)
        return end + -end % widest, widest, tuple(offsets)

    def declaration(self, name: str) -> str:
        body = " ".join(f"{t} m{i};" for i, t in enumerate(self.fields))
        attribute = "__attribute__((packed)) " if self.packed else ""
        return f"struct {attribute}{name} {{ {body} }};"

    def facts(self, name: str = "R") -> dict[Key, Value]:
        size, align, offsets = self.layout()
        out: dict[Key, Value] = {
            Key(name, "record.size"): size * 8,
            Key(name, "record.align"): align * 8,
        }
        for i, (kind, offset) in enumerate(zip(self.fields, offsets, strict=True)):
            out[Key(name, "field.offset", f"m{i}")] = offset * 8
            out[Key(name, "field.type", f"m{i}")] = kind
        return out


def records(limit: int = MAX_FIELDS) -> Iterator[Record]:
    for count in range(1, limit + 1):
        for fields in product(SCALARS, repeat=count):
            for packed in (False, True):
                yield Record(fields, packed)


def calls(limit: int = MAX_ARGUMENTS) -> Iterator[tuple[Word, ...]]:
    for count in range(limit + 1):
        yield from product((INTEGER, SSE), repeat=count)


def locations(arguments: tuple[Word, ...]) -> tuple[int, ...]:
    """Each argument's marker: 1-6 general, 11-18 vector, 21 onwards stack."""
    taken = {"INTEGER": 0, "SSE": 0}
    stack, out = 0, []
    for word in arguments:
        first, room = (1, 6) if word.bank == "INTEGER" else (11, 8)
        if taken[word.bank] < room:
            out.append(first + taken[word.bank])
            taken[word.bank] += 1
        else:
            out.append(21 + stack)
            stack += 1
    return tuple(out)


def spelled(arguments: tuple[Word, ...]) -> tuple[str, ...]:
    """The list as ``function.params`` states it."""
    return tuple("signed:64" if w.bank == "INTEGER" else "float:64" for w in arguments)
