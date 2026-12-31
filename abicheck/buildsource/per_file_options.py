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
"""Options that may differ between the sources behind one public header.

A header is parsed under one compile context, and sources that disagree on an
ABI-relevant option leave no single answer. Some options are set per file as a
matter of course and do not make the header ambiguous: link-time optimization
and tuning declare nothing, a library with a kernel per instruction set compiles
each for its own processor, and OpenMP is often on for a few files only.
"""

from __future__ import annotations

import re
import sys
import warnings
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from .._compiler_options import replays_into_parse
from ..header_utils import build_context_include_dirs_ordered
from ..model.intel_options import openmp_parse_flags
from ..model.macro_options import options_only, own_macros
from ..model.option_macros import (
    DEFAULT_MACROS,
    OPTION_MACROS,
    macro_flag,
    option_macros,
)
from .adapters.adapter_shared import _is_msvc_command
from .build_evidence import CompileUnit
from .codegen_options import is_codegen_only_key

__all__ = ["Settled", "settle_per_file_options"]

#: Options that choose the processor or one of its features. ``-m32`` and the
#: ``-mabi=`` family choose an ABI and are not here.
_PROCESSOR = re.compile(
    r"-march=|/arch:|-mcpu=|-m(?:no-)?(?:s?sse|avx|amx|fma|f16c|bmi|lzcnt|popcnt|aes|"
    r"vaes|pclmul|vpclmul|sha|gfni|adx|movbe|rdrnd|rdseed|prfchw|xsave|clflushopt|clwb)"
)

_WIDE = re.compile(r"-m(?:avx512|avx10|amx)")
_NO_WIDE = re.compile(r"-mno-(?:avx512|avx10|amx)")

#: The macros those options define, spelled out: an include guard such as
#: ``__SHAPE_H__`` or ``__AVX_UTILS_H__`` starts like one.
_X86_MACRO = re.compile(
    r"\b__(?:AVX2?|AVXVNNI(?:INT8|INT16)?|AVXIFMA|AVXNECONVERT|AVX512[A-Z0-9]+|"
    r"AVX10_[12](?:_\d+)?|SSE[23]?(?:_MATH)?|SSSE3|SSE4_[12]|SSE4A|FMA4?|F16C|BMI2?|"
    r"AMX_(?:TILE|INT8|BF16|FP16|COMPLEX|AVX512|TF32|TRANSPOSE|MOVRS)|LZCNT|POPCNT|"
    r"V?AES|PCLMUL|VPCLMULQDQ|SHA(?:512)?|GFNI|ADX|MOVBE|RDRND|RDSEED|PRFCHW|XSAVE\w?|"
    r"CLFLUSHOPT|CLWB|BIGGEST_ALIGNMENT)__\b"
)
_ARM_MACRO = re.compile(
    r"\b(?:__ARM_(?:NEON|ARCH|FP|FEATURE_\w+|SIZEOF_\w+)|__ARM_NEON__|"
    r"__BIGGEST_ALIGNMENT__)\b"
)
_ARM_OPTION = re.compile(r"-mcpu=|-march=arm|/arch:(?:arm|vfp|sve)", re.IGNORECASE)
_TESTED_MACRO = re.compile(rf"\b(?:_OPENMP|{'|'.join(OPTION_MACROS)})\b")
#: A unit whose options do not decide the macro.
_UNDECIDED = "?"
_MAIN = re.compile(r"\bint\s+main\s*\(")
_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
_INCLUDE = re.compile(r'^\s*#\s*include\s*[<"]([^">]+)[">]', re.MULTILINE)


def _declares_nothing(flag: str) -> bool:
    return (
        flag.startswith(("-flto", "-fno-lto"))
        or is_codegen_only_key(flag.partition("=")[0])
        or not replays_into_parse(flag)
    )


def _is_processor(flag: str) -> bool:
    return _PROCESSOR.match(flag) is not None


def _processor(flags: Sequence[str]) -> tuple[str, ...]:
    """The processor *flags* choose, spelled alike when they surely mean the same.

    The last ``-march=`` counts, wherever it stands. Features that are all turned
    on, or all off, may stand in any order. A mix keeps its order, because one
    feature implies others: ``-mno-avx -mavx2`` has AVX2, the reverse has not.
    Only another wide feature implies AVX-512 or AMX, so a ``-mno-avx512f`` may
    stand anywhere among the narrower ones.
    """
    cpu: dict[str, str] = {}
    features: list[str] = []
    for flag in flags:
        if "=" in flag or flag.startswith("/arch:"):
            cpu[re.split("[=:]", flag)[0]] = flag
        else:
            features.append(flag)
    without: list[str] = []
    if not any(_WIDE.match(f) for f in features):
        without = sorted({f for f in features if _NO_WIDE.match(f)})
        features = [f for f in features if not _NO_WIDE.match(f)]
    if len({f.startswith("-mno-") for f in features}) < 2:
        features = sorted(set(features))
    return (*sorted(cpu.values()), *features, *without)


