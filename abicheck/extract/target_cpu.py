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
"""A ``-march=`` the header parser does not know, read as the closest it does.

A build can target a processor newer than the compiler that reads its headers,
and Intel's compiler has names no other one has. The parser then rejects the
whole command. A header tests a few macros of the processor (``__AVX512F__``), so
an older processor with the same vector width answers nearly all of them. The
substitution is reported, because a type guarded by a newer macro is missed.
"""

from __future__ import annotations

import os
import re
import subprocess
import warnings
from collections.abc import Sequence

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..model.execution_cache import memoized
from ..model.intel_options import before_features

__all__ = ["compiler_reads", "known_target_cpu"]

_AVX10_1 = (
    "-march=skylake-avx512",
    *("-mavx512vnni", "-mavx512bf16", "-mavx512fp16", "-mavx512ifma"),
    *("-mavx512vbmi", "-mavx512vbmi2", "-mavx512bitalg", "-mavx512vpopcntdq"),
)
_AVX512_BASE = tuple(f"-mavx512{name}" for name in ("f", "bw", "dq", "vl", "cd"))

_NO_KEY_LOCKER = ("-mno-widekl", "-mno-kl")

#: A processor to the flags that stand in for it. Each keeps every macro of the
#: stand-in, and the stand-in keeps the vector width.
_STAND_INS: dict[str, tuple[str, ...]] = {
    "arrowlake": ("-march=alderlake",),
    "arrowlake-s": ("-march=arrowlake",),
    "lunarlake": ("-march=arrowlake-s",),
    "pantherlake": ("-march=arrowlake-s", *_NO_KEY_LOCKER),
    "wildcatlake": ("-march=pantherlake",),
    "clearwaterforest": ("-march=sierraforest", *_NO_KEY_LOCKER),
    "sierraforest": ("-march=alderlake",),
    "grandridge": ("-march=sierraforest",),
    "emeraldrapids": ("-march=sapphirerapids",),
    "graniterapids": ("-march=sapphirerapids",),
    "graniterapids-d": ("-march=graniterapids",),
    "diamondrapids": ("-march=graniterapids",),
    "novalake": ("-march=pantherlake", *_AVX512_BASE, *_AVX10_1[1:]),
    "core-avx10-1": _AVX10_1,
    "core-avx10-2": _AVX10_1,
}


#: ``-march=`` names of other architectures, which must fail and not be dropped:
#: reading headers for the wrong one gives no usable layout.
_NOT_X86 = re.compile(r"arm|rv\d|mips|octeon|loongarch|la\d|z\d|arch\d")


def compiler_reads(compiler: str, *flags: str) -> bool:
    """Whether *compiler* preprocesses an empty C++ file with *flags*."""
    command = [compiler, *flags, "-E", "-x", "c++", os.devnull]
    try:
        done = run_bounded(command, timeout=PROBE_HANG_TIMEOUT_S, capture_output=True)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


@memoized(maxsize=64)
def _rejects(compiler: str, target: tuple[str, ...], flags: tuple[str, ...]) -> bool:
    """Whether *compiler* works for *target* and has never heard of *flags*."""
    if target and not compiler_reads(compiler, *target):
        target = ()  # GCC has no --target; it is built for one
    return not compiler_reads(compiler, *target, *flags) and compiler_reads(
        compiler, *target
    )


def known_target_cpu(command: Sequence[str], *compilers: str) -> list[str]:
    """*command* with a ``-march=`` that every one of *compilers* accepts.

    A processor with no usable stand-in is left out: the headers are then read
    for the default one, which is reported as well.
    """
    cpu = asked = _effective_cpu(command)
    if not asked or _NOT_X86.match(asked):
        return list(command)
    target = _target(command)
    flags: tuple[str, ...] = (f"-march={asked}",)
    while flags and any(_rejects(c, target, flags) for c in compilers):
        stand_in = _STAND_INS.get(cpu, ())
        flags = (*stand_in, *flags[1:]) if stand_in else ()
        cpu = _effective_cpu(flags)
    if cpu == asked:
        return list(command)
    # One text at one place, so that a dump with many parses says it once.
    warnings.warn(
        f"The compiler that reads the headers does not know -march={asked}. They "
        "are read for the closest processor it knows, so a type guarded by a newer "
        "processor macro is compared as if that macro were off.",
        UserWarning,
        stacklevel=1,
    )
    rest = [arg for arg in command if not arg.startswith("-march=")]
    return before_features(rest, flags)


def _target(command: Sequence[str]) -> tuple[str, ...]:
    """The options of *command* that choose the architecture."""
    found: list[str] = []
    for i, arg in enumerate(command):
        if arg.startswith("--target=") or arg in ("-m32", "-m64", "-mx32"):
            found.append(arg)
        elif arg == "-target":
            found += command[i : i + 2]
    return tuple(found)


def _effective_cpu(command: Sequence[str]) -> str:
    chosen = [a for a in command if a.startswith("-march=")]
    return chosen[-1].removeprefix("-march=") if chosen else ""
