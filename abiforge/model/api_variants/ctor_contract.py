# SPDX-License-Identifier: Apache-2.0
"""Change access or noexcept on a non-throwing, out-of-line constructor."""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.api_variants.callables import (
    CTOR,
    Fn,
    K,
    Param,
    object_type,
    pair as callable_pair,
    sent,
)
from abiforge.model.api_variants.core import Instance, Pair
from abiforge.model.api_variants.shapes import operand


def pair(inst: Instance) -> Pair:
    t = operand(inst.operand, inst.position, inst.spelling, inst.std, "VAlias")
    old = Fn((Param("a", t), Param("k", K)))
    made, args = sent(old.params)
    cls = object_type(inst)
    client = f"{made} {cls} o({args}); r += o.seed;"
    if inst.edit == "ctor_access_narrowed":
        new = replace(old, access="private")
    elif inst.edit == "ctor_noexcept_change":
        new = replace(old, quals="noexcept")
        # Bits 0 and 1 report both values received by the constructor.
        # Bit 2 observes the *whole* expression, including argument copies.
        client += f" r += 4 * noexcept({cls}({args}));"
    else:
        raise ValueError(inst.edit)
    return callable_pair(inst, CTOR, (old,), (new,), client)
