# SPDX-License-Identifier: Apache-2.0
"""Clang's SysV AMD64 lowering of direct 32- and 64-byte vectors."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.cc_attributes import header_default_callback_abi, is_cc_attribute
from ..model.change_catalog.kinds import ChangeKind
from ..model.fact import Fact

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot


def _register_bytes(snapshot: AbiSnapshot, fn: Function) -> int | None:
    elf = snapshot.elf
    if (
        not fn.is_extern_c
        or elf is None
        or elf.elf_class != 64
        or elf.machine != "EM_X86_64"
        or fn.mangled not in elf.symbol_map
        or header_default_callback_abi(snapshot) != "sysv_abi"
        or any(is_cc_attribute(attr) for attr in (fn.contract_attributes or ()))
    ):
        return None
    width = (snapshot.ast_toolchain or {}).get("clang_sysv_vector_register_bytes")
    return int(width) if width in {"16", "32", "64"} else None


def _vector_bytes(fact: Fact[AbiFundamental] | None) -> int | None:
    value = fact.value if fact is not None and fact.is_present else None
    if value is None or not value.lanes or value.indirection != Indirection.NONE:
        return None
    return value.size if value.size in {32, 64} else None


def _parameter_widths(fn: Function) -> tuple[int, ...] | None:
    """Vector-register requirements of fixed arithmetic and pointer slots."""
    if fn.is_variadic:
        return None
    widths = []
    for param in fn.params:
        fact = param.type_abi_fact
        abi = fact.value if fact is not None and fact.is_present else None
        if abi is None or abi.indirection is Indirection.REFERENCE:
            return None
        if abi.lanes and abi.size in {2, 4, 8, 16, 32, 64}:
            widths.append(abi.size)
        elif abi.encoding is FundamentalEncoding.FLOAT and abi.size in {2, 4, 8}:
            widths.append(abi.size)
        elif (
            abi.encoding
            in {
                FundamentalEncoding.SIGNED,
                FundamentalEncoding.UNSIGNED,
                FundamentalEncoding.BOOLEAN,
            }
            and not abi.lanes
            and abi.size <= 16
        ):
            widths.append(0)
        else:
            return None
    return tuple(widths)


def _vector_registers(widths: tuple[int, ...], limit: int) -> tuple[bool, ...]:
    placed = []
    used = 0
    for width in widths:
        in_register = 0 < width <= limit and used < 8
        placed.append(in_register)
        used += in_register
    return tuple(placed)


def vector_calling_convention_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    old_width, new_width = _register_bytes(old, before), _register_bytes(new, after)
    if old_width is None or new_width is None or old_width == new_width:
        return None
    ret = _vector_bytes(before.return_type_abi_fact)
    if ret is not None and ret == _vector_bytes(after.return_type_abi_fact):
        left, right = min(ret, old_width), min(ret, new_width)
        if left != right:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=before.name,
                old=f"{left * 8}-bit vector registers",
                new=f"{right * 8}-bit vector registers",
                description=f"Wide vector return changed from {left * 8}-bit to {right * 8}-bit registers",
            )
    widths = _parameter_widths(before)
    if widths is None or widths != _parameter_widths(after):
        return None
    left_args = _vector_registers(widths, old_width)
    right_args = _vector_registers(widths, new_width)
    for index, (width, left, right) in enumerate(
        zip(widths, left_args, right_args), start=1
    ):
        if width <= 16 or left == right:
            continue
        register = f"{width * 8}-bit vector register"
        old_arg = register if left else "stack"
        new_arg = register if right else "stack"
        return make_change(
            ChangeKind.CALLING_CONVENTION_CHANGED,
            symbol=symbol,
            name=before.name,
            old=old_arg,
            new=new_arg,
            description=f"Wide vector parameter {index} changed from {old_arg} to {new_arg}",
        )
    return None
