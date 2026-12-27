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
"""Say which layouts rest on a macro that no evidence states.

A stripped library does not tell which processor or feature macros it was built
with. When a public record has a field, or an alignment, that depends on one, a
comparison of headers alone reads the same layout on both sides whatever the
builds did. That is less assurance, not a finding: nothing was observed to change.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..model.debug_evidence import debug_info_evidence
from ..model.macro_options import own_macros
from ..model.option_macros import option_macros
from ..model.snapshot import AbiSnapshot

__all__ = ["guarded_layout_warnings"]

#: Macros that the target, the language or the compiler answers. The header
#: parse is told those, so they are not in doubt.
_KNOWN_TO_THE_PARSE = re.compile(
    r"__cplusplus|__STDC\w*|__OBJC__|__GNUC\w*|__clang\w*|_MSC\w*|__INTEL\w*|"
    r"_?_?WIN(?:32|64|NT)\w*|_WIN\w+|__MINGW\w+|__CYGWIN__|__APPLE\w*|__MACH__|"
    r"_?_?_?linux_?_?|__gnu_linux__|__unix\w*|unix|__\w*BSD\w*__|__ANDROID\w*|"
    r"__ELF__|__x86_64\w*|__amd64\w*|_M_\w+|__i[3-6]86\w*|i386|__aarch64\w*|"
    r"__arm__|__powerpc\w*|__ppc\w*|__s390\w*|__riscv\w*|__mips\w*|__ILP32__|"
    r"_?_LP64_?_?|__SIZEOF_\w+|_*BYTE_ORDER_*|__ORDER_\w+|_*(?:BIG|LITTLE)_ENDIAN\w*|__has_\w+|SWIG\w*|"
    r"DOXYGEN\w*|MS_WINDOWS|__EMSCRIPTEN__|__SEH__|__WORDSIZE|__STRICT_ANSI__|"
    r"__cpp_\w+|__GXX_\w+|__ia64\w*|__sparc\w*|__loongarch\w*|__PPC\w*|_ARCH_\w+|"
    r"__AARCH\w+|__ARME[LB]__|__ARM_(?!FEATURE)\w+"
)
#: Macros of an instruction set: ``-march=`` and ``-m<feature>`` answer for them.
_PROCESSOR = re.compile(
    r"__(?:AVX|SSE|SSSE|MMX|3dNOW|FMA|F16C|AES|VAES|PCLMUL|VPCLMUL|SHA|GFNI|BMI|LZCNT|"
    r"POPCNT|AMX|ADX|RTM|RD|CLWB|CLFLUSH|WAITPKG|XSAVE|PRFCHW|MOVBE|MOVDIR|"
    r"ARM_FEATURE|ARM_NEON|GCC_HAVE_SYNC|tune_|CRC32)"
)
_SHOWN = 5


def _is_stated(macro: str, args: Sequence[str]) -> bool:
    """Whether the options *args* of the parse decide *macro*.

    ``-DWIDE_ID`` names it. ``-mavx2`` or ``-fno-openmp`` answers for the macros
    that belong to the option, whether it defines them or not.
    """
    if macro in own_macros(args) or macro in option_macros(args):
        return True
    if macro == "_OPENMP":
        return any("openmp" in arg for arg in args)
    return _PROCESSOR.match(macro) is not None and any(
        arg.startswith(("-m", "/arch:")) for arg in args
    )


def _open_macros(snap: AbiSnapshot) -> dict[str, list[str]]:
    """Macro to the records whose layout depends on it, when nothing states it."""
    if (
        not snap.conditional_fields
        or not snap.from_headers
        or snap.parsed_with_build_context
        or snap.build_context_defines
        or debug_info_evidence(snap).any
    ):
        return {}
    args = snap.ast_compile_args
    records = {record.name for record in snap.declarations.types}
    found: dict[str, list[str]] = {}
    for record in sorted(records & snap.conditional_fields.keys()):
        entries = snap.conditional_fields[record].values()
        for macro in {m for e in entries for m in str(e.get("guard", "")).split()}:
            if not _is_stated(macro, args) and not _KNOWN_TO_THE_PARSE.fullmatch(macro):
                found.setdefault(macro, []).append(record)
    return found


def _listed(names: list[str]) -> str:
    more = len(names) - _SHOWN
    shown = ", ".join(names[:_SHOWN])
    return f"{shown} and {more} more" if more > 0 else shown


def guarded_layout_warnings(old: AbiSnapshot | None, new: AbiSnapshot) -> list[str]:
    """One line per side whose record layouts rest on an unstated macro."""
    lines = []
    for side, snap in (("old", old), ("new", new)):
        macros = _open_macros(snap) if snap is not None else {}
        if not macros:
            continue
        records = sorted({record for names in macros.values() for record in names})
        lines.append(
            f"{side} side: the layout of {_listed(records)} depends on "
            f"{_listed(sorted(macros))}, and no build data says whether the library "
            "was built with it. The headers were read with the parser's own "
            "setting, so a layout change behind it is not seen. Pass --build-info "
            "with compile_commands.json, or the macro as a compiler option."
        )
    return lines
