# SPDX-License-Identifier: Apache-2.0
"""SysV AMD64 INTEGER/SSE lanes for naturally aligned argument eightbytes.

Inputs are already classified. No vectors, x87, packed records or stack
alignments over eight. Stack offsets start at the first caller argument.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from abiforge.model.aggregate_boundary import Boundary

GP = ("rdi", "rsi", "rdx", "rcx", "r8", "r9")
FP = tuple(f"xmm{i}" for i in range(8))


@dataclass(frozen=True)
class Word:
    bank: Literal["INTEGER", "SSE"]
    width: int = 8

    def __post_init__(self) -> None:
        if (
            self.bank not in ("INTEGER", "SSE")
            or type(self.width) is not int
            or self.width not in (1, 2, 4, 8)
        ):
            raise ValueError("unsupported eightbyte")


@dataclass(frozen=True)
class Slot:
    argument: str
    offset: int
    width: int
    location: str

    def marker(self) -> int:
        if self.location in GP:
            return GP.index(self.location) + 1
        if self.location in FP:
            return FP.index(self.location) + 11
        if self.location.startswith("stack+"):
            return 21 + int(self.location[6:]) // 8
        raise ValueError("not a probe location")


@dataclass(frozen=True)
class Plan:
    inputs: tuple[Slot, ...]
    outputs: tuple[Slot, ...]
    variadic_sse_count: int | None


INTEGER = Word("INTEGER")
SSE = Word("SSE")


def plan(
    arguments: tuple[tuple[Word, ...], ...],
    result: tuple[Word, ...] = (),
    *,
    method: bool = False,
    variadic: bool = False,
) -> Plan:
    banks = {"INTEGER": list(GP), "SSE": list(FP)}
    inputs = []
    outputs = []
    if len(result) > 2:
        inputs.append(Slot("sret", 0, 8, banks["INTEGER"].pop(0)))
        outputs.append(Slot("sret", 0, 8, "rax"))
        outputs.extend(
            Slot("result", 8 * j, w.width, f"memory+{8 * j}")
            for j, w in enumerate(result)
        )
    else:
        returns = {"INTEGER": ["rax", "rdx"], "SSE": ["xmm0", "xmm1"]}
        outputs.extend(
            Slot("result", 8 * j, w.width, returns[w.bank].pop(0))
            for j, w in enumerate(result)
        )
    if method:
        inputs.append(Slot("this", 0, 8, banks["INTEGER"].pop(0)))
    stack = 0
    for index, arg in enumerate(arguments):
        if not arg:
            raise ValueError("empty argument")
        # Reserve both banks before committing either bank to an aggregate.
        fits = len(arg) <= 2 and all(
            sum(w.bank == kind for w in arg) <= len(regs)
            for kind, regs in banks.items()
        )
        for j, w in enumerate(arg):
            if fits:
                location = banks[w.bank].pop(0)
            else:
                location = f"stack+{stack}"
                stack += 8
            inputs.append(Slot(str(index), 8 * j, w.width, location))
    return Plan(
        tuple(inputs), tuple(outputs), 8 - len(banks["SSE"]) if variadic else None
    )


def boundary(case: Boundary, grouped: bool, observed: tuple[int, ...]) -> Plan:
    prefix = ((INTEGER,),) * case.prefix + ((SSE,),) * (case.doubles or 0)
    first = INTEGER if case.doubles is None else SSE
    payload = ((first, INTEGER),) if grouped else ((first,), (INTEGER,))
    layout = plan(
        prefix + payload + ((INTEGER,),),
        (INTEGER, INTEGER, INTEGER) if case.sret else (Word("INTEGER", 4),),
    )
    for word, marker in zip(layout.inputs[-3:], observed, strict=True):
        if word.marker() != marker:
            raise ValueError(
                f"argument {word.argument} byte {word.offset} expected {word.location}, measured marker {marker}"
            )
    return layout
