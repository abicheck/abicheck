# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Macros a compiler option defines without saying so.

A public header can lay a type out differently behind ``__OPTIMIZE_SIZE__`` or
``_REENTRANT``. The option that defines such a macro (``-Os``, ``-pthread``)
changes no ABI by itself, so the header parse does not get it. The parse then
sees another type than the build did.

GCC, Clang and icpx differ in a few of these macros, so the answer depends on
the driver. Measured with GCC 13, Clang 18 and icpx 2026.2. Stack protector and
CET macros are left out: distributions build their compilers with different
defaults, and a command does not show the default.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .intel_options import compiler_name, is_llvm_driver, openmp_option
from .macro_options import macro_option

__all__ = ["OPTION_MACROS", "macro_flag", "option_macros"]

#: Every macro :func:`option_macros` can answer for.
OPTION_MACROS = (
    "_REENTRANT",
    "__F16C__",
    "__FMA__",
    "__NO_INLINE__",
    "__OPTIMIZE_SIZE__",
    "__OPTIMIZE__",
    "__SANITIZE_ADDRESS__",
    "__SANITIZE_THREAD__",
    "__STDC_HOSTED__",
    "__cpp_sized_deallocation",
)

_LEVEL = re.compile(r"-O(\d*|s|z|g|fast)")
_INTEL_DRIVER = re.compile(r"(?:^|[-_]|^mpii?)icp?x|dpcpp")
_WIDE = re.compile(r"-mavx(?:512|10)")
_BASELINE_CPU = re.compile(r"-march=(?:x86-64|k8|nocona|core2)")
_BEFORE_CXX14 = re.compile(r"-std=(?:c|gnu)\+\+(?:98|03|0x|11)")


def _last(argv: Sequence[str], on: str, off: str) -> bool | None:
    return next((a == on for a in reversed(argv) if a in (on, off)), None)


def _sanitizers(argv: Sequence[str]) -> set[str]:
    active: set[str] = set()
    for arg in argv:
        name, _, values = arg.partition("=")
        if name == "-fsanitize":
            active |= set(values.split(","))
        elif name == "-fno-sanitize":
            gone = set(values.split(","))
            active = set() if "all" in gone else active - gone
    return active


def _own_macros(argv: Sequence[str]) -> set[str]:
    """Macros the command defines or undefines itself. Those win."""
    defines: dict[str, str | None] = {}
    undefines: set[str] = set()
    i = 0
    while i < len(argv):
        i = max(i + 1, macro_option(argv[i], argv, i, defines, undefines))
    return defines.keys() | undefines


def _gcc_macros(argv: Sequence[str], *, cxx: bool) -> dict[str, str | None]:
    """Where GCC differs from the Clang that reads the headers for it."""
    macros: dict[str, str | None] = {}
    if cxx:
        # GCC turns it on with C++14; Clang did so only in version 19.
        asked = _last(argv, "-fsized-deallocation", "-fno-sized-deallocation")
        standard = next((a for a in reversed(argv) if a.startswith("-std=")), "")
        on = _BEFORE_CXX14.fullmatch(standard) is None if asked is None else asked
        macros["__cpp_sized_deallocation"] = "201309L" if on else None
    cpu = next((a for a in reversed(argv) if a.startswith("-march=")), None)
    if any(_WIDE.match(a) for a in argv) and (
        cpu is None or _BASELINE_CPU.fullmatch(cpu)
    ):
        # Clang's AVX-512 implies both, GCC's implies neither.
        for option, macro in (("-mfma", "__FMA__"), ("-mf16c", "__F16C__")):
            if option not in argv:
                macros[macro] = None
    return macros


def _optimization_macros(argv: Sequence[str]) -> dict[str, str | None]:
    levels = [m[1] for a in argv if (m := _LEVEL.fullmatch(a))]
    inline = _last(argv, "-finline", "-fno-inline")
    if not levels:
        # The driver's own default level stands.
        return {"__NO_INLINE__": "1"} if inline is False else {}
    level = levels[-1]
    optimized = not level.isdigit() or int(level) > 0
    return {
        "__NO_INLINE__": None if optimized and inline is not False else "1",
        "__OPTIMIZE__": "1" if optimized else None,
        "__OPTIMIZE_SIZE__": "1" if level in ("s", "z") else None,
    }


def option_macros(argv: Sequence[str], *, cxx: bool = True) -> dict[str, str | None]:
    """What the options of a GNU-style *argv* say about :data:`OPTION_MACROS`.

    A value means defined, ``None`` undefined. A macro the options do not decide,
    or that *argv* sets itself, is missing.
    """
    driver = compiler_name(argv)
    intel = _INTEL_DRIVER.search(driver) is not None
    gcc = not is_llvm_driver(driver)
    macros = _optimization_macros(argv)
    if "-pthread" in argv or (gcc and openmp_option(argv) is not None):
        macros["_REENTRANT"] = "1"
    if _last(argv, "-ffreestanding", "-fhosted") or _last(
        argv, "-fno-hosted", "-fno-freestanding"
    ):
        macros["__STDC_HOSTED__"] = "0"
    if (gcc or intel) and any("-fsanitize=" in a for a in argv):
        active = _sanitizers(argv)
        for name in ("address", "thread"):
            macros[f"__SANITIZE_{name.upper()}__"] = "1" if name in active else None
    if gcc:
        macros.update(_gcc_macros(argv, cxx=cxx))
    own = _own_macros(argv)
    return {name: value for name, value in macros.items() if name not in own}


def macro_flag(name: str, value: str | None) -> str:
    """The parse option that states *value* for the macro *name*."""
    return f"-U{name}" if value is None else f"-D{name}={value}"
