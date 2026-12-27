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
"""Which layouts of a snapshot rest on a macro that no evidence states.

:attr:`~abicheck.model.snapshot.AbiSnapshot.conditional_fields` names the macros
a record's layout depends on. Debug information, build data or an option of the
parse can answer for one. The macros left are open: the headers were read with
the parser's own setting, and the library can have been built with another.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TypedDict, cast

from .debug_evidence import debug_info_evidence
from .entities import RecordType
from .macro_options import own_macros
from .option_macros import option_macros
from .snapshot import AbiSnapshot

__all__ = [
    "LAYOUT",
    "SCAN",
    "LayoutScan",
    "MeasuredLayout",
    "is_processor_macro",
    "layout_change",
    "layout_keys",
    "layout_scan",
    "measured_layouts",
    "open_macros",
    "other_way_round",
    "plain_layout",
    "setting_of",
    "sources_compared",
    "unit_layouts",
]

#: The registry key for a record's layout as a whole. No field can have this name.
LAYOUT = "<layout>"


#: The registry key for what was looked at. No record can have this name.
SCAN = "<headers>"


class LayoutScan(TypedDict):
    """What the scan of the headers covered."""

    #: Every project header that the given ones include was read.
    complete: bool
    #: Macro to the records whose layout can depend on it, containers included.
    depends: dict[str, list[str]]
    #: Macro to the records found to have the same layout either way.
    same: dict[str, list[str]]
    #: Macro to its setting in the parse and the other one, as options.
    settings: dict[str, list[str]]


class MeasuredLayout(TypedDict):
    """A record's layout under some options, in bits."""

    size: int
    align: int
    #: Offset and size of each member that the compiler answered for.
    fields: dict[str, list[int]]


def layout_change(old: MeasuredLayout, new: MeasuredLayout) -> list[str]:
    """What a client that has *old* finds different. Only members of both count."""
    found = [
        f"{what} {before // 8} -> {after // 8} bytes"
        for what, before, after in (
            ("size", old["size"], new["size"]),
            ("alignment", old["align"], new["align"]),
        )
        if before != after
    ]
    for name, one in sorted(old["fields"].items()):
        two = new["fields"].get(name)
        if two is None:
            continue
        if one[0] != two[0]:
            found.append(f"{name} at byte {one[0] // 8} -> {two[0] // 8}")
        elif len(one) == len(two) == 2 and one[1] != two[1]:
            found.append(f"{name} {one[1] // 8} -> {two[1] // 8} bytes long")
    return found


def layout_scan(snap: AbiSnapshot) -> LayoutScan | None:
    """What was looked at, ``None`` when nobody did: an older release's snapshot."""
    found = snap.conditional_fields.get(SCAN, {}).get(LAYOUT, {}).get("scan")
    return cast("LayoutScan", found) if isinstance(found, Mapping) else None


def layout_keys(snap: AbiSnapshot) -> dict[str, RecordType]:
    """The records of *snap* by the name that the registry has for them.

    That is the record's name, or its qualified one when ``a::S`` and ``b::S``
    are both called ``S``.
    """
    records = snap.declarations.types
    count = Counter(record.name for record in records)
    return {
        record.name
        if count[record.name] == 1
        else record.qualified_name or record.name: record
        for record in records
    }


def _layouts(snap: AbiSnapshot, record: str, key: str) -> dict[str, MeasuredLayout]:
    found = snap.conditional_fields.get(record, {}).get(LAYOUT, {}).get(key)
    return (
        cast("dict[str, MeasuredLayout]", dict(found))
        if isinstance(found, Mapping)
        else {}
    )


def measured_layouts(snap: AbiSnapshot, record: str) -> dict[str, MeasuredLayout]:
    """Macro to the layout *record* has when that macro is the other way round."""
    return _layouts(snap, record, "layouts")


def plain_layout(snap: AbiSnapshot, record: str) -> MeasuredLayout | None:
    """What the compiler answered for *record* under the parse's own options."""
    return _layouts(snap, record, "plain").get("")


def sources_compared(snap: AbiSnapshot) -> bool:
    """Whether the options of the sources were read, and any disagreement kept."""
    return snap.conditional_fields.get(SCAN, {}).get(LAYOUT, {}).get("sources") is True


