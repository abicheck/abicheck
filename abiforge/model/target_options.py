# SPDX-License-Identifier: Apache-2.0
"""Processor options of the targets that are not x86-64, and SYCL's.

The other option campaigns run on x86-64 alone. Here a cross compiler builds the
library, so no machine or emulator of the target is needed. One build has one
option, or two when the second needs the first.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from abiforge.model.switch_options import Option

__all__ = ["TARGETS", "Target"]


@dataclass(frozen=True)
class Target:
    """A cross compiler, the released command line and the options to add."""

    name: str
    #: The driver, and what it always gets.
    driver: str
    base: tuple[str, ...]
    #: Field of the public record, and the condition that adds it.
    gates: dict[str, str]
    #: Each build's options. The last is the one under test.
    builds: tuple[tuple[Option, ...], ...]
    machine: str
    #: Fields that clang adds when it reads the header for GCC's command line, by
    #: option. CastXML asks GCC for its macros and gets them right.
    clang_adds: dict[str, str] = field(default_factory=dict)
    #: Options that make no shared library here: only the command records them.
    recorded: frozenset[str] = frozenset()


_ARM64_GATES = {
    "sve": "defined(__ARM_FEATURE_SVE)",
    "sve512": "__ARM_FEATURE_SVE_BITS == 512",
    "crc32": "defined(__ARM_FEATURE_CRC32)",
    "aes": "defined(__ARM_FEATURE_AES)",
    "dotprod": "defined(__ARM_FEATURE_DOTPROD)",
    "fp16": "defined(__ARM_FEATURE_FP16_VECTOR_ARITHMETIC)",
    "atomics": "defined(__ARM_FEATURE_ATOMICS)",
    "arch9": "__ARM_ARCH >= 9",
    "bti": "defined(__ARM_FEATURE_BTI_DEFAULT)",
    "aligned": "!defined(__ARM_FEATURE_UNALIGNED)",
}


def _cpu(text: str, *gates: str) -> Option:
    return Option(text, 0, "risk", gates, setting=(text.partition("=")[0], text))


def _plain(text: str, note: str = "note", *gates: str) -> Option:
    return Option(text, 0, note, gates)


_SVE = _cpu("-march=armv8-a+sve", "sve", "fp16")
_ARM64 = (
    (_SVE,),
    (_cpu("-march=armv8-a+crc", "crc32"),),
    (_cpu("-march=armv8-a+crypto", "aes"),),
    (_cpu("-march=armv8.2-a", "crc32", "atomics"),),
    (_cpu("-march=armv8.2-a+dotprod", "crc32", "atomics", "dotprod"),),
    (_cpu("-march=armv8.2-a+fp16", "crc32", "atomics", "fp16"),),
    (_cpu("-march=armv9-a", "arch9", "crc32", "atomics", "dotprod", "fp16", "sve"),),
    (_SVE, _plain("-msve-vector-bits=512", "risk", "sve512")),
    (_plain("-moutline-atomics"),),
    (_plain("-mno-outline-atomics"),),
    (_plain("-mbranch-protection=standard", "note", "bti"),),
    (_plain("-ffixed-x18", "risk"),),
)
_ARM_FPU = "-mfpu=vfpv3-d16"
_ARMV8 = _cpu("-march=armv8-a", "arch8")
_NEON = Option("-mfpu=neon", 0, "risk", ("neon",), released_operand=_ARM_FPU)
_NEON_VFPV4 = Option(
    "-mfpu=neon-vfpv4", 0, "risk", ("neon", "fma"), released_operand=_ARM_FPU
)
_FP64 = _plain("-mfp64", "risk", "fp64")
_NO_FIT = "-fno-sycl-id-queries-fit-in-int"
_LONG_IDS = Option(_NO_FIT, 0, "risk", ("long_ids",), setting=(_NO_FIT, _NO_FIT))
_NEOVERSE = ("crc32", "atomics", "dotprod", "fp16")

TARGETS: tuple[Target, ...] = (
    Target(
        *("aarch64-gcc", "aarch64-linux-gnu-g++", ()),
        gates=_ARM64_GATES,
        builds=(
            *_ARM64,
            (_cpu("-mcpu=neoverse-n1", *_NEOVERSE),),
            (_plain("-mstrict-align"),),
        ),
        machine="AArch64",
        clang_adds={"-mcpu=neoverse-n1": "aes", "-mstrict-align": "aligned"},
    ),
    Target(
        *("aarch64-clang", "clang++", ("--target=aarch64-linux-gnu",)),
        gates=_ARM64_GATES,
        builds=(
            *_ARM64,
            (_cpu("-mcpu=neoverse-n1", *_NEOVERSE, "aes"),),
            (_plain("-mstrict-align", "note", "aligned"),),
        ),
        machine="AArch64",
    ),
    Target(
        *(
            "arm-clang",
            "clang++",
            # Some Clang builds default to NEON even for the generic CPU.
            ("--target=armv7-linux-gnueabihf", "-mcpu=generic", _ARM_FPU),
        ),
        gates={
            "neon": "defined(__ARM_NEON)",
            "fma": "defined(__ARM_FEATURE_FMA)",
            "thumb": "defined(__thumb__)",
            "arch8": "__ARM_ARCH >= 8",
        },
        builds=(
            (_NEON,),
            (_NEON_VFPV4,),
            (_plain("-mthumb", "risk", "thumb"),),
            (_ARMV8,),
            (_ARMV8, _NEON_VFPV4),
        ),
        machine="ARM",
    ),
    Target(
        *("mips32r5-clang", "clang++", ("--target=mips-linux-gnu", "-mips32r5")),
        gates={"fp64": "__mips_fpr == 64", "msa": "defined(__mips_msa)"},
        builds=((_FP64,), (_FP64, _plain("-mmsa", "risk", "msa"))),
        machine="MIPS R3000",
    ),
    Target(
        *("mips32r6-clang", "clang++", ("--target=mips-linux-gnu", "-mips32r6")),
        gates={},
        builds=((_plain("-mcrc", "risk"),),),
        machine="MIPS R3000",
    ),
    Target(
        *("riscv64-clang", "clang++", ("--target=riscv64-linux-gnu",)),
        gates={"vector": "defined(__riscv_vector)", "zba": "defined(__riscv_zba)"},
        builds=(
            (_cpu("-march=rv64gcv", "vector"),),
            (_cpu("-march=rv64gc_zba", "zba"),),
        ),
        machine="RISC-V",
    ),
    Target(
        *("ppc64le-clang", "clang++", ("--target=powerpc64le-linux-gnu",)),
        gates={
            "power9": "defined(_ARCH_PWR9)",
            "power10": "defined(_ARCH_PWR10)",
            "ieee128": "__LDBL_MANT_DIG__ == 113",
        },
        builds=(
            (_cpu("-mcpu=power9", "power9"),),
            (_cpu("-mcpu=power10", "power9", "power10"),),
            (_plain("-mabi=ieeelongdouble", "risk", "ieee128"),),
        ),
        machine="PowerPC64",
    ),
    Target(
        *("sycl", "icpx", ("-fsycl",)),
        gates={
            "long_ids": "!__SYCL_ID_QUERIES_FIT_IN_INT__",
            "openmp": "defined(_OPENMP)",
        },
        builds=(
            (_LONG_IDS,),
            (_plain("-fsycl-link", "risk"),),
            (
                Option("-fiopenmp", 0, "note", ("openmp",), setting=("-fopenmp", "on")),
                _plain("-fopenmp-targets=spir64"),
            ),
        ),
        machine="Advanced Micro Devices X86-64",
        recorded=frozenset({"-fsycl-link", "-fopenmp-targets=spir64"}),
    ),
)
