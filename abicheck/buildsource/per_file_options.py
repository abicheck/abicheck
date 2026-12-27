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
import warnings
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from .._compiler_options import replays_into_parse
from ..model.intel_options import openmp_parse_flags
from .adapters.adapter_shared import _is_msvc_command
from .build_evidence import CompileUnit
from .codegen_options import is_codegen_only_key

__all__ = ["settle_per_file_options"]

#: Options that choose the processor or one of its features. ``-m32`` and the
#: ``-mabi=`` family choose an ABI and are not here.
_PROCESSOR = re.compile(
    r"-march=|/arch:|-mcpu=|-m(?:no-)?(?:s?sse|avx|amx|fma|f16c|bmi|lzcnt|popcnt|aes|"
    r"vaes|pclmul|vpclmul|sha|gfni|adx|movbe|rdrnd|rdseed|prfchw|xsave|clflushopt|clwb)"
)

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
_OPENMP_MACRO = re.compile(r"\b_OPENMP\b")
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
    """The processor *flags* choose, the same for every order with one meaning.

    The last ``-march=`` and the last word on each feature count.
    """
    chosen: dict[str, str] = {}
    for flag in flags:
        name = flag.partition("=")[0] if "=" in flag else flag
        name = "/arch" if flag.startswith("/arch:") else name
        chosen[name.replace("-mno-", "-m", 1)] = flag
    return tuple(sorted(chosen.values()))


def _with_flags(unit: CompileUnit, flags: list[str]) -> CompileUnit:
    return replace(unit, abi_relevant_flags=flags)


def _settle_processor(
    units: list[CompileUnit], headers: Sequence[Path]
) -> list[CompileUnit]:
    spelled = [[f for f in u.abi_relevant_flags if _is_processor(f)] for u in units]
    if all(flags == spelled[0] for flags in spelled):
        return units
    chosen = {_processor(flags) for flags in spelled}
    rest = [[f for f in u.abi_relevant_flags if not _is_processor(f)] for u in units]
    if len(chosen) == 1:
        # One processor in several spellings.
        return [_with_flags(u, [*r, *spelled[0]]) for u, r in zip(units, rest)]
    arm = any(_ARM_OPTION.match(f) for flags in spelled for f in flags)
    macro = _ARM_MACRO if arm else _X86_MACRO
    if any(macro.search(_code(h)) for h in headers):
        return units
    named = ", ".join(sorted(" ".join(v) or "(none)" for v in chosen))
    _warn(
        f"are compiled for different processors: {named}. The headers are read "
        "without these options, so a type that depends on a processor macro "
        "through another header is compared in its default layout"
    )
    return [_with_flags(u, r) for u, r in zip(units, rest)]


def settle_per_file_options(
    units: Sequence[CompileUnit], headers: Sequence[Path]
) -> tuple[list[CompileUnit], list[str]]:
    """*units* less the per-file options they disagree on, and the OpenMP macro.

    With processors that differ, the headers are read for none of them: that is
    what a consumer compiled without such an option sees, and it does not depend
    on how many kernels there are. A header that tests a processor macro itself
    has several layouts and keeps the disagreement, which the caller refuses to
    guess at. OpenMP is on only when it is on everywhere.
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
    if settled:
        settled = _settle_processor(settled, headers)
    openmp = [openmp_parse_flags(u.argv, msvc=_is_msvc_command(u.argv)) for u in units]
    if all(openmp):
        return settled, openmp[0] if openmp else []
    if any(openmp) and _reaches_openmp(headers, units):
        _warn(
            "disagree on OpenMP, and a header they read tests _OPENMP. The headers "
            "are read without it"
        )
    return settled, []


def _reaches_openmp(headers: Sequence[Path], units: Sequence[CompileUnit]) -> bool:
    """Whether *headers*, or a project header they include, test ``_OPENMP``."""
    folders = list(
        dict.fromkeys(
            Path(u.directory).expanduser() / Path(path).expanduser()
            for u in units
            for path in u.include_paths
        )
    )
    left = list(headers)
    seen = set(left)
    while left:
        header = left.pop()
        text = _code(header)
        if _OPENMP_MACRO.search(text):
            return True
        for name in _INCLUDE.findall(text):
            candidates = (folder / name for folder in (header.parent, *folders))
            found = next((c for c in candidates if c.is_file()), None)
            if found is not None and found not in seen:
                seen.add(found)
                left.append(found)
    return False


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
