# SPDX-License-Identifier: Apache-2.0
"""The smallest set of builds that shows how a checker reads common options.

One build takes one value from each of five option families. The public header
is the same file in every build. It reads three facts from the command line:
the instruction set level, one feature macro and whether OpenMP is on. This
module predicts the record layout of any build, lists the builds to run, and
states what each option means for the ABI. It asks no compiler and no checker.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import product

#: Value name -> tokens as written on the command line, in domain order.
FAMILIES: dict[str, dict[str, str]] = {
    "isa": {
        "none": "",
        "ax512": "-axCORE-AVX512",
        "xsse42": "-xSSE4.2",
        "x512_then_base": "-xCORE-AVX512 -march=x86-64",
        "march_avx2": "-march=haswell",
        "x_avx2": "-xCORE-AVX2",
        "x512_no_f": "-xCORE-AVX512 -mno-avx512f",
        "march512_then_x2": "-march=skylake-avx512 -xCORE-AVX2",
        "march_512": "-march=skylake-avx512",
        "x_512": "-xCORE-AVX512",
        "mavx512f": "-mavx512f",
        "march2_then_x512": "-march=haswell -xCORE-AVX512",
    },
    "feature": {"off": "", "on": "-DWIDE_ID"},
    "openmp": {
        "none": "",
        "q": "-qopenmp",
        "f": "-fopenmp",
        "q_cancelled": "-qopenmp -qno-openmp",
        "q_then_fno": "-qopenmp -fno-openmp",
    },
    "codegen": {
        "none": "",
        "tune": "-mtune=haswell",
        "frame": "-fno-omit-frame-pointer",
        "fp_precise": "-fp-model=precise",
        "zmm": "-qopt-zmm-usage=high",
        "vector_width": "-mprefer-vector-width=256",
        "no_interpose": "-fno-semantic-interposition",
        "no_plt": "-fno-plt",
        "unroll": "-funroll-loops",
    },
    "link": {
        "none": "",
        "static_stdcxx": "-static-libstdc++",
        "static_gcc": "-static-libgcc",
        "static_intel": "-static-intel",
        "exclude_libs": "-Wl,--exclude-libs,ALL",
        "symbolic_functions": "-Wl,-Bsymbolic-functions",
        "symbolic": "-Wl,-Bsymbolic",
        "gc_sections": "-Wl,--gc-sections",
        "now": "-Wl,-z,now",
    },
}
LEVELS = ("L0", "L2", "L512")

# The highest header gate each processor name turns on.
_CPU_LEVEL = {
    "x86-64": 0,
    "SSE4.2": 0,
    "haswell": 1,
    "CORE-AVX2": 1,
    "skylake-avx512": 2,
    "CORE-AVX512": 2,
}
_ALIGNMENT = (8, 32, 64)


@dataclass(frozen=True)
class Layout:
    """``Packet`` as the compiler lays it out. -1 marks an absent field."""

    size: int
    align: int
    wide_at: int
    lock_at: int
    tail_at: int


@dataclass(frozen=True)
class Build:
    isa: str = "none"
    feature: str = "off"
    openmp: str = "none"
    codegen: str = "none"
    link: str = "none"

    @property
    def values(self) -> dict[str, str]:
        return {family: getattr(self, family) for family in FAMILIES}

    @property
    def tokens(self) -> tuple[str, ...]:
        return tuple(
            token
            for family, value in self.values.items()
            for token in FAMILIES[family][value].split()
        )

    @property
    def name(self) -> str:
        return "-".join(self.values.values())

    @property
    def level(self) -> int:
        return isa_level(self.tokens)

    @property
    def omp_on(self) -> bool:
        return openmp_on(self.tokens)

    @property
    def key(self) -> tuple[int, bool, bool]:
        """What the header sees. The other options never reach it."""
        return self.level, "-DWIDE_ID" in self.tokens, self.omp_on

    @property
    def layout(self) -> Layout:
        return layout(*self.key)


def isa_level(tokens: tuple[str, ...]) -> int:
    """Read a command line left to right and return its header gate.

    ``-march`` and ``-x`` set one processor, and the last one wins. ``-m`` and
    ``-mno-`` then adjust it wherever they stand. ``-ax`` adds a second code
    path and leaves the macros alone.
    """
    cpu, avx512f = "x86-64", None
    for token in tokens:
        if token.startswith("-march="):
            cpu = token.removeprefix("-march=")
        elif token.startswith("-x"):
            cpu = token.removeprefix("-x")
        elif token in ("-mavx512f", "-mno-avx512f"):
            avx512f = token == "-mavx512f"
    level = _CPU_LEVEL[cpu]
    if avx512f is None:
        return level
    return 2 if avx512f else min(level, 1)


def openmp_on(tokens: tuple[str, ...]) -> bool:
    """``-q`` and ``-f`` are two switches. OpenMP is on while either is on."""
    state = {"q": False, "f": False}
    for token in tokens:
        for switch in state:
            if token in (f"-{switch}openmp", f"-{switch}no-openmp"):
                state[switch] = token == f"-{switch}openmp"
    return any(state.values())


def _up(offset: int, align: int) -> int:
    return -(-offset // align) * align


def layout(level: int, wide: bool, openmp: bool) -> Layout:
    """Lay out ``Packet`` by the Itanium C++ ABI rules for a plain record."""
    align = _ALIGNMENT[level]
    end = align + 8  # lead, then the aligned lane[8]
    wide_at = lock_at = -1
    if wide:
        wide_at = _up(end, 8)
        end = wide_at + 8
    if openmp:
        lock_at = end
        end += 80
    tail_at = _up(end, 4)
    return Layout(_up(tail_at + 4, align), align, wide_at, lock_at, tail_at)


BASELINE = Build()


def domain() -> Iterator[Build]:
    """All 9720 builds."""
    return (Build(*values) for values in product(*FAMILIES.values()))


def header_domain() -> Iterator[Build]:
    """The 120 builds that differ in an option the header can see."""
    seen = (FAMILIES[f] for f in ("isa", "feature", "openmp"))
    return (Build(*values) for values in product(*seen))


def schedule() -> tuple[Build, ...]:
    """Twelve builds that hold every layout and every value of every family."""
    off, on = ("none", "q_cancelled"), ("q", "f", "q_then_fno")
    codegen, link = tuple(FAMILIES["codegen"]), tuple(FAMILIES["link"])
    rows = []
    for index, isa in enumerate(FAMILIES["isa"]):
        openmp = on if index % 2 else off
        rows.append(
            Build(
                isa,
                "on" if index % 4 >= 2 else "off",
                openmp[index // 2 % len(openmp)],
                codegen[index if index < 9 else index - 8],
                link[(index + 1) % 9 if index < 9 else index - 5],
            )
        )
    return tuple(rows)


@dataclass(frozen=True)
class Note:
    """The build finding one option value must leave.

    The finding must carry one of ``marks`` in its symbol or in the value of the
    build that has the option, and no value for the released build. So a note
    about one family never pays for another, and a swapped note is wrong. A mark
    matches whole words: a width of 2560 is not 256.
    """

    kind: str
    symbol: str
    marks: tuple[str, ...]


RISK, NOTE = "ABI_RELEVANT_BUILD_FLAG_CHANGED", "BUILD_CONTEXT_CHANGED"
IMPACT = {RISK: "COMPATIBLE_WITH_RISK", NOTE: "COMPATIBLE"}


def _build(kind: str, *marks: str) -> Note:
    return Note(kind, "build-option:", marks)


def _link(kind: str, *marks: str) -> Note:
    return Note(kind, "link-option:", marks)


# A checker may print Intel's processor name or the GNU name of the same one.
_AVX512, _AVX2 = ("core-avx512", "skylake-avx512"), ("core-avx2", "haswell")

# What each value means for the ABI. This is not a record of checker output.
# * A new processor is a risk: vector types may pass in other registers, and
#   an old machine may not run the library.
# * -ax, OpenMP and the code generation switches name a cause. A break they
#   lead to shows up in the layout, which is judged apart.
# * A project's own macro needs no note. The declaration it changes is the
#   evidence, and most -D macros change none.
# * -Bsymbolic and -Bsymbolic-functions stop a program from replacing the
#   library's own calls. The other link options keep that contract.
# * An explicit -march=x86-64 is a risk like any other. Compilers are configured
#   with different defaults, and a command does not show the default.
# None: no option finding is due, and any is wrong.
EXPECTED: dict[str, dict[str, Note | None]] = {
    "isa": {
        "ax512": _build(NOTE, *_AVX512),
        "xsse42": _build(RISK, "sse4.2", "corei7", "nehalem"),
        "x512_then_base": _build(RISK, "x86-64"),
        "march_avx2": _build(RISK, "haswell"),
        "x_avx2": _build(RISK, *_AVX2),
        "x512_no_f": _build(RISK, *_AVX512, "-mno-avx512f"),
        "march512_then_x2": _build(RISK, *_AVX2),
        "march_512": _build(RISK, "skylake-avx512"),
        "x_512": _build(RISK, *_AVX512),
        "mavx512f": _build(RISK, "-mavx512f"),
        "march2_then_x512": _build(RISK, *_AVX512),
    },
    "feature": {"on": None},
    "openmp": {
        "q": _build(NOTE, "-fopenmp on", "-qopenmp on"),
        "f": _build(NOTE, "-fopenmp on", "-qopenmp on"),
        "q_cancelled": None,
        "q_then_fno": _build(NOTE, "-fopenmp on", "-qopenmp on"),
    },
    "codegen": {
        "tune": _build(NOTE, "-mtune -mtune=haswell"),
        "frame": _build(NOTE, "-fno-omit-frame-pointer -fno-omit-frame-pointer"),
        "fp_precise": _build(NOTE, "-fp-model precise"),
        "zmm": _build(NOTE, "-qopt-zmm-usage high"),
        "vector_width": _build(NOTE, "-mprefer-vector-width -mprefer-vector-width=256"),
        "no_interpose": _build(NOTE, "-fsemantic-interposition off"),
        "no_plt": _build(NOTE, "-fplt off"),
        "unroll": _build(NOTE, "-funroll-loops on"),
    },
    "link": {
        "static_stdcxx": _link(NOTE, "-static-libstdc++ on"),
        "static_gcc": _link(NOTE, "-static-libgcc on"),
        "static_intel": _link(NOTE, "-static-intel on"),
        "exclude_libs": _link(NOTE, "--exclude-libs all"),
        "symbolic_functions": _link(RISK, "-bsymbolic functions"),
        "symbolic": _link(RISK, "-bsymbolic all"),
        "gc_sections": _link(NOTE, "--gc-sections on"),
        "now": _link(NOTE, "-z now on"),
    },
}


def notes(build: Build) -> dict[str, Note]:
    """The build finding each changed family must leave, by family."""
    found = ((f, EXPECTED[f].get(v)) for f, v in build.values.items())
    return {family: note for family, note in found if note is not None}


def breaks(build: Build) -> bool:
    """Whether a client of the released build reads ``Packet`` wrongly."""
    return build.layout != BASELINE.layout
