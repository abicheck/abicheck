# SPDX-License-Identifier: Apache-2.0
"""Wide-vector call transport on native Linux AMD64."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.availability import FactStatus
from ..model.change_catalog.kinds import ChangeKind
from ..model.fact import Fact
from ..model.sysv_aggregate import classify_record
from .record_return_convention import return_convention
from .vector_registers import (
    _aggregate_return_transport,
    _place_registers,
    _register_profile,
    _RegisterProfile,
    _RegisterUse,
    _return_transport,
)

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function, Param
    from ..model.entities import RecordType
    from ..model.snapshot import AbiSnapshot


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
    return _place_registers(
        (_parameter_register_use(snapshot, param) for param in fn.params),
        width,
        _integer_bank_size(snapshot, fn, width, compiler),
    )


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


def _cpp_wide_float_record(record: RecordType | None, width: int = 32) -> bool:
    """Recognize a fully aligned wrapper around one wide float vector."""
    if (
        record is None
        or record.kind != "struct"
        or any(
            fact is None or fact.status is not FactStatus.PRESENT or fact.value != []
            for fact in (record.bases_fact, record.virtual_bases_fact)
        )
        or record.size_bits != width * 8
        or record.alignment_bits != width * 8
        or len(record.fields) != 1
    ):
        return False
    field = record.fields[0]
    fact = field.type_abi_fact
    value = (
        fact.value if fact is not None and fact.status is FactStatus.PRESENT else None
    )
    return (
        field.offset_bits == 0
        and not field.is_bitfield
        and value is not None
        and value.indirection == Indirection.NONE
        and value.encoding == FundamentalEncoding.FLOAT
        and value.size == width
        and value.lanes == width // 4
    )


def _cpp_trivial_argument(param: Param) -> bool:
    trait = param.trivial_for_calls_fact
    return (
        param.kind == "value"
        and not param.pointer_depth
        and trait is not None
        and trait.status is FactStatus.PRESENT
        and trait.value is True
    )


def _cpp_prefix_register_use(
    snapshot: AbiSnapshot, param: Param
) -> _RegisterUse | None:
    if param.kind != "value" or param.pointer_depth:
        return None
    if param.type in {"double", "unsigned long"}:
        fact = param.type_abi_fact
        if fact is not None and fact.status is FactStatus.PRESENT:
            return _parameter_register_use(snapshot, param)
        return None
    trait = param.trivial_for_calls_fact
    if trait is None or trait.status is not FactStatus.PRESENT or trait.value is None:
        return None
    record = _record(snapshot, param.type)
    if (
        record is None
        or record.kind != "struct"
        or record.size_bits != 128
        or record.alignment_bits not in {64, 128}
        or any(
            fact is None or fact.status is not FactStatus.PRESENT or fact.value != []
            for fact in (record.bases_fact, record.virtual_bases_fact)
        )
        or any(
            field.is_bitfield
            or field.type_abi_fact is None
            or field.type_abi_fact.status is not FactStatus.PRESENT
            for field in record.fields
        )
    ):
        return None
    if len(record.fields) == 1 and record.alignment_bits == 128:
        field = record.fields[0]
        value = field.type_abi_fact.value if field.type_abi_fact is not None else None
        if (
            field.offset_bits == 0
            and field.type == "double"
            and value is not None
            and value.encoding == FundamentalEncoding.FLOAT
            and value.size == 8
            and not value.lanes
            and value.indirection == Indirection.NONE
        ):
            # The aligned tail is padding (NO_CLASS), not a second SSE slot.
            # A non-trivial by-value record first becomes an invisible
            # reference. It consumes an INTEGER slot if one is available.
            return _RegisterUse(sse=1) if trait.value else _RegisterUse(integer=1)
    if (
        not trait.value
        or [field.offset_bits for field in record.fields] != [0, 64]
        or {field.type for field in record.fields} != {"unsigned long", "double"}
    ):
        return None
    use = _record_register_use(snapshot, param.type)
    return use if use == _RegisterUse(integer=1, sse=1) else None


def _cpp_argument_integer_slots(snapshot: AbiSnapshot, fn: Function) -> int | None:
    if fn.return_type == "int":
        return 6
    by_value = fn.return_by_value_fact
    if (
        fn.return_pointer_depth
        or by_value is None
        or by_value.status is not FactStatus.PRESENT
        or by_value.value is not True
    ):
        return None
    record = _record(snapshot, fn.return_type)
    if (
        record is None
        or record.kind != "struct"
        or record.trivial_for_calls is None
        or record.size_bits != 64
        or record.alignment_bits != 64
        or len(record.fields) != 1
        or any(
            fact is None or fact.status is not FactStatus.PRESENT or fact.value != []
            for fact in (record.bases_fact, record.virtual_bases_fact)
        )
    ):
        return None
    field = record.fields[0]
    fact = field.type_abi_fact
    value = (
        fact.value if fact is not None and fact.status is FactStatus.PRESENT else None
    )
    if (
        field.offset_bits != 0
        or field.is_bitfield
        or value is None
        or value.size != 8
        or value.encoding != FundamentalEncoding.UNSIGNED
        or value.indirection != Indirection.NONE
        or value.lanes
    ):
        return None
    # The trivial aggregate returns in RAX. Its non-trivial counterpart
    # receives a destination address in RDI before any explicit argument.
    return 6 if record.trivial_for_calls else 5


def _cpp_wide_float_argument(
    snapshot: AbiSnapshot,
    fn: Function,
    width: int,
    *,
    vector_widths: tuple[int, ...] = (32,),
) -> tuple[tuple[_RegisterUse, bool], ...] | None:
    """Place the trailing vector after supported scalars and trivial mixed records."""
    integer_slots = _cpp_argument_integer_slots(snapshot, fn)
    vector_count = len(vector_widths)
    if integer_slots is None or len(fn.params) < vector_count:
        return None
    prefix, vectors = fn.params[:-vector_count], fn.params[-vector_count:]
    if any(
        not _cpp_trivial_argument(p)
        or not _cpp_wide_float_record(_record(snapshot, p.type), vector_bytes)
        for p, vector_bytes in zip(vectors, vector_widths, strict=True)
    ):
        return None
    uses = [_cpp_prefix_register_use(snapshot, p) for p in prefix]
    uses.extend(_RegisterUse(sse=1, wide_bytes=size) for size in vector_widths)
    placed = _place_registers(uses, width, integer_slots)
    return placed if len(placed) == len(uses) else None


def _cpp_prefix_transport(use: _RegisterUse, registers: bool) -> str:
    if not registers:
        return "stack"
    return "INTEGER/SSE registers" if use.integer else "SSE register"


def _cpp_prefix_change(
    symbol: str,
    before: Function,
    after: Function,
    old_arguments: tuple[tuple[_RegisterUse, bool], ...],
    new_arguments: tuple[tuple[_RegisterUse, bool], ...],
) -> Change | None:
    for index, ((old_use, old_reg), (new_use, new_reg)) in enumerate(
        zip(old_arguments[:-1], new_arguments[:-1]), start=1
    ):
        old_param, new_param = before.params[index - 1], after.params[index - 1]
        if (
            old_param.type != new_param.type
            or not _cpp_trivial_argument(old_param)
            or not _cpp_trivial_argument(new_param)
        ):
            # Call-triviality changes have their own value-ABI finding.
            continue
        old_transport = _cpp_prefix_transport(old_use, old_reg)
        new_transport = _cpp_prefix_transport(new_use, new_reg)
        if old_transport != new_transport:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=before.name,
                old=old_transport,
                new=new_transport,
                description=f"C++ aggregate parameter {index} changed from {old_transport} to {new_transport}",
            )
    return None


def _cpp_wide_float_result_width(snapshot: AbiSnapshot, fn: Function) -> int | None:
    value = fn.return_by_value_fact
    if (
        fn.params
        or fn.return_pointer_depth
        or value is None
        or value.status is not FactStatus.PRESENT
        or value.value is not True
    ):
        return None
    record = _record(snapshot, fn.return_type)
    if record is None or record.trivial_for_calls is not True:
        return None
    width = record.size_bits
    if width in {256, 512} and _cpp_wide_float_record(record, width // 8):
        return width // 8
    return None


def _wide_argument_change(
    symbol: str,
    name: str,
    index: int,
    width: int,
    old_in_register: bool,
    new_in_register: bool,
) -> Change:
    register = f"{width * 8}-bit vector register"
    old_arg = register if old_in_register else "stack"
    new_arg = register if new_in_register else "stack"
    return _wide_argument_transport_change(symbol, name, index, old_arg, new_arg)


def _wide_argument_transport_change(
    symbol: str, name: str, index: int, old_arg: str, new_arg: str
) -> Change:
    return make_change(
        ChangeKind.CALLING_CONVENTION_CHANGED,
        symbol=symbol,
        name=name,
        old=old_arg,
        new=new_arg,
        description=f"Wide vector parameter {index} changed from {old_arg} to {new_arg}",
    )


def _cpp_local_vector_arguments(
    snapshot: AbiSnapshot, fn: Function, profile: _RegisterProfile
) -> tuple[str, ...] | None:
    # Clang classifies the wrapper with the translation unit's features,
    # then legalizes the direct vector using the function's own features.
    if fn.return_pointer_depth or profile.result is None:
        return None
    widths = []
    for param in reversed(fn.params[-2:]):
        record = _record(snapshot, param.type)
        if _cpp_wide_float_record(record, 64):
            widths.append(64)
        elif _cpp_wide_float_record(record):
            widths.append(32)
        else:
            break
    if not widths:
        return None
    vector_widths = tuple(reversed(widths))
    vector_count = len(vector_widths)
    vector_bytes = max(vector_widths)
    prefix = fn.params[:-vector_count]
    count = len(prefix)
    if vector_bytes == 64 and vector_count == 2:
        supported = {0, 4, 6, 7, 8} if vector_widths == (64, 64) else {0, 6, 7, 8}
        if count not in supported:
            return None
    hidden_result = fn.return_type != "int"
    mixed_counts = {13, 14}
    if hidden_result:
        # The first GPR is the result pointer. Four explicit INTEGER
        # arguments leave one slot for the mixed record; five exhaust it.
        mixed_counts = {12, 13} if vector_bytes == 64 else {13}
        if (
            vector_count != 1
            or count not in mixed_counts
            or _cpp_argument_integer_slots(snapshot, fn) != 5
        ):
            return None
    integers, doubles = 0, count
    if count in mixed_counts:
        # The integer scalars are followed by seven doubles and a mixed record.
        if vector_count != 1 or _cpp_prefix_register_use(
            snapshot, prefix[-1]
        ) != _RegisterUse(integer=1, sse=1):
            return None
        integers, doubles = count - 8, 7
        prefix = prefix[:-1]
    elif count not in (range(9) if vector_bytes == 64 else (0, 6, 7, 8)):
        return None
    scalars = [("unsigned long", _RegisterUse(integer=1))] * integers + [
        ("double", _RegisterUse(sse=1))
    ] * doubles
    if any(
        param.type != spelling or _cpp_prefix_register_use(snapshot, param) != use
        for param, (spelling, use) in zip(prefix, scalars, strict=True)
    ):
        return None
    placed = _cpp_wide_float_argument(
        snapshot,
        fn,
        profile.arguments,
        vector_widths=vector_widths,
    )
    if placed is None:
        return None
    used_sse = sum(
        use.sse for use, in_registers in placed[:-vector_count] if in_registers
    )
    # A direct IR vector can occupy multiple machine registers.
    # A byval argument never consumes a machine vector register.
    transports = []
    for vector_bytes, (_, direct) in zip(
        vector_widths, placed[-vector_count:], strict=True
    ):
        if not direct:
            transports.append("stack")
        elif used_sse == 8:
            transports.append("stack in split vector slots")
        elif vector_bytes == 64:
            pieces = 64 // profile.result
            registers = min(pieces, 8 - used_sse)
            if registers == pieces:
                transport = {
                    16: "four 128-bit vector registers",
                    32: "pair of 256-bit vector registers",
                    64: "512-bit vector register",
                }[profile.result]
            elif profile.result == 32:
                transport = "256-bit vector register and stack"
            else:
                transport = {
                    1: "128-bit vector register and stack",
                    2: "two 128-bit vector registers and stack",
                    3: "three 128-bit vector registers and stack",
                }[registers]
            transports.append(transport)
            used_sse += registers
        elif profile.result >= 32:
            transports.append("256-bit vector register")
            used_sse += 1
        elif used_sse == 7:
            transports.append("128-bit vector register and stack")
            used_sse += 1
        else:
            transports.append("pair of 128-bit vector registers")
            used_sse += 2
    return tuple(transports)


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
    if "cpp" in (old.language_profile, new.language_profile):
        if (
            old.language_profile != "cpp"
            or new.language_profile != "cpp"
            or old.ast_producer != "clang"
            or new.ast_producer != "clang"
            or before.is_variadic
            or after.is_variadic
            or old_abi != "sysv_abi"
            or old_compiler != "clang"
            or new_compiler != "clang"
            or old_result is None
            or new_result is None
        ):
            return None
        local_target = old_profile.local_target or new_profile.local_target
        wide_tu_transition = (
            old_width != new_width
            and any(
                _cpp_wide_float_record(_record(old, p.type), 64)
                for p in before.params[-2:]
            )
            and any(
                _cpp_wide_float_record(_record(new, p.type), 64)
                for p in after.params[-2:]
            )
        )
        if (local_target or wide_tu_transition) and len(before.params) == len(
            after.params
        ):
            old_local_args = _cpp_local_vector_arguments(old, before, old_profile)
            new_local_args = _cpp_local_vector_arguments(new, after, new_profile)
            if (
                old_local_args is not None
                and new_local_args is not None
                and len(old_local_args) == len(new_local_args)
            ):
                for index, (a, b) in enumerate(
                    zip(old_local_args, new_local_args, strict=True),
                    len(before.params) - len(old_local_args) + 1,
                ):
                    if a != b:
                        return _wide_argument_transport_change(
                            symbol, before.name, index, a, b
                        )
        old_arguments = (
            None
            if old_profile.local_target
            else _cpp_wide_float_argument(old, before, old_width)
        )
        new_arguments = (
            None
            if new_profile.local_target
            else _cpp_wide_float_argument(new, after, new_width)
        )
        if (
            old_arguments is not None
            and new_arguments is not None
            and len(old_arguments) == len(new_arguments)
        ):
            left_register = old_arguments[-1][1]
            right_register = new_arguments[-1][1]
            if left_register != right_register:
                return _wide_argument_change(
                    symbol,
                    before.name,
                    len(old_arguments),
                    32,
                    left_register,
                    right_register,
                )
            return _cpp_prefix_change(
                symbol, before, after, old_arguments, new_arguments
            )
        result_width = _cpp_wide_float_result_width(old, before)
        if result_width is not None and result_width == _cpp_wide_float_result_width(
            new, after
        ):
            left = _aggregate_return_transport(result_width, old_profile)
            right = _aggregate_return_transport(result_width, new_profile)
            if left is not None and right is not None and left != right:
                return make_change(
                    ChangeKind.CALLING_CONVENTION_CHANGED,
                    symbol=symbol,
                    name=before.name,
                    old=left,
                    new=right,
                    description=f"Wide vector aggregate return changed from {left} to {right}",
                )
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
        return _wide_argument_change(
            symbol,
            before.name,
            index,
            old_use.wide_bytes,
            old_in_register,
            new_in_register,
        )
    return None