def unit_layouts(snap: AbiSnapshot, record: str) -> dict[str, MeasuredLayout]:
    """Options to the layout *record* has in the sources built with them.

    Empty unless the sources that include its header disagree on the layout.
    """
    return _layouts(snap, record, "units")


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
    r"__AARCH\w+|__ARME[LB]__|__ARM_(?!FEATURE)\w+|__sun\w*|sun|__SVR4|__svr4__|_AIX\w*|"
    r"__hpux\w*|__HAIKU__|__QNX\w*|__VXWORKS__|__Fuchsia__|__wasm\w*|__CYGWIN32__|__MVS__|"
    r"__OS400__|__DragonFly__|__EDG\w*|__SUNPRO\w*|"
    r"__IBMC\w*|__xl[cC]__|__BORLANDC__|__WATCOMC__|__TURBOC__|__DMC__|__PGI|__NVCOMPILER\w*"
)
#: Macros of an instruction set: ``-march=`` and ``-m<feature>`` answer for them.
_PROCESSOR = re.compile(
    r"__(?:AVX|SSE|SSSE|MMX|3dNOW|FMA|F16C|AES|VAES|PCLMUL|VPCLMUL|SHA|GFNI|BMI|LZCNT|"
    r"POPCNT|AMX|ADX|RTM|RD|CLWB|CLFLUSH|WAITPKG|XSAVE|PRFCHW|MOVBE|MOVDIR|"
    r"ARM_FEATURE|ARM_NEON|GCC_HAVE_SYNC|tune_|CRC32)"
)
#: The same for the name in an option.
_FEATURE = re.compile(
    rf"{_PROCESSOR.pattern}|__general_regs_only|__(?:neon|sve|x87|80387)", re.IGNORECASE
)
#: A macro named after the option that defines it.
_X86_FEATURE = re.compile(
    r"__(AVX2?|AVX512[A-Z0-9]+|SSE3|SSSE3|SSE4_[12]|FMA|F16C|AES|PCLMUL|BMI2?|"
    r"LZCNT|POPCNT|SHA|GFNI|VAES|VPCLMULQDQ|RTM|CLWB|CLFLUSHOPT|WAITPKG)__"
)


def _is_stated(macro: str, args: Sequence[str]) -> bool:
    """Whether the options *args* of the parse decide *macro*.

    ``-DWIDE_ID`` names it. ``-mavx2`` or ``-fno-openmp`` answers for the macros
    that belong to the option, whether it defines them or not.
    """
    if macro in own_macros(args) or macro in option_macros(args):
        return True
    if macro == "_OPENMP":
        return any("openmp" in arg for arg in args)
    return is_processor_macro(macro) and any(map(_chooses_processor, args))


def _chooses_processor(option: str) -> bool:
    """``-mavx2`` and ``-march=haswell`` do, ``-mtune=haswell`` does not."""
    if option.startswith(("-march=", "-mcpu=", "-mfpu=", "/arch:")):
        return True
    feature = re.match(r"-m(?:no-)?([\w-]+)", option)
    return (
        feature is not None
        and _FEATURE.match("__" + feature[1].replace("-", "_")) is not None
    )


def open_macros(snap: AbiSnapshot) -> dict[str, list[str]]:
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
    records = layout_keys(snap).keys()
    found: dict[str, list[str]] = {}
    for record in sorted(records & snap.conditional_fields.keys()):
        entries = snap.conditional_fields[record].values()
        for macro in {m for e in entries for m in str(e.get("guard", "")).split()}:
            if not _is_stated(macro, args) and not _KNOWN_TO_THE_PARSE.fullmatch(macro):
                found.setdefault(macro, []).append(record)
    return found


_INTEGER = re.compile(r"\(?\s*(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\s*\)?")


def setting_of(macro: str, *, defined: bool, default: str | None = None) -> str:
    """What *macro* is in the parse, spelled like :func:`other_way_round`'s answer."""
    number = _INTEGER.fullmatch(default) if default is not None else None
    if number is not None:
        text = number[1]
        base = 16 if text[:2] in ("0x", "0X") else 8 if text[0] == "0" else 10
        try:
            return f"-D{macro}={int(text, base)}"
        except ValueError:  # ``09``
            return ""
    return f"-D{macro}" if defined else f"-U{macro}"


def is_processor_macro(macro: str) -> bool:
    return _PROCESSOR.match(macro) is not None


def other_way_round(
    macro: str, *, defined: bool, default: str | None = None
) -> tuple[str, ...]:
    """Options that turn *macro* over. ``-mavx2`` also defines ``__AVX__``.

    *default* is what the headers define it as when no option does. Without an
    integer there is no telling what the other setting is.
    """
    if default is not None:
        number = _INTEGER.fullmatch(default)
        if number is None:
            return ()
        return (f"-D{macro}={0 if number[1].strip('0xX') else 1}",)
    if defined:
        return (f"-U{macro}",)
    feature = _X86_FEATURE.fullmatch(macro)
    if feature:
        return ("-m" + feature[1].lower().replace("_", "."),)
    return (f"-D{macro}=1",)