#: x86 options of which each has everything that those before it have. The rest of
#: ``-march=`` names a processor, and is compared by name only.
_LEVELS = {
    name: level
    for level, names in enumerate(
        (
            "-march=x86-64 -msse -msse2",
            "-msse3",
            "-mssse3",
            "-msse4.1",
            "-msse4.2 -msse4 -march=nehalem -march=corei7 -march=x86-64-v2",
            "-mavx",
            "-mavx2",
            "-mavx512f",
            "-march=skylake-avx512 -march=x86-64-v4",
        )
    )
    for name in names.split()
}


def _least(choices: list[list[str]]) -> list[str]:
    """The options of the least capable processor, none when that is not clear.

    A library built for one processor that gets a kernel for a better one keeps
    the context of its headers.
    """

    def below(one: list[str], two: list[str]) -> bool:
        if set(one) <= set(two):
            return not any(f.startswith("-mno-") for f in two)
        levels = [_LEVELS.get(f, -1) for f in one]
        return -1 not in levels and max(levels) < max(
            (_LEVELS.get(f, -1) for f in two), default=-1
        )

    for one in choices:
        if all(one is two or below(one, two) for two in choices):
            return one
    return []


def _is_program(unit: CompileUnit) -> bool:
    """Whether the source has a ``main``: a test or a tool, not the library."""
    source = Path(unit.directory).expanduser() / Path(unit.source).expanduser()
    return _MAIN.search(_code(source)) is not None


def _options(unit: CompileUnit) -> tuple[str, ...]:
    """The words of the command that can set a processor or a macro."""
    words = [a for a in options_only(unit.argv) if a.startswith("-")]
    return (*unit.argv[:1], *unit.abi_relevant_flags, *words)


def _with_flags(unit: CompileUnit, flags: list[str]) -> CompileUnit:
    return replace(unit, abi_relevant_flags=flags)


class Settled(NamedTuple):
    """What :func:`settle_per_file_options` decided."""

    units: list[CompileUnit]
    #: Options of the header parse for the macros that the units' options imply.
    flags: list[str]
    #: For ``CompileContext.unit_options``.
    unit_options: tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None


def _settle_processor(
    units: list[CompileUnit], headers: Sequence[Path], own: list[int]
) -> tuple[list[CompileUnit], list[str], list[list[str]]]:
    """The units with one processor, its options, and the options of each of *own*.

    *own* are the positions of the library's units, which choose the processor.
    The last two are empty when there is nothing to tell apart.
    """
    none: tuple[list[str], list[list[str]]] = ([], [[] for _ in own])
    spelled = [[f for f in u.abi_relevant_flags if _is_processor(f)] for u in units]
    if all(flags == spelled[0] for flags in spelled):
        return units, *none
    ours = [spelled[i] for i in own]
    chosen = {_processor(flags): flags for flags in reversed(ours)}
    rest = [[f for f in u.abi_relevant_flags if not _is_processor(f)] for u in units]
    if len(chosen) == 1:
        # One processor in several spellings.
        return [_with_flags(u, [*r, *ours[0]]) for u, r in zip(units, rest)], *none
    arm = any(_ARM_OPTION.match(f) for flags in ours for f in flags)
    macro = _ARM_MACRO if arm else _X86_MACRO
    named = ", ".join(sorted(" ".join(v) or "(none)" for v in chosen))
    if any(macro.search(_code(h)) for h in headers):
        parsed = _least(list(chosen.values()))
        _warn(
            f"are compiled for different processors: {named}. The headers test the "
            f"processor and are read with {' '.join(parsed) or 'none of these options'}. "
            "A type that has another layout in some sources is reported"
        )
        return (
            [_with_flags(u, [*r, *parsed]) for u, r in zip(units, rest)],
            parsed,
            ours,
        )
    _warn(
        f"are compiled for different processors: {named}. The headers are read "
        "without these options. A type that another header makes depend on one is "
        "compared in its default layout, and reported if the sources differ on it"
    )
    return [_with_flags(u, r) for u, r in zip(units, rest)], [], ours


