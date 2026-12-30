# SPDX-License-Identifier: Apache-2.0
"""Target register profiles and vector placement for AMD64 call comparisons."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model.call_interface import (
    CLANG_VECTOR_RETURN_WIDTH_PREFIX,
    CLANG_VECTOR_TARGET_FLAGS,
)
from ..model.cc_attributes import header_default_callback_abi, is_cc_attribute

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot


@dataclass(frozen=True, slots=True)
class _RegisterProfile:
    convention: str
    compiler: str
    arguments: int
    result: int | None
    local_target: bool = False


def _register_profile(snapshot: AbiSnapshot, fn: Function) -> _RegisterProfile | None:
    elf = snapshot.elf
    conventions = {
        attr for attr in fn.contract_attributes or () if is_cc_attribute(attr)
    }
    if (
        not fn.is_extern_c
        or snapshot.language_profile not in {"c", "cpp"}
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
    local_target = CLANG_VECTOR_RETURN_WIDTH_PREFIX + fn.mangled
    result = metadata.get(local_target, width)
    return _RegisterProfile(
        convention,
        "clang",
        int(width),
        int(result) if result in {"16", "32", "64"} else None,
        snapshot.language_profile == "cpp" and local_target in metadata,
    )


def _comparable_register_profiles(
    old: AbiSnapshot, before: Function, new: AbiSnapshot, after: Function
) -> tuple[_RegisterProfile, _RegisterProfile] | None:
    old_profile, new_profile = (
        _register_profile(old, before),
        _register_profile(new, after),
    )
    if old_profile is None or new_profile is None:
        return None
    if (
        old_profile.arguments != new_profile.arguments
        and old.parsed_with_build_context != new.parsed_with_build_context
        and any(
            not snapshot.parsed_with_build_context
            and not (snapshot.ast_toolchain or {}).get(CLANG_VECTOR_TARGET_FLAGS)
            for snapshot in (old, new)
        )
    ):
        # A header probe's default target is ambiguous when the other side
        # uses its actual build flags. Both builds may use the same ISA.
        return None
    return old_profile, new_profile


@dataclass(frozen=True, slots=True)
class _RegisterUse:
    integer: int = 0
    sse: int = 0
    wide_bytes: int = 0


def _place_registers(
    arguments: Iterable[_RegisterUse | None], width: int, integer: int | None
) -> tuple[tuple[_RegisterUse, bool], ...]:
    sse = 8
    result = []
    for use in arguments:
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


def _legalized_vector_arguments(
    vector_widths: tuple[int, ...],
    placed: tuple[tuple[_RegisterUse, bool], ...],
    register_width: int,
) -> tuple[str, ...]:
    """Describe direct vector arguments after machine-register legalization."""
    vector_count = len(vector_widths)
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
            pieces = 64 // register_width
            registers = min(pieces, 8 - used_sse)
            if registers == pieces:
                transport = {
                    16: "four 128-bit vector registers",
                    32: "pair of 256-bit vector registers",
                    64: "512-bit vector register",
                }[register_width]
            elif register_width == 32:
                transport = "256-bit vector register and stack"
            else:
                transport = {
                    1: "128-bit vector register and stack",
                    2: "two 128-bit vector registers and stack",
                    3: "three 128-bit vector registers and stack",
                }[registers]
            transports.append(transport)
            used_sse += registers
        elif register_width >= 32:
            transports.append("256-bit vector register")
            used_sse += 1
        elif used_sse == 7:
            transports.append("128-bit vector register and stack")
            used_sse += 1
        else:
            transports.append("pair of 128-bit vector registers")
            used_sse += 2
    return tuple(transports)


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
