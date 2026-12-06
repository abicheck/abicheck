# SPDX-License-Identifier: Apache-2.0
"""Objects the SYCL runtime headers instantiate inside a library.

``<sycl/sycl.hpp>`` gives every kernel per-kernel ``sycl::_V1::detail``
objects (``CompileTimeKernelInfo<…>``, the function-local ``Info`` of
``getDeviceKernelInfo<…>`` and its guard variable). They have vague linkage,
so they show in ``.dynsym``, but no consumer declares or binds to them: the
runtime headers own them. Their placement-derived alignment changes with
every unrelated kernel edit, which is toolchain noise, not the library's ABI.
When the library under test *is* the SYCL runtime, they are its own surface.
"""

from __future__ import annotations

from ..model.snapshot import AbiSnapshot

__all__ = ["is_sycl_runtime_header_object"]

# Itanium spellings of an entity in ``sycl::_V1::detail``: the entity itself,
# a local name inside one of its functions, and those names' guard variables.
_PREFIXES = tuple(
    f"{lead}N4sycl3_V16detail"
    for lead in ("_Z", "_ZZ", "_ZGV", "_ZGVZ", "_ZTH", "_ZTW")
)


def _is_sycl_runtime(snapshot: AbiSnapshot) -> bool:
    elf = snapshot.elf
    names = (snapshot.library or "", elf.soname if elf is not None else "")
    return any(n.rsplit("/", 1)[-1].startswith("libsycl") for n in names)


def is_sycl_runtime_header_object(
    old: AbiSnapshot, new: AbiSnapshot, symbol: str
) -> bool:
    """True when *symbol* is a ``sycl::_V1::detail`` object the runtime headers
    placed in a library that is not the SYCL runtime itself."""
    if not symbol.startswith(_PREFIXES):
        return False
    return not (_is_sycl_runtime(old) or _is_sycl_runtime(new))