def settle_per_file_options(
    units: Sequence[CompileUnit], headers: Sequence[Path]
) -> Settled:
    """*units* less the per-file options they disagree on, and the macros they imply.

    With processors that differ, the headers are read for none of them: that is
    what a consumer compiled without such an option sees, and it does not depend
    on how many kernels there are. A header that tests a processor macro itself
    has several layouts. It is read the way one of the sources reads it, and the
    options of all of them are returned, so that the layouts can be compared.
    OpenMP is on only when it is on everywhere, in its oldest version.
    """
    settled = list(units)
    silent = {
        tuple(f for f in u.abi_relevant_flags if _declares_nothing(f)) for u in units
    }
    if len(silent) > 1:
        settled = [
            _with_flags(
                u, [f for f in u.abi_relevant_flags if not _declares_nothing(f)]
            )
            for u in settled
        ]
    if not settled:
        return Settled(settled, [], None)
    # A test or a tool that reads the headers too does not speak for the library.
    own = list(range(len(units)))
    if len({_options(u) for u in units}) > 1:
        own = [i for i in own if not _is_program(units[i])] or own
    settled, parsed, processors = _settle_processor(settled, headers, own)
    flags, macros = _implied_macros([units[i] for i in own], headers)
    every = dict.fromkeys((*p, *m) for p, m in zip(processors, macros))
    return Settled(
        settled, flags, (tuple(parsed), tuple(every)) if len(every) > 1 else None
    )


def _implied_macros(
    units: Sequence[CompileUnit], headers: Sequence[Path]
) -> tuple[list[str], list[list[str]]]:
    """Parse options for the macros the units' options define without saying so.

    The second list has, for each unit, the options where the units disagree.

    A macro counts when every unit agrees on it. Those of :data:`OPTION_MACROS`
    are passed only when a header tests them, since nearly every build has one.
    """
    openmp = [openmp_parse_flags(u.argv, msvc=_is_msvc_command(u.argv)) for u in units]
    implied = [
        {}
        if _is_msvc_command(u.argv)
        else option_macros(
            u.argv,
            cxx=u.language.lower() != "c",
            target_triple=u.target_triple,
            native_windows=sys.platform == "win32",
        )
        for u in units
    ]
    names = {name for macros in implied for name in macros}
    for unit, macros in zip(units, implied):
        # A unit without the option has the macro's default, and one that sets the
        # macro itself is not for this function to judge.
        own = own_macros(unit.argv)
        for name in names - macros.keys():
            macros[name] = DEFAULT_MACROS.get(name, _UNDECIDED)
            if name in own or _is_msvc_command(unit.argv):
                macros[name] = _UNDECIDED
    versions = sorted({flag for flags in openmp for flag in flags})
    split = len({tuple(flags) for flags in openmp}) > 1
    tested = _tested_macros(headers, units) if names or split else frozenset()
    flags: list[str] = []
    apart: list[list[str]] = [[] for _ in units]
    if split and "_OPENMP" in tested:
        apart = [list(flags_of_unit) for flags_of_unit in openmp]
    if all(openmp):
        flags = versions[:1]
        if split and "_OPENMP" in tested:
            _warn(
                "use different OpenMP versions, and a header they read tests "
                f"_OPENMP. The headers are read with {versions[0]}"
            )
    elif any(openmp) and "_OPENMP" in tested:
        _warn(
            "disagree on OpenMP, and a header they read tests _OPENMP. The headers "
            "are read without it"
        )
    for name in sorted(names & tested):
        values = {macros[name] for macros in implied}
        if len(values) == 1:
            flags.append(macro_flag(name, implied[0][name]))
        else:
            _warn(
                f"have options that disagree on {name}, and a header they read "
                "tests it. The headers are read with the parser's default"
            )
            for differing, macros in zip(apart, implied):
                if macros[name] != _UNDECIDED:
                    differing.append(macro_flag(name, macros[name]))
    return flags, apart


def _quoted_paths(unit: CompileUnit) -> list[str]:
    """Search folders that a compile unit keeps in its command only."""
    return build_context_include_dirs_ordered(
        unit.argv,
        base_dir=unit.directory or None,
        expand_user=True,
        prefixes=("-iquote", "-idirafter"),
    )


def _tested_macros(
    headers: Sequence[Path], units: Sequence[CompileUnit]
) -> frozenset[str]:
    """The macros that *headers*, or project headers they include, name."""
    folders = dict.fromkeys(
        Path(u.directory).expanduser() / Path(path).expanduser()
        for u in units
        for path in (*u.include_paths, *u.system_include_paths, *_quoted_paths(u))
    )
    left = list(headers)
    # ``inc/a.h`` can include itself as ``../inc/a.h``: the path grows, the file is one.
    seen = {header.resolve() for header in left}
    found: set[str] = set()
    while left:
        header = left.pop()
        text = _code(header)
        found.update(_TESTED_MACRO.findall(text))
        for name in _INCLUDE.findall(text):
            candidates = (folder / name for folder in (header.parent, *folders))
            included = next((c for c in candidates if c.is_file()), None)
            if included is not None and (file := included.resolve()) not in seen:
                seen.add(file)
                left.append(included)
    return frozenset(found)


def _code(header: Path) -> str:
    """The text of *header* without its comments."""
    try:
        text = header.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return _COMMENT.sub(" ", text)


def _warn(what: str) -> None:
    warnings.warn(
        f"The sources that include the public headers {what}.",
        UserWarning,
        stacklevel=1,
    )
