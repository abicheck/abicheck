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
from .macro_options import options_only, own_macros

__all__ = [
    "DEFAULT_MACROS",
    "OPTION_MACROS",
    "gcc_sized_deallocation",
    "macro_flag",
    "option_macros",
]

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

#: What they are when no option decides them. Every driver here agrees.
DEFAULT_MACROS: dict[str, str | None] = {
    "_REENTRANT": None,
    "__NO_INLINE__": "1",
    "__OPTIMIZE_SIZE__": None,
    "__OPTIMIZE__": None,
    "__SANITIZE_ADDRESS__": None,
    "__SANITIZE_THREAD__": None,
    "__STDC_HOSTED__": "1",
}

_LEVEL = re.compile(r"-O(\d*|s|z|g|fast)")
_INTEL_DRIVER = re.compile(r"(?:^|[-_]|^mpii?)icp?x|dpcpp")
_WIDE = re.compile(r"-mavx(?:512|10)")
_BASELINE_CPU = re.compile(r"-march=(?:x86-64|k8|nocona|core2)")
_BEFORE_CXX14 = re.compile(r"(?:c|gnu)\+\+(?:98|03|0x|11)")
#: Intel's compiler optimizes unless it is asked for debug information.
_INTEL_DEBUG = re.compile(r"-g(?:\d|gdb\d?|dwarf(?:-\d)?|line-tables-only)?|-debug")
#: Options whose file fixes the language settings of the parse that reads it.
_DECIDED_ELSEWHERE = (
    "@",
    "-fmodule-file=",
    "-fprebuilt-module-path",
    "-include-pch",
    "--include-pch",
)


def _last(argv: Sequence[str], on: str, off: str) -> bool | None:
    return next((a == on for a in reversed(argv) if a in (on, off)), None)


def _hosted(argv: Sequence[str], *, gxx: bool) -> bool:
    """The last of the four spellings counts. For C++, GCC ignores two of them."""
    states = {"-ffreestanding": False, "-fno-freestanding": True}
    if not gxx:
        states |= {"-fhosted": True, "-fno-hosted": False}
    return next((states[a] for a in reversed(argv) if a in states), True)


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


def _standard(argv: Sequence[str]) -> str:
    """The language standard *argv* asks for, empty when it asks for none."""
    found = ""
    for arg, following in zip(argv, [*argv[1:], ""]):
        if arg == "-ansi":
            found = "c++98"
        elif arg.startswith(("-std=", "--std=")):
            found = arg.partition("=")[2]
        elif arg == "--std":
            found = following
    return found


def _sized_deallocation(argv: Sequence[str]) -> str | None:
    """GCC and Intel turn it on with C++14; Clang did so only in version 19."""
    asked = _last(argv, "-fsized-deallocation", "-fno-sized-deallocation")
    if asked is None:
        asked = _BEFORE_CXX14.fullmatch(_standard(argv)) is None
    return "201309L" if asked else None


def gcc_sized_deallocation(argv: Sequence[str]) -> list[str]:
    """What a Clang reading GCC's C++ headers must add to declare what GCC does.

    Before version 19 Clang has no ``operator delete(void*, size_t, align_val_t)``
    unless asked, so a header that calls it did not parse: 73 of the 78 public
    headers of Intel SVS. A response file may hold an option that decides it, and
    Clang rejects a module or PCH file built under the other setting.
    """
    if any(
        arg.startswith(_DECIDED_ELSEWHERE) or arg.endswith("sized-deallocation")
        for arg in argv
    ):
        return []
    return ["-fsized-deallocation"] if _sized_deallocation(argv) else []


def _gcc_macros(argv: Sequence[str]) -> dict[str, str | None]:
    """Where GCC differs from the Clang that reads the headers for it."""
    macros: dict[str, str | None] = {}
    cpu = next((a for a in reversed(argv) if a.startswith("-march=")), None)
    if any(_WIDE.match(a) for a in argv) and (
        cpu is None or _BASELINE_CPU.fullmatch(cpu)
    ):
        # Clang's AVX-512 implies both, GCC's implies neither.
        for option, macro in (("-mfma", "__FMA__"), ("-mf16c", "__F16C__")):
            if option not in argv:
                macros[macro] = None
    return macros


def _optimization_macros(argv: Sequence[str], *, intel: bool) -> dict[str, str | None]:
    levels = [m[1] for a in argv if (m := _LEVEL.fullmatch(a))]
    if intel and not levels:
        debug = any(map(_INTEL_DEBUG.fullmatch, argv)) and "-fast" not in argv
        levels = ["0" if debug else "2"]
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


def _windows_target(
    argv: Sequence[str], driver: str, target_triple: str, native_windows: bool
) -> bool:
    for arg, operand in zip(argv, [*argv[1:], ""]):
        if arg in ("-target", "--target"):
            target_triple = operand
        elif arg.startswith(("--target=", "-target=")):
            target_triple = arg.partition("=")[2]
    target = (target_triple or driver).lower().split("-")
    if any(part.startswith(("mingw", "windows", "win32")) for part in target):
        return True
    return not target_triple and "linux" not in target and native_windows


def _thread_macros(
    argv: Sequence[str], driver: str, *, gcc: bool, openmp: bool, windows: bool
) -> dict[str, str | None]:
    pthread = "-pthread" in argv or (gcc and openmp)
    if windows:
        if not gcc:
            return {"_REENTRANT": None} if pthread else {}
        # MinGW GCC's *cpp specs vary with its configured thread model.
        # A bare g++ does not identify those specs. Never run a recorded
        # compiler to guess them.
        name = driver.removesuffix(".exe")
        if name.endswith("-posix"):
            return {"_REENTRANT": None if "-no-pthread" in argv else "1"}
        if not name.endswith("-win32"):
            return {}
    return {"_REENTRANT": "1"} if pthread else {}


def option_macros(
    argv: Sequence[str],
    *,
    cxx: bool = True,
    target_triple: str = "",
    native_windows: bool = False,
) -> dict[str, str | None]:
    """What the options of a GNU-style *argv* say about :data:`OPTION_MACROS`.

    A value means defined, ``None`` undefined. A macro the options do not decide,
    or that *argv* sets itself, is missing.
    """
    own = own_macros(argv)
    openmp = openmp_option(argv) is not None
    argv = options_only(argv)
    driver = compiler_name(argv)
    intel = _INTEL_DRIVER.search(driver) is not None
    gcc = not is_llvm_driver(driver)
    macros = _optimization_macros(argv, intel=intel)
    windows = _windows_target(argv, driver, target_triple, native_windows)
    macros.update(_thread_macros(argv, driver, gcc=gcc, openmp=openmp, windows=windows))
    if not _hosted(argv, gxx=gcc and cxx):
        macros["__STDC_HOSTED__"] = "0"
    if (gcc or intel) and any("-fsanitize=" in a for a in argv):
        active = _sanitizers(argv)
        for name in ("address", "thread"):
            macros[f"__SANITIZE_{name.upper()}__"] = "1" if name in active else None
    if (gcc or intel) and cxx:
        macros["__cpp_sized_deallocation"] = _sized_deallocation(argv)
    if gcc:
        macros.update(_gcc_macros(argv))
    return {name: value for name, value in macros.items() if name not in own}


def macro_flag(name: str, value: str | None) -> str:
    """The parse option that states *value* for the macro *name*."""
    return f"-U{name}" if value is None else f"-D{name}={value}"
