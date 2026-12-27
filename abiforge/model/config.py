"""Configuration axes of the generated ABI corpus.

A corpus *cell* is ``(operator, seed, Config)``. ``Config`` names every
parameter that can decide an edit's ABI outcome, as explicit axes:

- language standard (``Standard``) and the language features it provides;
- producer toolchain (compiler family + major version) and producer flags
  (``Flags``: -O level, symbol visibility, -m32/-m64, -fshort-enums,
  -fpack-struct, ``_GLIBCXX_USE_CXX11_ABI``, -fabi-version; MSVC renders the
  /O, /Zp and /vd analogues);
- the *consumers* (``Consumer``): the toolchain, standard and flags each
  client program of the execution oracle is compiled with. The producer side
  (standard, producer toolchain, flags, evidence: ``Config.build_id``) builds
  one library pair; every consumer of the tuple is checked against that same
  pair, so a build is compiled once whatever the number of consumers.
  Default: one consumer built like the library;
- platform / object format (``host_platform``);
- the evidence abicheck is given: a level (``EVIDENCE``: binary only, +DWARF,
  +headers) and, at ``headers``, whether the build is ``stripped`` (``{B,H}``,
  the primary configuration) or carries DWARF (``{B,D,H}``). ``evidence_set``
  is the same fact as :class:`EvidenceSet` atoms, the vocabulary of plan §2.

Nothing here probes the host: ``abiforge.run.toolchains`` decides which
configs can be built, and an unbuildable config is *unavailable*, never
passed. Nothing here is ground truth either: operators map a config to their
expectation in ``abiforge.operators``.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

# --- language standards ----------------------------------------------------


@dataclass(frozen=True, order=True)
class Standard:
    lang: str  # "c" or "c++"
    year: int
    name: str = field(compare=False)
    # Driver spellings to try, preferred first (gcc 13 knows c2x, not c23).
    spellings: tuple[str, ...] = field(compare=False, default=())

    @property
    def id(self) -> str:
        return self.name


def _std(lang: str, year: int, name: str, *alts: str) -> Standard:
    return Standard(lang, year, name, (name, *alts))


STANDARDS: tuple[Standard, ...] = (
    _std("c", 1989, "c89"),
    _std("c", 1999, "c99"),
    _std("c", 2011, "c11"),
    _std("c", 2017, "c17"),
    _std("c", 2023, "c23", "c2x"),
    _std("c++", 2011, "c++11"),
    _std("c++", 2014, "c++14"),
    _std("c++", 2017, "c++17"),
    _std("c++", 2020, "c++20", "c++2a"),
    _std("c++", 2023, "c++23", "c++2b"),
    _std("c++", 2026, "c++26", "c++2c"),
)
STANDARD_BY_NAME: dict[str, Standard] = {s.name: s for s in STANDARDS}

# Language features an edit can need -> first standard (per language) that has it.
# Absent language = never available there.
FEATURES: dict[str, dict[str, int]] = {
    "inline": {"c": 1999, "c++": 2011},
    "enum_class": {"c++": 2011},
    "enum_underlying": {"c": 2023, "c++": 2011},
    "deduced_return": {"c++": 2014},
    "noexcept_in_type": {"c++": 2017},
    "concepts": {"c++": 2020},
    "coroutines": {"c++": 2020},
    "no_unique_address": {"c++": 2020},
    "std_string": {"c++": 2011},
    "restrict": {"c": 1999},
    "flexible_array": {"c": 1999},
    "atomic": {"c": 2011},
    "char8_t": {"c++": 2020},
    "bit_int": {"c": 2023},
}


def has_feature(std: Standard, feature: str) -> bool:
    first = FEATURES[feature].get(std.lang)
    return first is not None and std.year >= first


@dataclass(frozen=True)
class StdRange:
    """The standards one language defines a construct or an edit in.

    ``first`` is the standard that introduced it (inclusive), or the lowest one
    abiforge models when it predates them (C++98 is not in ``STANDARDS``, so a
    feature from C++98 starts at ``c++11`` and its ``cite`` names the 1998 text); ``last``, when
    set, the newest standard that still has it (inclusive: a feature removed
    in standard S has ``last`` = the standard before S). ``cite`` sources
    ``first`` and ``end_cite`` sources ``last``: an ISO section or a WG21/WG14
    paper number, as data rather than a comment. The range names one language;
    a construct or edit defined in both languages carries one range per
    language (see :func:`in_standards`).
    """

    lang: str
    first: str
    cite: str
    last: str | None = None
    end_cite: str = ""

    def __post_init__(self) -> None:
        lo = STANDARD_BY_NAME[self.first]
        if lo.lang != self.lang:
            raise ValueError(f"{self.first} is not a {self.lang} standard")
        if not self.cite:
            raise ValueError(f"{self.lang} range from {self.first} needs a citation")
        if self.last is not None:
            hi = STANDARD_BY_NAME[self.last]
            if hi.lang != self.lang or hi.year < lo.year:
                raise ValueError(
                    f"{self.last} is not a {self.lang} standard >= {self.first}"
                )
            if not self.end_cite:
                raise ValueError(f"removal at {self.last} needs a citation")

    def contains(self, std: Standard) -> bool:
        if std.lang != self.lang or std.year < STANDARD_BY_NAME[self.first].year:
            return False
        return self.last is None or std.year <= STANDARD_BY_NAME[self.last].year

    def describe(self) -> str:
        text = f"{self.lang} {self.first}-on (cited: {self.cite})"
        if self.last is not None:
            text += f"; last in {self.last} (cited: {self.end_cite})"
        return text


def in_standards(ranges: tuple[StdRange, ...], std: Standard) -> bool:
    """Whether *std* is in *ranges*, a list of standard ranges.

    An empty tuple means no standard restricts it (every standard of the
    languages the construct is in). Otherwise *std* must lie in a range of its
    own language: a language that no range names is never in, which keeps a
    C++-only edit from being generated under a C standard.
    """
    return not ranges or any(r.contains(std) for r in ranges)


def describe_standards(ranges: tuple[StdRange, ...]) -> str:
    return "; ".join(r.describe() for r in ranges) or "every standard"


# --- toolchains ------------------------------------------------------------

FAMILIES = ("gcc", "clang", "apple-clang", "msvc")


@dataclass(frozen=True, order=True)
class Toolchain:
    family: str
    version: int  # major
    cc: str = field(compare=False)
    cxx: str = field(compare=False)
    # The CPU the compiler builds for (ADR-093 D7). The corpus is x86-64; a
    # toolchain that targets another CPU says so here, so a Config's arch comes
    # from the toolchain it builds with, never from the host.
    arch: str = "x86_64"

    @property
    def id(self) -> str:
        base = f"{self.family}{self.version}"
        return base if self.arch == "x86_64" else f"{base}-{self.arch}"

    def driver(self, lang: str) -> str:
        return self.cxx if lang == "c++" else self.cc

    @property
    def gnu_like(self) -> bool:
        return self.family != "msvc"


# --- flags -----------------------------------------------------------------


@dataclass(frozen=True)
class Flags:
    """ABI-relevant compile flags, spelled per toolchain family by ``render``."""

    opt: str = "O0"  # "O0" | "O2"
    visibility: str = "default"  # "default" | "hidden"
    bits: int = 64  # 64 | 32
    short_enums: bool = False
    pack: int | None = None  # -fpack-struct=N / /ZpN
    cxx11_abi: int | None = None  # _GLIBCXX_USE_CXX11_ABI; None = toolchain default
    abi_version: int | None = None  # gcc -fabi-version=N
    vtordisp: int | None = None  # MSVC /vdN
    stdlib: str | None = None  # "libc++" (clang -stdlib=); None = toolchain default
    # How an executable reaches the library's objects; None = toolchain default.
    # True: through the GOT, in the library. False: a copy in the executable, of
    # the size and alignment it was linked with.
    pic: bool | None = None

    @property
    def id(self) -> str:
        parts = [self.opt]
        if self.visibility != "default":
            parts.append("hid")
        if self.bits != 64:
            parts.append(f"m{self.bits}")
        if self.short_enums:
            parts.append("se")
        if self.pack is not None:
            parts.append(f"p{self.pack}")
        if self.cxx11_abi is not None:
            parts.append(f"cxx11abi{self.cxx11_abi}")
        if self.abi_version is not None:
            parts.append(f"fabi{self.abi_version}")
        if self.vtordisp is not None:
            parts.append(f"vd{self.vtordisp}")
        if self.stdlib is not None:
            parts.append(self.stdlib.replace("+", "x"))
        if self.pic is not None:
            parts.append("pic" if self.pic else "nopic")
        return "+".join(parts)

    def unsupported_reason(self, tc: Toolchain, lang: str) -> str | None:
        """Why this flag set has no spelling for *tc*/*lang*, or None."""
        if self.cxx11_abi is not None and lang != "c++":
            return "_GLIBCXX_USE_CXX11_ABI is a libstdc++ C++ macro"
        if self.cxx11_abi is not None and tc.family in ("msvc", "apple-clang"):
            return f"{tc.family} does not use libstdc++"
        if self.abi_version is not None and tc.family != "gcc":
            return "-fabi-version is a gcc flag"
        if self.vtordisp is not None and tc.family != "msvc":
            return "/vd is an MSVC flag"
        if self.vtordisp is not None and lang != "c++":
            return "/vd affects C++ classes only"
        if self.stdlib is not None and lang != "c++":
            return "-stdlib selects a C++ standard library"
        if self.pic is not None and tc.family not in ("gcc", "clang"):
            return "-fPIC and -no-pie choose how an ELF executable reaches data"
        if self.stdlib is not None and tc.family != "clang":
            return "-stdlib is a clang switch"
        if tc.family == "msvc" and (self.short_enums or self.visibility != "default"):
            return "MSVC has no -fshort-enums / -fvisibility analogue"
        return None

    def render(self, tc: Toolchain, lang: str) -> list[str]:
        if tc.family == "msvc":
            out = ["/Od" if self.opt == "O0" else "/O2"]
            if self.pack is not None:
                out.append(f"/Zp{self.pack}")
            if self.vtordisp is not None:
                out.append(f"/vd{self.vtordisp}")
            return out
        out = [f"-{self.opt}"]
        if self.visibility != "default":
            out.append(f"-fvisibility={self.visibility}")
        if self.bits == 32:
            out.append("-m32")
        if self.short_enums:
            out.append("-fshort-enums")
        if self.pack is not None:
            out.append(f"-fpack-struct={self.pack}")
        if self.cxx11_abi is not None:
            out.append(f"-D_GLIBCXX_USE_CXX11_ABI={self.cxx11_abi}")
        if self.abi_version is not None:
            out.append(f"-fabi-version={self.abi_version}")
        if self.pic is not None:
            out += ["-fPIC"] if self.pic else ["-fno-pic", "-no-pie"]
        if self.stdlib is not None and lang == "c++":
            out.append(f"-stdlib={self.stdlib}")
        return out

    def layout_flags(self, tc: Toolchain, lang: str) -> list[str]:
        """The subset that changes how a *header* lays out types (for castxml)."""
        return [
            f
            for f in self.render(tc, lang)
            if f.startswith(("-m32", "-fshort-enums", "-fpack-struct", "-D_GLIBCXX"))
        ]


#: What an edit's stated outcome can rest on, and which flags take it away.
NEEDS: dict[str, tuple[Callable[[Flags], bool], str]] = {
    "natural_layout": (
        lambda f: f.pack is None,
        "the outcome rests on natural alignment, which -fpack-struct removes",
    ),
    "int_enum": (
        lambda f: not f.short_enums,
        "the outcome rests on an int-sized enum, which -fshort-enums narrows",
    ),
    "wide_long": (
        lambda f: f.bits == 64,
        "the outcome rests on long being wider than int",
    ),
    "int_and_long_differ": (
        lambda f: f.bits == 64,
        "int and long have one representation here, and abicheck grades a retype "
        "between such types as a risk, not as the source break a client shows "
        "(docs/contribute/known-gaps.md, 2026-12-27)",
    ),
    "size_t_is_long": (
        lambda f: f.bits == 64,
        "the outcome rests on size_t being unsigned long",
    ),
    "x86_64_calls": (
        lambda f: f.bits == 64,
        "the outcome rests on the x86-64 calling conventions",
    ),
}


def unmet(needs: Iterable[str], flags: Flags) -> str | None:
    """Why a build with *flags* does not show the outcome that *needs* carry."""
    return next((NEEDS[n][1] for n in needs if not NEEDS[n][0](flags)), None)


# --- evidence and platform -------------------------------------------------

#: The evidence sources, with the atom spellings of the completeness plan §2
#: (and of abicheck's ``EvidenceSource``, which abiforge must not import):
#: ``B`` stripped binary, ``D`` DWARF (PDB on Windows), ``H`` public headers
#: without build flags, ``BD`` build data, ``S`` sources, ``G`` the multi-TU graph.
ATOMS: tuple[str, ...] = ("B", "D", "H", "BD", "S", "G")


@dataclass(frozen=True)
class EvidenceSet:
    """A set of evidence sources. Always contains ``B`` (no header-only targets).

    Sets are compared by inclusion (``<=``), not by a rank: ``{B,D}`` and
    ``{B,H}`` are incomparable, which a ranked string axis cannot express.
    """

    atoms: frozenset[str]

    def __post_init__(self) -> None:
        unknown = self.atoms - set(ATOMS)
        if unknown:
            raise ValueError(f"unknown evidence atoms {sorted(unknown)}")
        if "B" not in self.atoms:
            raise ValueError("an evidence set always contains B")

    @classmethod
    def of(cls, *atoms: str) -> EvidenceSet:
        return cls(frozenset(atoms))

    def __contains__(self, atom: object) -> bool:
        return atom in self.atoms

    def __le__(self, other: EvidenceSet) -> bool:
        return self.atoms <= other.atoms


BINARY = EvidenceSet.of("B")  # L0
DWARF = EvidenceSet.of("B", "D")  # L1
HEADERS = EvidenceSet.of("B", "D", "H")  # what the headers cell builds today
#: The primary configuration (plan §2, L2s): stripped, headers only.
HEADERS_STRIPPED = EvidenceSet.of("B", "H")

#: The level names a :class:`Config` takes, weakest first. A name keeps its
#: meaning in every cell id and predicate; the atoms behind it are
#: :attr:`Config.evidence_set`, and ``stripped`` picks the headers variant.
LEVEL_SET: dict[str, EvidenceSet] = {
    "binary": BINARY,
    "dwarf": DWARF,
    "headers": HEADERS,
}
EVIDENCE: tuple[str, ...] = tuple(LEVEL_SET)
#: The header AST backends the ``headers`` lane can dump with (castxml is the
#: reference; clang and the native gcc plugin, ADR-092, are checked against
#: the same ground truth). Meaningless below ``headers`` evidence.
HEADER_BACKENDS: tuple[str, ...] = ("castxml", "clang", "gcc")


def host_platform() -> tuple[str, str]:
    """(platform, object format) of this host."""
    if sys.platform == "darwin":
        return ("darwin", "macho")
    if sys.platform == "win32":
        return ("win32", "pe")
    return (sys.platform, "elf")


# --- the config ------------------------------------------------------------


@dataclass(frozen=True)
class Consumer:
    """How one client program of the execution oracle is compiled.

    ``None`` fields take the build's value: the producer toolchain, the
    build's standard, the build's flags (minus a gcc-only ``-fabi-version``
    another family has no spelling for). ``Config.consumer_set`` resolves them.
    """

    toolchain: Toolchain | None = None
    std: Standard | None = None
    flags: Flags | None = None


@dataclass(frozen=True)
class ResolvedConsumer:
    """A consumer with every axis concrete, checked against one library build."""

    toolchain: Toolchain
    std: Standard
    flags: Flags

    @property
    def id(self) -> str:
        return f"{self.toolchain.id}-{self.std.id}-{self.flags.id}"


@dataclass(frozen=True)
class Config:
    std: Standard
    producer: Toolchain
    flags: Flags = Flags()
    # Consumers checked against the one library pair; () = one built like it.
    consumers: tuple[Consumer, ...] = ()
    evidence: str = "headers"
    # The primary configuration (plan §2, L2s): headers built without DWARF, so
    # the library is stripped. Meaningful only at ``headers``; elsewhere it is
    # normalized off (two spellings of one build never become two cells).
    stripped: bool = False
    platform: tuple[str, str] = field(default_factory=host_platform)
    # Which backend dumps the headers; ignored below ``headers`` evidence.
    header_backend: str = "castxml"
    # L3 build data on top of ``headers``: abicheck is also given each side's
    # ``compile_commands.json`` (``abicheck dump --build-info``), the record of
    # the exact compile command the harness ran.
    build_data: bool = False
    # L4/L5 source evidence on top of ``headers``: abicheck is also given each
    # side's source tree (``abicheck dump --sources``), the tree the harness
    # wrote and compiled.
    sources: bool = False
    # Dependency resolution on top of any evidence level: abicheck also
    # resolves each side's DT_NEEDED closure (``abicheck dump --follow-deps``)
    # and records which imports a provider in it defines.
    follow_deps: bool = False

    def __post_init__(self) -> None:
        if self.evidence not in LEVEL_SET:
            raise ValueError(f"evidence {self.evidence!r} not in {EVIDENCE}")
        if self.header_backend not in HEADER_BACKENDS:
            raise ValueError(
                f"header_backend {self.header_backend!r} not in {HEADER_BACKENDS}"
            )
        if self.stripped and self.evidence != "headers":
            object.__setattr__(self, "stripped", False)
        if self.evidence != "headers" and self.header_backend != "castxml":
            # No headers are dumped: normalize, so two spellings of one build
            # never become two cells.
            object.__setattr__(self, "header_backend", "castxml")
        if self.build_data and self.evidence != "headers":
            raise ValueError("build_data is L3 evidence on top of headers")
        if self.sources and self.evidence != "headers":
            raise ValueError("sources is L4/L5 evidence on top of headers")

    @property
    def lang(self) -> str:
        return self.std.lang

    def resolve(self, consumer: Consumer) -> ResolvedConsumer:
        tc = consumer.toolchain or self.producer
        if consumer.flags is not None:
            fl = consumer.flags
        elif tc.family != "gcc" and self.flags.abi_version is not None:
            # -fabi-version has no other-family spelling: that consumer uses its default.
            fl = replace(self.flags, abi_version=None)
        else:
            fl = self.flags
        return ResolvedConsumer(tc, consumer.std or self.std, fl)

    @property
    def consumer_set(self) -> tuple[ResolvedConsumer, ...]:
        """Every consumer, resolved, in order, without duplicates."""
        specs = self.consumers or (Consumer(),)
        return tuple(dict.fromkeys(self.resolve(c) for c in specs))

    @property
    def evidence_set(self) -> EvidenceSet:
        """The evidence sources this build is given, as atoms.

        ``build_data`` adds ``BD`` and ``sources`` adds ``S``. ``G`` (the
        multi-TU graph) is not a Config axis yet.
        """
        base = HEADERS_STRIPPED if self.stripped else LEVEL_SET[self.evidence]
        atoms = set(base.atoms)
        if self.build_data:
            atoms.add("BD")
        if self.sources:
            atoms.add("S")
        return EvidenceSet(frozenset(atoms))

    @property
    def objfmt(self) -> str:
        return self.platform[1]

    @property
    def arch(self) -> str:
        """The target CPU: the producer toolchain's, not the host's (ADR-093 D7)."""
        return self.producer.arch

    def has(self, feature: str) -> bool:
        return has_feature(self.std, feature)

    @property
    def build_id(self) -> str:
        """The library pair: everything that decides what is built and dumped.

        abicheck's answer and the operator's expectation depend on this alone;
        consumers only decide what the execution oracle runs.
        """
        return "-".join(
            [self.std.id, self.producer.id, self.flags.id, self.evidence_label]
        )

    @property
    def evidence_label(self) -> str:
        """The evidence level, plus the header backend when it is not castxml.

        castxml stays implicit so every pre-existing cell id is unchanged.
        """
        label = self.evidence
        if self.evidence == "headers":
            if self.stripped:
                label = "headers.stripped"
            if self.header_backend != "castxml":
                label = f"{label}.{self.header_backend}"
        if self.build_data:
            label += "+build"
        if self.sources:
            label += "+src"
        return f"{label}+deps" if self.follow_deps else label

    @property
    def space_evidence(self) -> str:
        """The evidence axis value in the language-space model (always explicit)."""
        if self.evidence == "headers":
            base = "headers.stripped" if self.stripped else "headers"
            return f"{base}.{self.header_backend}"
        return self.evidence

    def consumer_label(self, c: ResolvedConsumer) -> str:
        """*c* relative to the build: ``self``, or the axes that differ."""
        parts = [c.toolchain.id if c.toolchain != self.producer else "self"]
        if c.std != self.std:
            parts.append(f"@{c.std.id}")
        if c.flags != self.resolve(Consumer(toolchain=c.toolchain)).flags:
            parts.append(f"~{c.flags.id}")
        return "".join(parts)

    @property
    def id(self) -> str:
        parts = [self.std.id, self.producer.id, self.flags.id]
        resolved = self.consumer_set
        if resolved != (self.resolve(Consumer()),):
            parts.append("use-" + ",".join(self.consumer_label(c) for c in resolved))
        parts.append(self.evidence_label)
        return "-".join(parts)

    def with_(self, **kw: object) -> Config:
        return replace(self, **kw)  # type: ignore[arg-type]


def default_config(lang: str, producer: Toolchain) -> Config:
    """The base PR's fixed configuration: C17 / C++17, -O0, default visibility, headers."""
    return Config(
        std=STANDARD_BY_NAME["c++17" if lang == "c++" else "c17"], producer=producer
    )
