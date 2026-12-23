# SPDX-License-Identifier: Apache-2.0
"""Wide-vector call transport on native Linux AMD64."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.call_interface import CLANG_VECTOR_RETURN_WIDTH_PREFIX
from ..model.cc_attributes import header_default_callback_abi, is_cc_attribute
from ..model.change_catalog.kinds import ChangeKind
from ..model.fact import Fact
from ..model.sysv_aggregate import classify_record
from .record_return_convention import return_convention

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function, Param
    from ..model.entities import RecordType
    from ..model.snapshot import AbiSnapshot


@dataclass(frozen=True, slots=True)
class _RegisterProfile:
    convention: str
    compiler: str
    arguments: int
    result: int | None


def _register_profile(snapshot: AbiSnapshot, fn: Function) -> _RegisterProfile | None:
    elf = snapshot.elf
    conventions = {
        attr for attr in fn.contract_attributes or () if is_cc_attribute(attr)
    }
    if (
        not fn.is_extern_c
        or snapshot.language_profile != "c"
        or elf is None
        or elf.elf_class != 64
        or elf.machine != "EM_X86_64"
        or fn.mangled not in elf.symbol_aliases
        or len(conventions) > 1
        or conventions - {"sysv_abi", "ms_abi"}
    ):
        return None
    convention = next(iter(conventions), "sysv_abi")
    metadata = snapshot.ast_toolchain or {}
    width = metadata.get(f"gcc_sysv_vector_register_bytes:{fn.mangled}")
    if metadata.get("producer") == "gcc-experimental" and width in {"16", "32", "64"}:
        return (
            _RegisterProfile(convention, "gcc", int(width), int(width))
            if convention == "sysv_abi"
            else None
        )
    if header_default_callback_abi(snapshot) != "sysv_abi":
        return None
    width = metadata.get("clang_sysv_vector_register_bytes")
    if width not in {"16", "32", "64"}:
        return None
    result = metadata.get(CLANG_VECTOR_RETURN_WIDTH_PREFIX + fn.mangled, width)
    return _RegisterProfile(
        convention,
        "clang",
        int(width),
        int(result) if result in {"16", "32", "64"} else None,
    )


def _vector_bytes(fact: Fact[AbiFundamental] | None) -> int | None:
    value = fact.value if fact is not None and fact.is_present else None
    if value is None or not value.lanes or value.indirection != Indirection.NONE:
        return None
    return value.size if value.size in {32, 64} else None


def _aggregate_vector_bytes(
    snapshot: AbiSnapshot,
    spelling: str,
    memo: dict[int, int | None] | None = None,
) -> int | None:
    """Return the width of a zero-offset vector or identical vector overlays."""
    record = _record(snapshot, spelling)
    if (
        record is None
        or record.kind not in {"struct", "union"}
        or not record.fields
        or (record.kind == "struct" and len(record.fields) != 1)
    ):
        return None
    # A union can refer to the same nested union from several fields.
    # Share results within this snapshot walk, never across comparisons.
    if memo is None:
        memo = {}
    key = id(record)
    if key in memo:
        return memo[key]
    # Mark the record before descent so cycles also resolve to unknown.
    memo[key] = None
    alignment = record.alignment_bits
    widths = set()
    for field in record.fields:
        if field.offset_bits != 0 or field.is_bitfield:
            return None
        width = _vector_bytes(field.type_abi_fact)
        if width is None:
            element = field.type.strip()
            # Arrays of exactly one element preserve the element register
            # classes. A larger array has an additional eightbyte sequence.
            while element.endswith("[1]"):
                element = element[:-3].rstrip()
            if element != field.type.strip():
                width = _vector_bytes((snapshot.typedef_abi_facts or {}).get(element))
            if width is None:
                width = _aggregate_vector_bytes(snapshot, element, memo)
        if width is None or record.size_bits != 8 * width:
            return None
        # Clang keeps a zero-offset vector's register classes when packing
        # lowers only its wrapper's alignment. Unknown or padded layouts
        # and mixed overlays must not be inferred from size alone.
        if alignment != 8 * width and (
            snapshot.ast_producer not in {"clang", "castxml"}
            or alignment not in {8, 16, 32, 64, 128, 256}
            or alignment > 8 * width
        ):
            return None
        widths.add(width)
    memo[key] = next(iter(widths)) if len(widths) == 1 else None
    return memo[key]


@dataclass(frozen=True, slots=True)
class _RegisterUse:
    integer: int = 0
    sse: int = 0
    wide_bytes: int = 0


def _record(snapshot: AbiSnapshot, spelling: str) -> RecordType | None:
    seen: set[str] = set()
    name = spelling.strip()
    while name not in seen:
        if name.startswith(("struct ", "union ")):
            return snapshot.type_by_name(name.split(None, 1)[1])
        seen.add(name)
        underlying = snapshot.declarations.typedefs.get(name)
        if not underlying:
            return snapshot.type_by_name(name)
        name = underlying.strip()
    return None


def _record_register_use(snapshot: AbiSnapshot, spelling: str) -> _RegisterUse | None:
    width = _aggregate_vector_bytes(snapshot, spelling)
    if width is not None:
        return _RegisterUse(sse=1, wide_bytes=width)
    record = _record(snapshot, spelling)
    if (
        record is None
        or record.kind != "struct"
        or record.size_bits is None
        or record.size_bits > 128
    ):
        return None
    shape = return_convention(record.size_bits, record.fields)
    if shape is None:
        return None
    return _RegisterUse(integer=shape.count("INTEGER"), sse=shape.count("SSE"))


def _parameter_register_use(snapshot: AbiSnapshot, param: Param) -> _RegisterUse | None:
    if param.pointer_depth:
        return _RegisterUse(integer=1)
    fact = param.type_abi_fact
    abi = fact.value if fact is not None and fact.is_present else None
    if abi is None:
        return _record_register_use(snapshot, param.type)
    if abi.indirection is not Indirection.NONE:
        return (
            _RegisterUse(integer=1) if abi.indirection is Indirection.POINTER else None
        )
    if not abi.lanes:
        shape = (abi.encoding, abi.size)
        if shape in {
            (FundamentalEncoding.X87_EXTENDED, 16),
            (FundamentalEncoding.COMPLEX_X87, 32),
            (FundamentalEncoding.COMPLEX_BINARY128, 32),
        }:
            # X87 and the two binary128 components pass in memory.
            return _RegisterUse()
        if shape in {
            (FundamentalEncoding.COMPLEX_BINARY32, 8),
            (FundamentalEncoding.IEEE_BINARY128, 16),
        }:
            return _RegisterUse(sse=1)
        if shape == (FundamentalEncoding.COMPLEX_BINARY64, 16):
            return _RegisterUse(sse=2)
    if abi.lanes and abi.size in {2, 4, 8, 16, 32, 64}:
        return _RegisterUse(sse=1, wide_bytes=abi.size if abi.size > 16 else 0)
    if (
        not abi.lanes
        and abi.encoding is FundamentalEncoding.FLOAT
        and abi.size in {2, 4, 8}
    ):
        return _RegisterUse(sse=1)
    if (
        not abi.lanes
        and abi.encoding
        in {
            FundamentalEncoding.SIGNED,
            FundamentalEncoding.UNSIGNED,
            FundamentalEncoding.BOOLEAN,
        }
        and abi.size <= 16
    ):
        return _RegisterUse(integer=(abi.size + 7) // 8)
    return None


def _integer_bank_size(
    snapshot: AbiSnapshot, fn: Function, width: int, compiler: str
) -> int | None:
    if fn.return_pointer_depth or fn.return_type == "void":
        return 6
    vector = _aggregate_vector_bytes(snapshot, fn.return_type)
    if vector is not None:
        return 6 if vector <= width else 5
    fact = fn.return_type_abi_fact
    if (vector := _vector_bytes(fact)) is not None:
        return 5 if vector > width and compiler == "gcc" else 6
    if fact is not None and fact.is_present and fact.value is not None:
        if (
            fact.value.size <= 16
            or fact.value.encoding is FundamentalEncoding.COMPLEX_X87
        ):
            return 6
        if fact.value.encoding is FundamentalEncoding.COMPLEX_BINARY128:
            return 5
        return None
    record = _record(snapshot, fn.return_type)
    if record is None:
        return None
    shape = classify_record(
        record, lambda spelling: _record(snapshot, spelling), c_language=True
    )
    if shape is not None:
        return 5 if shape.shape.is_sret else 6
    if (
        record.kind == "struct"
        and record.size_bits is not None
        and record.size_bits <= 128
    ):
        layout = return_convention(record.size_bits, record.fields)
        if layout is not None:
            return 5 if layout == ("memory",) else 6
    return None


def _vector_registers(
    snapshot: AbiSnapshot, fn: Function, width: int, compiler: str
) -> tuple[tuple[_RegisterUse, bool], ...]:
    integer = _integer_bank_size(snapshot, fn, width, compiler)
    sse = 8
    result = []
    for param in fn.params:
        use = _parameter_register_use(snapshot, param)
        if use is None or (integer is None and use.integer and use.sse):
            break
        placed = (
            use.wide_bytes <= width
            and use.sse <= sse
            and (integer is None or use.integer <= integer)
        )
        if placed:
            sse -= use.sse
            if integer is not None:
                integer -= use.integer
        result.append((use, placed))
    return tuple(result)


def _return_transport(size: int, register_width: int, compiler: str) -> str:
    if size > register_width and compiler == "gcc":
        return "hidden result pointer"
    return f"{min(size, register_width) * 8}-bit vector registers"


def _aggregate_return_transport(size: int, profile: _RegisterProfile) -> str | None:
    # Clang first chooses the IR result shape using translation-unit features.
    # A function target applies later to register legalization of a direct result.
    if size > profile.arguments:
        return "hidden result pointer"
    if profile.result is None:
        return None
    return _return_transport(size, profile.result, profile.compiler)


def _ms_wide_parameter_change(
    symbol: str, before: Function, after: Function, old_width: int, new_width: int
) -> Change | None:
    # Clang legalizes the raw vector into register-sized parts and
    # passes each part by reference. A record wrapping the same vector
    # uses one pointer even when the register width changes.
    if old_width == new_width or before.is_variadic or after.is_variadic:
        return None
    for index, (old, new) in enumerate(zip(before.params, after.params), start=1):
        size = _vector_bytes(old.type_abi_fact)
        if size is None or size != _vector_bytes(new.type_abi_fact):
            continue
        old_parts = max(1, size // old_width)
        new_parts = max(1, size // new_width)
        if old_parts != new_parts:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=before.name,
                old=str(old_parts),
                new=str(new_parts),
                description=(
                    f"Microsoft ABI wide-vector parameter {index} changed from "
                    f"{old_parts} indirect part(s) to {new_parts}"
                ),
            )
    return None


def vector_calling_convention_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    old_profile = _register_profile(old, before)
    new_profile = _register_profile(new, after)
    if old_profile is None or new_profile is None:
        return None
    old_abi, new_abi = old_profile.convention, new_profile.convention
    old_width, new_width = old_profile.arguments, new_profile.arguments
    old_result, new_result = old_profile.result, new_profile.result
    old_compiler, new_compiler = old_profile.compiler, new_profile.compiler
    if old_abi != new_abi:
        return None
    if old_profile == new_profile and (
        old_abi != "sysv_abi"
        or old_width == 16
        or len(before.params) < 2
        or len(before.params) != len(after.params)
        or any(a.type != b.type for a, b in zip(before.params, after.params))
        or not any(
            _vector_bytes(p.type_abi_fact)
            or (not p.pointer_depth and _aggregate_vector_bytes(old, p.type))
            for p in before.params[1:]
        )
    ):
        return None
    ret = _vector_bytes(before.return_type_abi_fact)
    if (
        ret is not None
        and ret == _vector_bytes(after.return_type_abi_fact)
        and old_result is not None
        and new_result is not None
    ):
        left = _return_transport(ret, old_result, old_compiler)
        right = _return_transport(ret, new_result, new_compiler)
        if left != right:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=before.name,
                old=left,
                new=right,
                description=f"Wide vector return changed from {left} to {right}",
            )
    if old_abi == "ms_abi":
        # Unlike a SysV byval parameter, the number of indirect parts is
        # decided during target-specific legalization, like a direct return.
        if old_result is None or new_result is None:
            return None
        return _ms_wide_parameter_change(symbol, before, after, old_result, new_result)
    if not (before.return_pointer_depth or after.return_pointer_depth):
        aggregate = _aggregate_vector_bytes(old, before.return_type)
        if aggregate is not None and aggregate == _aggregate_vector_bytes(
            new, after.return_type
        ):
            old_transport = _aggregate_return_transport(aggregate, old_profile)
            new_transport = _aggregate_return_transport(aggregate, new_profile)
            if old_transport and new_transport and old_transport != new_transport:
                return make_change(
                    ChangeKind.CALLING_CONVENTION_CHANGED,
                    symbol=symbol,
                    name=before.name,
                    old=old_transport,
                    new=new_transport,
                    description=f"Wide vector aggregate return changed from {old_transport} to {new_transport}",
                )
    left_args = _vector_registers(old, before, old_width, old_compiler)
    right_args = _vector_registers(new, after, new_width, new_compiler)
    for index, ((old_use, old_in_register), (new_use, new_in_register)) in enumerate(
        zip(left_args, right_args), start=1
    ):
        if old_use != new_use:
            # A packed, misaligned field can move an unchanged record
            # parameter to memory and free a register for the next vector.
            prefix = before.params[index - 1]
            if (
                prefix.type != after.params[index - 1].type
                or _record(old, prefix.type) is None
                or _record(new, prefix.type) is None
            ):
                break
            continue
        if not old_use.wide_bytes or old_in_register == new_in_register:
            continue
        register = f"{old_use.wide_bytes * 8}-bit vector register"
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
