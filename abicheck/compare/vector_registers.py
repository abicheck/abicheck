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
