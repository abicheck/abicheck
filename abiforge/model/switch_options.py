# SPDX-License-Identifier: Apache-2.0
"""Thirteen builds in which each of the popular Linux switches can be seen.

An option acts in up to two places. It can define or remove a macro, which gives
the public record another field, and it can show up as a build option. Many
options fit into one build. Two of them need separate builds only when one hides
the other: both fill the same slot (``-O1`` and ``-Os``), or the macros of one
are among the macros of the other (``-mavx2`` hides ``-mavx``).

The fields are a choice: 36 macros that change with these switches. Compilers
define more. ``-march=nehalem`` also
sets ``__nehalem__``, which ``-mavx`` does not; a header that tests it tells the
two apart in one build. So thirteen is the least for these fields and not for
every possible header. An option with an empty note and no field (``-frtti``) is
a default: only a false finding about it can show up.

``formal/lean/AbiLean/SwitchOptions.lean`` holds the same table and proves that
thirteen builds are necessary and enough.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

__all__ = [
    "BASE",
    "CHAIN",
    "GATES",
    "IMPACT",
    "KINDS",
    "LEFT_OUT",
    "OPTIONS",
    "ROWS",
    "Option",
    "row",
    "shows",
]

ROWS = 13
#: On every command line, the released one included. Ubuntu's GCC defines
#: ``_FORTIFY_SOURCE`` by itself, so the base says that it is off.
BASE = ("-std=c++17", "-O2", "-U_FORTIFY_SOURCE")

#: Field of the public record, and the condition that adds it. A condition is
#: false for :data:`BASE`.
GATES: dict[str, str] = {
    **{
        name: f"defined(__{macro}__)"
        for name, macro in {
            "sse3": "SSE3",
            "ssse3": "SSSE3",
            "sse41": "SSE4_1",
            "sse42": "SSE4_2",
            "avx": "AVX",
            "avx2": "AVX2",
            "fma": "FMA",
            "f16c": "F16C",
            "aes": "AES",
            "pclmul": "PCLMUL",
            "rtm": "RTM",
            "waitpkg": "WAITPKG",
            "clwb": "CLWB",
            "clflushopt": "CLFLUSHOPT",
            "avx512f": "AVX512F",
            "avx512cd": "AVX512CD",
            "avx512bw": "AVX512BW",
            "avx512dq": "AVX512DQ",
            "avx512vl": "AVX512VL",
            "avx512vbmi": "AVX512VBMI",
            "avx512bf16": "AVX512BF16",
            "size": "OPTIMIZE_SIZE",
            "asan": "SANITIZE_ADDRESS",
            "tsan": "SANITIZE_THREAD",
        }.items()
    },
    "unoptimized": "!defined(__OPTIMIZE__)",
    "before14": "__cplusplus < 201402L",
    "before17": "__cplusplus < 201703L",
    "cxx20": "__cplusplus >= 202002L",
    "openmp": "defined(_OPENMP)",
    "reentrant": "defined(_REENTRANT)",
    "freestanding": "!__STDC_HOSTED__",
    "noexcept_": "!defined(__EXCEPTIONS)",
    "nortti": "!defined(__GXX_RTTI)",
    "ndebug": "defined(NDEBUG)",
    "fortify": "defined(_FORTIFY_SOURCE)",
    "assertions": "defined(_GLIBCXX_ASSERTIONS)",
}

#: What a finding about an option is called. An empty note means that the
#: option is a default, or acts through a macro alone, and is not listed.
KINDS = {
    "risk": "ABI_RELEVANT_BUILD_FLAG_CHANGED",
    "note": "BUILD_CONTEXT_CHANGED",
    "sanitizer": "SANITIZER_MODE_CHANGED",
    "lto": "LTO_MODE_CHANGED",
    "rtti": "RTTI_MODE_CHANGED",
    "exceptions": "EXCEPTIONS_MODE_CHANGED",
    "stdlib": "STDLIB_DEBUG_MODE_CHANGED",
}
IMPACT = {
    kind: "COMPATIBLE" if note == "note" else "COMPATIBLE_WITH_RISK"
    for note, kind in KINDS.items()
}


#: Which compilers know an option.
ANY = frozenset({"gcc", "clang", "intel"})
LLVM = frozenset({"clang", "intel"})
INTEL = frozenset({"intel"})
NOT_CLANG = frozenset({"gcc", "intel"})


@dataclass(frozen=True)
class Option:
    """One switch, the row that shows it, and what it does."""

    text: str
    row: int
    note: str = "note"
    #: Fields it adds. GCC leaves out ``fma`` and ``f16c`` for AVX-512.
    gates: tuple[str, ...] = ()
    #: Options with a slot in common replace or exclude each other.
    slot: str = ""
    #: The compilers that know it.
    known: frozenset[str] = ANY
    #: The setting a finding names, when :func:`_setting` cannot tell.
    setting: tuple[str, str] | None = None
    #: An option of the same row that this one cannot stand without.
    needs: str = ""
    #: Exact operand when the target pins this setting in the released build.
    released_operand: str | None = None

    @property
    def slots(self) -> frozenset[str]:
        return frozenset(self.slot.split())

    @property
    def named(self) -> tuple[str, str]:
        return self.setting or _setting(self.text)


def _setting(text: str) -> tuple[str, str]:
    """The key and value under which a checker lists the option *text*."""
    name, joined, value = text.partition("=")
    if name.startswith("-fno-"):
        return f"-f{name.removeprefix('-fno-')}", "off"
    if name.startswith("-f"):
        return name, value if joined else "on"
    return name, text


_SSE42 = ("sse3", "ssse3", "sse41", "sse42")
_AVX2 = (*_SSE42, "avx", "avx2")
_WIDE = (*_AVX2, "fma", "f16c", "avx512f")
_SKYLAKE = (
    *_WIDE,
    *("avx512cd", "avx512bw", "avx512dq", "avx512vl"),
    *("aes", "pclmul", "clwb", "clflushopt"),
)


def _isa(text: str, row: int, *gates: str) -> Option:
    setting = ("-march", text) if text.startswith("-march=") else None
    return Option(text, row, "risk", gates, "march" if setting else "")


def _level(text: str, row: int, *gates: str) -> Option:
    setting = ("optimization", "-O1" if text == "-O" else text)
    return Option(text, row, "note", gates, "level", setting=setting)


def _standard(text: str, row: int, *gates: str) -> Option:
    setting = ("std:CXX", text.partition("=")[2])
    return Option(text, row, "risk", gates, "standard", setting=setting)


def _sanitizer(
    value: str, row: int, slot: str, *gates: str, known: frozenset[str] = ANY
) -> Option:
    """Sanitizers add up, unless both want the shadow memory or the leak check."""
    return Option(
        *(f"-fsanitize={value}", row, "sanitizer", gates, slot, known),
        setting=("sanitizer", value),
    )


def _lto(text: str, row: int, *, known: frozenset[str] = ANY) -> Option:
    return Option(text, row, "lto", (), "lto", known, setting=("lto", "on"))


OPTIONS: tuple[Option, ...] = (
    _isa("-msse", 0),
    _isa("-msse2", 1),
    _isa("-msse3", 0, "sse3"),
    _isa("-mssse3", 1, "sse3", "ssse3"),
    _isa("-msse4.1", 2, "sse3", "ssse3", "sse41"),
    _isa("-msse4.2", 3, *_SSE42),
    _isa("-msse4", 4, *_SSE42),
    _isa("-march=nehalem", 5, *_SSE42),
    _isa("-march=corei7", 6, *_SSE42),
    _isa("-mavx", 7, *_SSE42, "avx"),
    _isa("-mavx2", 8, *_AVX2),
    _isa("-mavx512f", 9, *_WIDE),
    _isa("-mavx512bw", 10, *_WIDE, "avx512bw"),
    _isa("-mavx512vbmi", 11, *_WIDE, "avx512bw", "avx512vbmi"),
    _isa("-march=icelake-server", 12, *_SKYLAKE, "avx512vbmi"),
    _isa("-march=haswell", 9, *_AVX2, "fma", "f16c", "pclmul"),
    _isa("-march=skylake-avx512", 11, *_SKYLAKE),
    _isa("-mavx512cd", 10, *_WIDE, "avx512cd"),
    _isa("-mavx512dq", 10, *_WIDE, "avx512dq"),
    _isa("-mavx512vl", 10, *_WIDE, "avx512vl"),
    _isa("-mavx512bf16", 11, *_WIDE, "avx512bw", "avx512bf16"),
    _isa("-mfma", 8, *_SSE42, "avx", "fma"),
    _isa("-mf16c", 8, *_SSE42, "avx", "f16c"),
    _isa("-maes", 0, "aes"),
    _isa("-mpclmul", 1, "pclmul"),
    _isa("-mrtm", 2, "rtm"),
    _isa("-mwaitpkg", 3, "waitpkg"),
    _isa("-mclwb", 4, "clwb"),
    _isa("-mclflushopt", 5, "clflushopt"),
    _level("-O0", 0, "unoptimized"),
    _level("-O", 1),
    _level("-O1", 2),
    _level("-O3", 3),
    _level("-Os", 4, "size"),
    _level("-Og", 5),
    _level("-Oz", 6, "size"),
    _standard("-std=c++11", 1, "before14", "before17"),
    _standard("-std=c++14", 2, "before17"),
    _standard("-std=c++20", 3, "cxx20"),
    _standard("-std=c++0x", 4, "before14", "before17"),
    _sanitizer("address", 7, "shadow", "asan"),
    _sanitizer("thread", 8, "shadow leaks", "tsan"),
    _sanitizer("undefined", 9, "ubsan"),
    _sanitizer("leak", 10, "leaks"),
    _sanitizer("memory", 11, "shadow leaks", known=LLVM),
    _sanitizer("address,undefined", 12, "shadow ubsan", "asan"),
    _sanitizer("fuzzer-no-link", 6, "", known=LLVM),
    Option("-fsanitize-memory-track-origins", 11, known=LLVM),
    Option("-fno-sanitize-recover=all", 9),
    Option("-static-libasan", 7, known=NOT_CLANG, setting=("-static-libasan", "on")),
    Option(
        *("-static-libsan", 9, "note", (), "libsan", LLVM),
        setting=("-static-libsan", "on"),
    ),
    Option(
        *("-shared-libasan", 12, "note", (), "libsan", LLVM),
        setting=("-static-libsan", "off"),
    ),
    _lto("-flto", 0),
    _lto("-flto=thin", 1, known=LLVM),
    _lto("-flto=full", 2, known=LLVM),
    _lto("-flto=auto", 3),
    Option("-ffat-lto-objects", 0),
    Option("-fprofile-arcs", 4),
    Option("-ftest-coverage", 4),
    Option("-fprofile-instr-generate", 5, known=LLVM),
    Option("-fcoverage-mapping", 5, known=LLVM, needs="-fprofile-instr-generate"),
    Option("-fwrapv", 0, slot="overflow"),
    Option("-ftrapv", 1, slot="overflow"),
    Option("-fno-strict-overflow", 2, slot="overflow"),
    Option("-fstack-protector", 0, slot="canary"),
    Option("-fstack-protector-strong", 1, slot="canary"),
    Option("-fstack-protector-all", 2, slot="canary"),
    Option("-fcf-protection", 3, slot="cet"),
    Option("-fcf-protection=full", 4, slot="cet"),
    Option("-fopenmp", 7, "note", ("openmp", "reentrant"), "openmp"),
    Option(
        *("-fiopenmp", 8, "note", ("openmp",), "openmp", INTEL),
        setting=("-fopenmp", "on"),
    ),
    Option("-fopenmp-simd", 9),
    Option("-qopenmp-simd", 10, known=INTEL, setting=("-fopenmp-simd", "on")),
    Option("-fopenmp-version=51", 7, known=LLVM),
    Option("-fvisibility=hidden", 11, "risk", setting=("-fvisibility", "hidden")),
    Option(
        *("-fvisibility-inlines-hidden", 12, "risk"),
        setting=("-fvisibility-inlines-hidden", "-fvisibility-inlines-hidden"),
    ),
    Option("-fno-exceptions", 5, "exceptions", ("noexcept_",), "exceptions",
           setting=("exceptions:CXX", "off")),
    Option("-fexceptions", 6, "", slot="exceptions"),
    Option("-fno-rtti", 6, "rtti", ("nortti",), "rtti", setting=("rtti:CXX", "off")),
    Option("-frtti", 5, "", slot="rtti"),
    Option("-D_GLIBCXX_ASSERTIONS", 7, "stdlib", ("assertions",),
           setting=("define:_GLIBCXX_ASSERTIONS", "")),
    Option("-D_GLIBCXX_USE_CXX11_ABI=0", 8, "risk",
           setting=("define:_GLIBCXX_USE_CXX11_ABI", "0")),
    Option("-DNDEBUG", 9, "", ("ndebug",)),
    Option("-D_FORTIFY_SOURCE=2", 1, "", ("fortify",), "fortify"),
    Option("-D_FORTIFY_SOURCE=3", 2, "", ("fortify",), "fortify"),
    Option("-pthread", 10, "", ("reentrant",)),
    Option("-ffreestanding", 5, "note", ("freestanding",)),
    Option("-fsized-deallocation", 7, ""),
    Option("-fno-short-enums", 8, ""),
    Option("-fomit-frame-pointer", 0, slot="frame",
           setting=("-fomit-frame-pointer", "-fomit-frame-pointer")),
    Option("-fno-omit-frame-pointer", 1, slot="frame",
           setting=("-fno-omit-frame-pointer", "-fno-omit-frame-pointer")),
    Option("-mno-omit-leaf-frame-pointer", 2),
    Option("-mindirect-branch-register", 3, known=NOT_CLANG),
    Option("-mtune=generic", 0),
    Option("-mprefer-vector-width=512", 12),
    Option("-falign-stack=maintain-16-byte", 3, known=INTEL),
    Option("-ffp-model=precise", 4, known=LLVM),
    Option("-ffp-contract=off", 5),
    Option("-fno-builtin", 6),
    Option("-fno-unwind-tables", 7),
    Option("-fno-asynchronous-unwind-tables", 7),
    Option("-fstack-clash-protection", 8),
    Option("-fno-strict-aliasing", 8),
    Option("-ffunction-sections", 9),
    Option("-fdata-sections", 9),
    Option("-fno-delete-null-pointer-checks", 10),
    Option("-funswitch-loops", 10),
    Option("-finline-functions", 11),
    Option("-finline-limit=100", 11),
    Option("-fno-optimize-sibling-calls", 11),
    Option("-fcheck-new", 12),
    Option("-fno-common", 12),
    Option("-fno-plt", 6),
    Option("-fno-zero-initialized-in-bss", 10),
    Option("-fno-use-cxa-atexit", 6),
    Option("-funroll-loops", 12),
)  # fmt: skip

#: Thirteen options, any two of which hide one another: the reason why fewer
#: builds cannot show them all.
CHAIN = (
    *("-msse3", "-mssse3", "-msse4.1", "-msse4.2", "-msse4", "-march=nehalem"),
    *("-march=corei7", "-mavx", "-mavx2", "-mavx512f", "-mavx512bw"),
    *("-mavx512vbmi", "-march=icelake-server"),
)

#: Popular Linux options without a row, and why.
LEFT_OUT = {
    "-O2": "on every command line of this campaign",
    "-std=c++17": "on every command line of this campaign",
    "-march=native": "names another processor on each machine",
    "-fdefault-integer-8": "an option for Fortran sources",
}


#: Clang 18 answers ``__has_feature(address_sanitizer)`` and defines no macro.
_NO_MACRO = {"clang": {"asan", "tsan"}}


#: Clang before 19 leaves sized deallocation off in every standard, and the name
#: ``clang++`` does not say which version it is.
_NO_DEFAULT = {
    "clang": {"-fsized-deallocation": ("sized_deallocation", "on")},
}


def known_by(compiler: str, options: Iterable[Option]) -> tuple[Option, ...]:
    """Those of *options* that the compiler knows, with the fields it gives them."""
    absent = _NO_MACRO.get(compiler, set())
    stated = _NO_DEFAULT.get(compiler, {})
    known = []
    for o in options:
        if compiler not in o.known:
            continue
        o = replace(o, gates=tuple(g for g in o.gates if g not in absent))
        if o.text in stated:
            o = replace(o, note="risk", setting=stated[o.text])
        known.append(o)
    return tuple(known)


def row(index: int, compiler: str = "intel") -> tuple[Option, ...]:
    """The options of build *index*. Intel's compiler knows them all."""
    return known_by(compiler, (o for o in OPTIONS if o.row == index))


def shows(build: Iterable[Option], option: Option) -> bool:
    """Whether *build* shows what *option* does, in both places."""
    others = [o for o in build if o != option]
    if option not in build or any(option.slots & o.slots for o in others):
        return False
    hidden = {gate for o in others for gate in o.gates}
    return not option.gates or not set(option.gates) <= hidden
