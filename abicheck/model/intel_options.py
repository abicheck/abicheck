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
"""Intel oneAPI option spellings, read as the GNU ones they stand for.

``icx``/``icpx`` select the target CPU with ``-x<code>`` (``/Qx<code>`` under
``icx-cl``) and switch OpenMP and link-time optimization with options of their
own. Clang and CastXML, which read the headers, know none of them. A dropped
``-xCORE-AVX512`` leaves ``__AVX512F__`` undefined, so a vector type or an
alignment the library was built with reads as the baseline one.

Measured with icpx 2026.2: each ``-x<code>`` below defines the same macros as
the ``-march=`` it maps to (tuning aside), and ``-ax<code>`` defines none, because it only adds
code paths chosen at run time.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

__all__ = [
    "COMPILER_LAUNCHERS",
    "OPENMP_MACRO",
    "before_features",
    "compiler_name",
    "gnu_target_argv",
    "intel_isa_flags",
    "is_llvm_driver",
    "openmp_option",
    "openmp_parse_flags",
]

#: Codes that are not a ``-march=`` name, or whose usual name is another one.
_CODE_FLAGS: dict[str, tuple[str, ...]] = {
    "HOST": ("-march=native",),
    "CORE-AVX512": ("-march=skylake-avx512",),
    "COMMON-AVX512": (
        "-march=haswell",
        *("-madx", "-maes", "-mprfchw", "-mrdseed", "-mavx512f", "-mavx512cd"),
    ),
    **dict.fromkeys(("CORE-AVX2", "AVX2"), ("-march=haswell",)),
    "CORE-AVX-I": ("-march=ivybridge",),
    "AVX": ("-march=sandybridge",),
    "SSE4.2": ("-march=nehalem",),
    "SSE4.1": ("-march=core2", "-msse4.1"),
    "SSSE3": ("-march=core2",),
    "SSE3": ("-march=nocona",),
    "ATOM_SSE4.2": ("-march=silvermont",),
    "ATOM_SSSE3": ("-march=bonnell",),
    "MIC-AVX512": ("-march=knl",),
    "ICELAKE": ("-march=icelake-client",),
    # Only Intel's compiler knows these two; a header parse with another one
    # reads them through ``extract.target_cpu``.
    "AVX10.1": ("-march=core-avx10-1",),
    "AVX10.2": ("-march=core-avx10-2",),
    **dict.fromkeys(
        ("KABYLAKE", "COFFEELAKE", "WHISKEYLAKE", "AMBERLAKE", "COMETLAKE"),
        ("-march=skylake",),
    ),
}

#: Processor codes that are the ``-march=`` name in any case.
_CPU_NAMES = frozenset(
    "ALDERLAKE ARROWLAKE ARROWLAKE-S BONNELL BROADWELL CANNONLAKE CASCADELAKE "
    "CLEARWATERFOREST COOPERLAKE DIAMONDRAPIDS EMERALDRAPIDS GOLDMONT "
    "GOLDMONT-PLUS GRACEMONT GRANDRIDGE GRANITERAPIDS GRANITERAPIDS-D HASWELL "
    "ICELAKE-CLIENT ICELAKE-SERVER IVYBRIDGE KNL KNM LUNARLAKE METEORLAKE NEHALEM "
    "NOVALAKE PANTHERLAKE RAPTORLAKE ROCKETLAKE SANDYBRIDGE SAPPHIRERAPIDS "
    "SIERRAFOREST SILVERMONT SKYLAKE SKYLAKE-AVX512 TIGERLAKE TREMONT WESTMERE "
    "WILDCATLAKE "
    "X86-64 X86-64-V2 X86-64-V3 X86-64-V4".split()
)

#: A code newer than the list above: capitals, unlike any language name.
_CODE = re.compile(r"[A-Z][A-Z0-9][A-Z0-9_.-]+")

#: ``/arch:`` values ``cl`` and ``clang-cl`` read themselves.
_MSVC_ARCH = frozenset({"IA32", "SSE", "SSE2", "SSE4.2", "AVX", "AVX2", "AVX512"})

#: Options whose next argument is a file or a name, never another option.
_OPERAND_OPTIONS = frozenset(
    "-o -MF -MT -MQ -MJ -I -isystem -iquote -idirafter -iprefix -iwithprefix "
    "-iwithprefixbefore -isysroot -include -imacros -include-pch -D -U -L -B -T "
    "-Xclang -Xlinker -Xassembler -Xpreprocessor /I /D /U /FI".split()
)

_SPELLINGS = {
    "-ipo": "-flto",
    "-no-ipo": "-fno-lto",
    "/Qipo": "-flto",
    "/Qipo-": "-fno-lto",
}


def intel_isa_flags(code: str) -> tuple[str, ...] | None:
    """The GNU flags an ``-x`` value selects, ``None`` when it names a language.

    Intel reads the known codes in any case. An unknown one counts only in
    capitals, so a language this module has not heard of stays a language.
    """
    upper = code.upper()
    if upper in _CODE_FLAGS:
        return _CODE_FLAGS[upper]
    if upper in _CPU_NAMES or _CODE.fullmatch(code):
        return (f"-march={code.lower()}",)
    return None


def _isa_option(
    argv: Sequence[str], i: int, *, msvc: bool
) -> tuple[tuple[str, ...], int] | None:
    """The GNU flags and length of the Intel target option at *i*, if any."""
    arg = argv[i]
    if msvc:
        if arg[:3] in ("/Qx", "-Qx"):
            flags = intel_isa_flags(arg[3:])
        elif arg[:6] in ("/arch:", "-arch:") and _is_intel_arch(arg[6:]):
            flags = intel_isa_flags(arg[6:])
        else:
            return None
        return (flags, 1) if flags else None
    if arg == "-x" and i + 1 < len(argv):
        flags = intel_isa_flags(argv[i + 1])
        return (flags, 2) if flags else None
    if arg.startswith("-x") and len(arg) > 2:
        flags = intel_isa_flags(arg[2:])
        return (flags, 1) if flags else None
    return None


def _is_intel_arch(value: str) -> bool:
    # Arm levels (armv8.2, VFPv4) and AVX10.x belong to cl; Intel's are x86 names.
    upper = value.upper()
    return upper not in _MSVC_ARCH and not upper.startswith(
        ("ARMV", "VFPV", "AVX10", "SVE")
    )


def before_features(flags: Sequence[str], cpu: Sequence[str]) -> list[str]:
    """*flags* with the CPU choice *cpu* ahead of every ``-m<feature>``.

    A CPU spelled as a name plus features must not undo a ``-mno-avx512f`` that
    the build applied on top of it, wherever that stood.
    """
    first = next((i for i, f in enumerate(flags) if f.startswith("-m")), len(flags))
    return [*flags[:first], *cpu, *flags[first:]]


def gnu_target_argv(argv: Sequence[str], *, msvc: bool = False) -> list[str]:
    """*argv* with Intel's target and IPO options in their GNU spelling.

    ``-x<code>`` and ``-march=`` set one thing and the last of them wins, so a
    CPU choice that an Intel option overrides, or that overrides one, is left
    out. ``-m<feature>`` flags apply on top of the CPU wherever they stand.
    ``-fast`` picks the build host's CPU unless an ``-x`` names one, and link-time
    optimization unless ``-no-ipo`` stands anywhere; both hold in any order.
    """
    # An option stays together with its operand, which may look like an option.
    out: list[tuple[str, ...]] = []
    cpu: tuple[str, ...] = ()
    intel = fast = False
    i = 0
    while i < len(argv):
        arg = argv[i]
        if msvc and arg.startswith("-arch:"):
            arg = "/" + arg[1:]
        # ``cl`` has no dependency options: its ``-MT`` is the static runtime.
        if arg in _OPERAND_OPTIONS and not (msvc and arg.startswith("-M")):
            out.append(tuple(argv[i : i + 2]))
            i += 2
            continue
        option = _isa_option(argv, i, msvc=msvc)
        if option is not None:
            intel = True
            cpu, width = option
            i += width
            continue
        if arg.startswith(("-march=", "/arch:")):
            cpu = (arg,)
        fast = fast or arg == ("/fast" if msvc else "-fast")
        out.append((_SPELLINGS.get(arg, arg),))
        i += 1
    fast = fast and "clang" not in compiler_name(argv)
    if fast and not {("-flto",), ("-fno-lto",)} & set(out):
        out.append(("-flto",))
    if fast and not intel:
        cpu = _CODE_FLAGS["HOST"]
    if not (fast or intel):
        return [arg for option in out for arg in option]
    rest = [o for o in out if not o[0].startswith(("-march=", "/arch:"))]
    first = next((i for i, o in enumerate(rest) if o[0].startswith("-m")), len(rest))
    options = [*rest[:first], cpu, *rest[first:]]
    return [arg for option in options for arg in option]


#: OpenMP switches as ``(which switch, on)``. Intel's and the GNU one are separate.
_GNU_OPENMP = {
    **dict.fromkeys(("-qopenmp", "-fiopenmp"), ("intel", True)),
    **dict.fromkeys(("-qno-openmp", "-fno-iopenmp"), ("intel", False)),
    **dict.fromkeys(("-fopenmp", "--openmp"), ("gnu", True)),
    **dict.fromkeys(("-fno-openmp", "--no-openmp"), ("gnu", False)),
}
_MSVC_OPENMP = {
    **dict.fromkeys(("/Qopenmp", "/Qiopenmp"), ("intel", True)),
    "/Qopenmp-": ("intel", False),
    **dict.fromkeys(("/openmp", "/openmp:experimental"), ("gnu", True)),
    "/openmp-": ("gnu", False),
}
_RUNTIME = "-fopenmp="
#: How a parse command spells the macro OpenMP defines, in every dialect.
OPENMP_MACRO = "-D_OPENMP="


#: Compiler caches and distributors that prefix the real compiler in a command.
COMPILER_LAUNCHERS = frozenset(
    {"ccache", "sccache", "distcc", "icecc", "icerun", "buildcache", "gomacc"}
)
_LAUNCHERS = COMPILER_LAUNCHERS | {"env"}
#: Options of ``env`` whose next argument is a directory or a name.
_ENV_OPERANDS = frozenset({"-C", "--chdir", "-u", "--unset"})
#: ``mpicxx`` holds ``icx`` by accident; ``mpiicpx`` is Intel's wrapper of icpx.
_LLVM_DRIVER = re.compile(r"clang|dpcpp|(?:^|[-_]|^mpii?)icp?x")
#: What ``-fopenmp-version=`` makes Clang define; 5.1 is its default.
_OPENMP_VERSIONS = {
    **{"31": "201107", "40": "201307", "45": "201511", "50": "201811"},
    **{"51": "202011", "52": "202111", "60": "202411"},
}


def compiler_name(argv: Sequence[str]) -> str:
    """The file name of the compiler *argv* runs, past ``env`` and a cache."""
    for before, arg in zip(("", *argv), argv):
        if arg.startswith("-") or before in _ENV_OPERANDS:
            continue
        name = arg.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if name.removesuffix(".exe") not in _LAUNCHERS and "=" not in name:
            return name
    return ""


def is_llvm_driver(name: str) -> bool:
    """Whether the compiler called *name* is Clang or built on it."""
    return _LLVM_DRIVER.search(name) is not None


def _msvc_openmp_switches(argv: Sequence[str]) -> dict[str, tuple[str, bool]]:
    driver = compiler_name(argv)
    if driver in ("cl", "cl.exe"):
        # clang-cl accepts this value and compiles without OpenMP.
        return {**_MSVC_OPENMP, "/openmp:llvm": ("gnu", True)}
    if "clang" in driver:
        return {k: v for k, v in _MSVC_OPENMP.items() if v[0] == "gnu"}
    return _MSVC_OPENMP


def openmp_option(argv: Sequence[str], *, msvc: bool = False) -> str | None:
    """The option that compiles *argv* with OpenMP, ``None`` when nothing does.

    OpenMP defines ``_OPENMP``. Each switch is last-one-wins: with icpx
    ``-qopenmp -fno-openmp`` leaves OpenMP on. Clang told to use libgomp ignores
    ``-fopenmp`` and defines nothing.
    """
    switches = _msvc_openmp_switches(argv) if msvc else _GNU_OPENMP
    state: dict[str, str | None] = {}
    runtime = ""
    for arg in argv:
        spelled = "/" + arg[1:] if msvc and arg[:1] == "-" else arg
        if not msvc and arg.startswith(_RUNTIME):
            runtime = arg.removeprefix(_RUNTIME)
            spelled = "-fopenmp"
        if spelled in switches:
            which, on = switches[spelled]
            state[which] = arg if on else None
    if runtime == "libgomp":
        return None
    return next(filter(None, state.values()), None)


def _sets_openmp_macro(argv: Sequence[str]) -> bool:
    """Whether *argv* defines or undefines ``_OPENMP`` itself.

    That beats the option in any order, and the parse gets it with the other
    macros of the build.
    """
    for before, arg in zip(("", *argv), argv):
        joined = arg[2:] if arg[:2] in ("-D", "-U", "/D", "/U") else ""
        split = arg if before in ("-D", "-U", "/D", "/U") else ""
        if "_OPENMP" in (joined.partition("=")[0], split.partition("=")[0]):
            return True
    return False


def openmp_parse_flags(argv: Sequence[str], *, msvc: bool) -> list[str]:
    """What a header parse needs to see the ``_OPENMP`` this build defined.

    A public header can lay a type out differently behind ``#ifdef _OPENMP``.
    The parse gets the macro and not the option: Clang then skips ``#pragma omp``
    lines, some of which it rejects although GCC accepts them, and they declare
    nothing.
    """
    if _sets_openmp_macro(argv) or openmp_option(argv, msvc=msvc) is None:
        return []
    driver = compiler_name(argv)
    if driver in ("cl", "cl.exe"):
        return [f"{OPENMP_MACRO}200203"]
    if not is_llvm_driver(driver):
        return [f"{OPENMP_MACRO}201511"]
    option = "-fopenmp-version="
    asked = [a.removeprefix(option) for a in argv if a.startswith(option)]
    version = _OPENMP_VERSIONS.get(asked[-1] if asked else "51", "202011")
    return [f"{OPENMP_MACRO}{version}"]
