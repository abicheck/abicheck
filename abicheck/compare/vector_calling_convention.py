# SPDX-License-Identifier: Apache-2.0
"""SysV AMD64 transport for direct and aggregate wide vector values."""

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


def _register_profile(snapshot: AbiSnapshot, fn: Function) -> tuple[str, int] | None:
    elf = snapshot.elf
    if (
        not fn.is_extern_c
        or elf is None
        or elf.elf_class != 64
        or elf.machine != "EM_X86_64"
        or fn.mangled not in elf.symbol_map
        or any(is_cc_attribute(attr) for attr in (fn.contract_attributes or ()))
    ):
        return None
    metadata = snapshot.ast_toolchain or {}
    width = metadata.get(f"gcc_sysv_vector_register_bytes:{fn.mangled}")
    if metadata.get("producer") == "gcc-experimental" and width in {"16", "32", "64"}:
        return "gcc", int(width)
    if header_default_callback_abi(snapshot) != "sysv_abi":
        return None
    width = metadata.get("clang_sysv_vector_register_bytes")
    return ("clang", int(width)) if width in {"16", "32", "64"} else None


def _vector_bytes(fact: Fact[AbiFundamental] | None) -> int | None:
    value = fact.value if fact is not None and fact.is_present else None
    if value is None or not value.lanes or value.indirection != Indirection.NONE:
        return None
    return value.size if value.size in {32, 64} else None


def _aggregate_vector_bytes(snapshot: AbiSnapshot, spelling: str) -> int | None:
    """Recognize a C struct or union that adds no layout to its wide vector."""
    aliases = snapshot.declarations.typedefs
    visited: set[str] = set()
    name = spelling.strip()
    while name not in visited:
        visited.add(name)
        if name.startswith(("struct ", "union ")):
            name = name.split(None, 1)[1]
            break
        target = aliases.get(name)
        if not target:
            break
        name = target.strip()
    record = snapshot.type_by_name(name)
    if (
        record is None
        or record.kind not in {"struct", "union"}
        or len(record.fields) != 1
    ):
        return None
    (field,) = record.fields
    width = _vector_bytes(field.type_abi_fact)
    if (
        width is None
        or field.offset_bits != 0
        or field.is_bitfield
        or record.size_bits != 8 * width
        or record.alignment_bits != 8 * width
    ):
        return None
    return width


def _parameter_widths(snapshot: AbiSnapshot, fn: Function) -> tuple[int, ...] | None:
    """Vector-register requirements of named parameters within the model."""

    widths = []
    for param in fn.params:
        fact = param.type_abi_fact
        abi = fact.value if fact is not None and fact.is_present else None
        if abi is None:
            aggregate = (
                _aggregate_vector_bytes(snapshot, param.type)
                if not param.pointer_depth
                else None
            )
            if aggregate is None:
                return None
            widths.append(aggregate)
            continue
        if abi.indirection is Indirection.REFERENCE:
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


def _return_transport(size: int, register_width: int, compiler: str) -> str:
    if size > register_width and compiler == "gcc":
        return "hidden result pointer"
    return f"{min(size, register_width) * 8}-bit vector registers"


def vector_calling_convention_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    old_profile = _register_profile(old, before)
    new_profile = _register_profile(new, after)
    if old_profile is None or new_profile is None or old_profile == new_profile:
        return None
    old_compiler, old_width = old_profile
    new_compiler, new_width = new_profile
    ret = _vector_bytes(before.return_type_abi_fact)
    if ret is not None and ret == _vector_bytes(after.return_type_abi_fact):
        left = _return_transport(ret, old_width, old_compiler)
        right = _return_transport(ret, new_width, new_compiler)
        if left != right:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=before.name,
                old=left,
                new=right,
                description=f"Wide vector return changed from {left} to {right}",
            )
    if not (before.return_pointer_depth or after.return_pointer_depth):
        aggregate = _aggregate_vector_bytes(old, before.return_type)
        if aggregate is not None and aggregate == _aggregate_vector_bytes(
            new, after.return_type
        ):
            if (aggregate <= old_width) != (aggregate <= new_width):
                register = f"{aggregate * 8}-bit vector register"
                left = register if aggregate <= old_width else "hidden result pointer"
                right = register if aggregate <= new_width else "hidden result pointer"
                return make_change(
                    ChangeKind.CALLING_CONVENTION_CHANGED,
                    symbol=symbol,
                    name=before.name,
                    old=left,
                    new=right,
                    description=f"Wide vector aggregate return changed from {left} to {right}",
                )
    widths = _parameter_widths(old, before)
    if widths is None or widths != _parameter_widths(new, after):
        return None
    left_args = _vector_registers(widths, old_width)
    right_args = _vector_registers(widths, new_width)
    for index, (width, old_in_register, new_in_register) in enumerate(
        zip(widths, left_args, right_args), start=1
    ):
        if width <= 16 or old_in_register == new_in_register:
            continue
        register = f"{width * 8}-bit vector register"
        old_arg = register if old_in_register else "stack"
        new_arg = register if new_in_register else "stack"
        return make_change(
            ChangeKind.CALLING_CONVENTION_CHANGED,
            symbol=symbol,
            name=before.name,
            old=old_arg,
            new=new_arg,
            description=f"Wide vector parameter {index} changed from {old_arg} to {new_arg}",
        )
    return None
