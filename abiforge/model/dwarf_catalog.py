# SPDX-License-Identifier: Apache-2.0
"""The DWARF source catalog: what DWARF must show, whatever wrote it.

Three finite axes define the claim:

* **constructs** (:data:`CONSTRUCTS`): one C or C++ construct a debugging
  information entry can describe, as an old/new pair of a single translation
  unit. Each :class:`Claim` names an entity and the finding kinds that state
  the edit. Every type-swap keeps the linker symbols, so the fact is visible in
  DWARF and in no weaker evidence. A claim comes from the language and the
  platform ABI, never from a checker's answer.
* **encodings** (:data:`ENCODINGS`): how the same facts are written -- DWARF
  version, offset width, compression, type units, split units, packages, a
  supplementary file, LTO partitions, optimization, strictness. An encoding is
  *lossless* (the edit must be reported exactly as under the reference
  encoding) or *reduced* (the producer omits the facts, so a checker must say
  that it could not establish them and may not claim a clean result).
* **producers**: every installed GCC and Clang (``abiforge.run.toolchains``).

A construct a producer rejects is *unsupported* for it, established by
compiling the construct alone, never assumed from a version number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PREFIX = "dwc_"

#: A same-size swap is one fact on every carrier: the bits are read differently.
SAME_SIZE = frozenset({"ABI_EQUIVALENT_TYPE_CHANGED"})

PARAMS = SAME_SIZE | frozenset(
    {
        "FUNC_PARAMS_CHANGED",
        "PARAM_POINTER_LEVEL_CHANGED",
        "PARAM_POINTEE_QUALIFIER_ADDED",
        "PARAM_POINTEE_QUALIFIER_CHANGED",
    }
)
RETURN = SAME_SIZE | frozenset(
    {
        "FUNC_RETURN_CHANGED",
        "RETURN_POINTER_LEVEL_CHANGED",
        "FUNC_RETURN_POINTEE_QUALIFIER_ADDED",
        "FUNC_RETURN_POINTEE_QUALIFIER_CHANGED",
        "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED",
    }
)
FIELD = SAME_SIZE | frozenset(
    {
        "TYPE_FIELD_TYPE_CHANGED",
        "STRUCT_FIELD_TYPE_CHANGED",
        "UNION_FIELD_TYPE_CHANGED",
        "BIT_INT_WIDTH_CHANGED",
        "ATOMIC_QUALIFIER_CHANGED",
        "FIELD_POINTEE_QUALIFIER_CHANGED",
    }
)
VARIABLE = SAME_SIZE | frozenset({"VAR_TYPE_CHANGED"})
OFFSET = frozenset({"TYPE_FIELD_OFFSET_CHANGED", "STRUCT_FIELD_OFFSET_CHANGED"})
SIZE = frozenset({"TYPE_SIZE_CHANGED", "STRUCT_SIZE_CHANGED"})


@dataclass(frozen=True)
class Claim:
    """An edit fact: some finding about *entity* has a kind in *kinds*.

    ``a|b`` names two entities that state the same fact: a function and the
    typedef its return type is spelled with.
    """

    entity: str
    kinds: frozenset[str]


@dataclass(frozen=True)
class Construct:
    """One language construct, edited in place.

    ``$`` in the sources is the construct's own identifier prefix, so every
    finding is attributable to the construct that caused it. An empty
    ``claims`` marks a *neutral* pair: the construct is present on both sides
    unchanged in ABI and must yield no finding.
    """

    name: str
    lang: str
    old: str
    new: str
    claims: tuple[Claim, ...]
    std: str = ""
    #: Who writes no DWARF for this fact, with the reason: a producer family,
    #: a producer, ``dwarf<N`` for every producer below that DWARF version, an
    #: encoding's name, a library format, or ``family/`` or ``producer/`` before
    #: any of the last three.
    silent: tuple[tuple[str, str], ...] = ()
    #: Kinds that state the edit once, at the type every claimed entity names.
    at_type: frozenset[str] = frozenset()
    #: Switches of the construct's own unit, before and after the edit.
    switches: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())

    def flags(self, side: str) -> tuple[str, ...]:
        return self.switches[side != "old"]

    def silence(self, producer: str, encoding: Encoding) -> str:
        """Why *producer* under *encoding* cannot show the edit; empty: it can."""
        family = re.match(r"(?:apple-)?([a-z]+)", producer)[1]  # type: ignore[index]
        for who, why in self.silent:
            only, _, scope = who.rpartition("/")
            if only and only not in (family, producer):
                continue
            below = scope.removeprefix("dwarf<")
            if scope in (family, producer, encoding.name, encoding.image) or (
                below != scope and encoding.version < int(below)
            ):
                return why
        return ""

    @property
    def prefix(self) -> str:
        return f"{PREFIX}{self.name}_"

    def source(self, side: str) -> str:
        text = self.old if side == "old" else self.new
        return text.replace("$", self.prefix) + "\n"

    def standard(self) -> str:
        return self.std or ("c11" if self.lang == "c" else "c++17")


@dataclass(frozen=True)
class Encoding:
    """How a producer writes the facts: compile and link flags plus a tool step."""

    name: str
    flags: tuple[str, ...]
    #: Producer families the flags exist in.
    families: tuple[str, ...] = ("gcc", "clang")
    link: tuple[str, ...] = ()
    #: Post-link step of ``run.dwarf_catalog``: ``dwp``, ``llvm-dwp``, ``dwz``,
    #: ``dwz-multifile``, ``dwz-sup``, ``debuglink``.
    post: str = ""
    #: The producer also describes types nothing in the library uses.
    writes_unused: bool = False
    #: The producer leaves facts out: findings are not required, disclosure is.
    reduced: bool = False
    #: Producers whose spelling of the encoding is reduced; an optimizer, which
    #: also writes types only code uses.
    reduced_by: tuple[str, ...] = ()
    #: The encoding of the same target whose findings this one must repeat.
    reference: str = "dwarf5"
    #: Flags choosing the target, which decide what compiles at all.
    target: tuple[str, ...] = ()
    #: The library's format: ``elf``, ``pe`` or ``macho``.
    image: str = "elf"

    @property
    def version(self) -> int:
        """The DWARF version asked for (a producer's default is 5)."""
        asked = [f for f in self.flags if re.fullmatch(r"-gdwarf-\d", f)]
        return int(asked[0][-1]) if asked else 5

    @property
    def codegen(self) -> bool:
        """The flags also change the code and the exports, not only DWARF."""
        return bool({"-O2", "-Os", "-flto"} & set(self.flags))


def _per_version(*versions: int) -> tuple[Encoding, ...]:
    return tuple(Encoding(f"dwarf{v}", (f"-gdwarf-{v}",)) for v in versions)


def _per_image() -> tuple[Encoding, ...]:
    """DWARF outside ELF: embedded in a MinGW DLL, or in a Mach-O dSYM."""
    mingw = "--target=x86_64-w64-mingw32"
    # Clang before 11 knows no later macOS than 10.15.
    found = []
    for name, image, families, target, versions in (
        ("mingw", "pe", ("gcc",), (), (2, 3, 4, 5)),
        ("mingw-clang", "pe", ("clang",), (mingw,), (4, 5)),
        (
            "dsym-arm64",
            "macho",
            ("clang", "apple-clang"),
            ("--target=arm64-apple-macos10.15",),
            (4, 5),
        ),
        (
            "dsym-x64",
            "macho",
            ("clang", "apple-clang"),
            ("--target=x86_64-apple-macos10.15",),
            (4, 5),
        ),
    ):
        found += [
            Encoding(
                f"{name}{version}",
                (*target, f"-gdwarf-{version}"),
                families,
                reference=f"{name}5",
                target=target,
                image=image,
            )
            for version in versions
        ]
        found.append(
            Encoding(
                f"{name}-g1",
                (*target, "-gdwarf-5", "-g1"),
                families,
                reduced=True,
                reference=f"{name}5",
                target=target,
                image=image,
            )
        )
    return tuple(found)


ENCODINGS: tuple[Encoding, ...] = (
    *_per_version(2, 3, 4, 5),
    Encoding("dwarf4-64", ("-gdwarf-4", "-gdwarf64")),
    Encoding("dwarf5-64", ("-gdwarf-5", "-gdwarf64")),
    Encoding("strict2", ("-gdwarf-2", "-gstrict-dwarf")),
    Encoding("strict4", ("-gdwarf-4", "-gstrict-dwarf")),
    Encoding("strict5", ("-gdwarf-5", "-gstrict-dwarf")),
    Encoding("g3", ("-gdwarf-5", "-g3")),
    Encoding("o2", ("-gdwarf-5", "-O2")),
    Encoding("os", ("-gdwarf-5", "-Os")),
    Encoding("zlib", ("-gdwarf-5", "-gz=zlib"), link=("-gz=zlib",)),
    Encoding("zstd", ("-gdwarf-5", "-gz=zstd"), link=("-gz=zstd",)),
    # The same compression for a compiler that has no switch for it.
    Encoding("zstd-objcopy", ("-gdwarf-5",), post="zstd"),
    Encoding("types4", ("-gdwarf-4", "-fdebug-types-section")),
    Encoding("types5", ("-gdwarf-5", "-fdebug-types-section")),
    Encoding("split4", ("-gdwarf-4", "-gsplit-dwarf")),
    Encoding("split5", ("-gdwarf-5", "-gsplit-dwarf")),
    Encoding("split5-64", ("-gdwarf-5", "-gdwarf64", "-gsplit-dwarf"), ("gcc",)),
    Encoding("split4-types", ("-gdwarf-4", "-gsplit-dwarf", "-fdebug-types-section")),
    Encoding("split5-types", ("-gdwarf-5", "-gsplit-dwarf", "-fdebug-types-section")),
    Encoding("dwp4", ("-gdwarf-4", "-gsplit-dwarf"), post="dwp"),
    # GNU dwp has no DWARF 5 package, and llvm-dwp does not finish on GCC's units.
    Encoding("llvm-dwp4", ("-gdwarf-4", "-gsplit-dwarf"), ("clang",), post="llvm-dwp"),
    Encoding("llvm-dwp5", ("-gdwarf-5", "-gsplit-dwarf"), ("clang",), post="llvm-dwp"),
    Encoding(
        "llvm-dwp5-types",
        ("-gdwarf-5", "-gsplit-dwarf", "-fdebug-types-section"),
        ("clang",),
        post="llvm-dwp",
    ),
    Encoding("dwz4", ("-gdwarf-4",), post="dwz"),
    Encoding("dwz5", ("-gdwarf-5",), post="dwz"),
    Encoding("dwz5-multi", ("-gdwarf-5",), post="dwz-multifile"),
    # The standard's own supplementary file: .debug_sup and DW_FORM_*_sup.
    Encoding("dwz5-sup", ("-gdwarf-5",), post="dwz-sup"),
    # GCC before 8 writes LTO's DWARF at link time, by the link's own switches,
    # from types without bases, template arguments, _Atomic and ``...``.
    Encoding(
        "lto",
        ("-gdwarf-5", "-flto", "-O2"),
        ("gcc",),
        link=("-gdwarf-5", "-flto", "-fPIC"),
        reduced_by=tuple(f"gcc{n}" for n in range(4, 8)),
    ),
    # Clang writes LTO's DWARF at link time, in one unit or, thin, in many.
    *(
        Encoding(
            name,
            ("-gdwarf-5", switch, "-O2"),
            ("clang",),
            link=(switch, "-fuse-ld=gold"),
        )
        for name, switch in (("clang-lto", "-flto"), ("clang-thinlto", "-flto=thin"))
    ),
    Encoding("debuglink", ("-gdwarf-5",), post="debuglink"),
    Encoding(
        "unused-types",
        ("-gdwarf-5", "-fno-eliminate-unused-debug-types"),
        writes_unused=True,
    ),
    # Another data model: other sizes and offsets, the same edits.
    Encoding(
        "m32", ("-gdwarf-5", "-m32"), link=("-m32",), reference="m32", target=("-m32",)
    ),
    Encoding(
        "m32-dwarf4",
        ("-gdwarf-4", "-m32"),
        link=("-m32",),
        reference="m32",
        target=("-m32",),
    ),
    Encoding(
        "m32-dwarf2",
        ("-gdwarf-2", "-m32"),
        link=("-m32",),
        reference="m32",
        target=("-m32",),
    ),
    # 32-bit pointers on 64-bit registers.
    Encoding(
        "x32",
        ("-gdwarf-5", "-mx32"),
        link=("-mx32",),
        reference="x32",
        target=("-mx32",),
    ),
    Encoding(
        "x32-dwarf4",
        ("-gdwarf-4", "-mx32"),
        link=("-mx32",),
        reference="x32",
        target=("-mx32",),
    ),
    Encoding(
        "class-always",
        ("-gdwarf-5", "-femit-class-debug-always"),
        ("gcc",),
    ),
    Encoding("pubnames", ("-gdwarf-5", "-gpubnames"), ("gcc", "clang")),
    Encoding(
        "standalone",
        ("-gdwarf-5", "-fstandalone-debug"),
        ("clang",),
        writes_unused=True,
    ),
    Encoding(
        "simple-names",
        ("-gdwarf-5", "-gsimple-template-names"),
        ("clang",),
    ),
    # Reduced: the producer omits the facts.
    Encoding("g1", ("-gdwarf-5", "-g1"), reduced=True),
    Encoding(
        "struct-baseonly",
        ("-gdwarf-5", "-femit-struct-debug-baseonly"),
        ("gcc",),
        reduced=True,
    ),
    Encoding("line-tables", ("-gline-tables-only",), ("clang",), reduced=True),
    Encoding("recorded4", ("-gdwarf-4", "-grecord-gcc-switches"), ("clang",)),
    Encoding(
        "line-tables-recorded",
        ("-gdwarf-5", "-gline-tables-only", "-grecord-gcc-switches"),
        ("clang",),
        reduced=True,
    ),
    Encoding(
        "split5-lost", ("-gdwarf-5", "-gsplit-dwarf"), post="drop-dwo", reduced=True
    ),
    Encoding("dwz5-lost", ("-gdwarf-5",), post="dwz-lost", reduced=True),
    *_per_image(),
)
ENCODING_BY_NAME = {e.name: e for e in ENCODINGS}


# --- constructs --------------------------------------------------------------


_NO_NAMESPACE = (("gcc/strict2", "DW_TAG_namespace is new in DWARF 3"),)
_NO_RVALUE_REFERENCE = tuple(
    (who, "DW_TAG_rvalue_reference_type is new in DWARF 4")
    for who in ("gcc/dwarf<4", "strict2")
)
_NO_ALIGNMENT = tuple(
    (who, "DW_AT_alignment is new in DWARF 5") for who in ("strict2", "strict4")
)
#: One side of the edit has no attribute at all, so what its absence says counts.
_ALIGNMENT_ABSENT = (
    *_NO_ALIGNMENT,
    *(
        (
            f"clang{n}/dwarf<5",
            "no attribute is what -gstrict-dwarf writes too, and nothing in a C "
            "unit tells the two modes apart",
        )
        for n in range(8, 18)
    ),
)


#: Targets that pass this union in the same place whatever its members are.
_ONE_PLACE = (
    *(
        (f"m32{version}", "these 32-bit targets pass every union in one place")
        for version in ("", "-dwarf2", "-dwarf4")
    ),
    ("pe", "Windows passes a small aggregate in a general register"),
    *(
        (target, f"{name} passes a union in general registers")
        for target, name in (
            ("gcc13-s390x", "s390x"),
            ("gcc13-riscv64", "RISC-V"),
            ("gcc12-mips64el", "MIPS n64"),
            ("gcc13-sparc64", "GCC for SPARC V9"),
            ("gcc13-powerpc64", "GCC for PowerPC ELFv1"),
            ("gcc13-loongarch64", "LoongArch"),
            ("gcc13-alpha", "Alpha"),
            ("gcc13-arc", "ARC"),
            ("gcc13-hppa", "PA-RISC"),
            ("gcc13-mips", "MIPS o32"),
            ("gcc13-sh4", "SH-4"),
            ("gcc13-armel", "soft-float Arm"),
        )
    ),
    ("gcc13-m68k", "m68k passes a union on the stack"),
)


#: A plain wide vector, and a structure holding one, where they never move.
_BY_ADDRESS = "Windows passes the address of a copy"
_VECTOR_STAYS = {
    False: (("gcc/pe", _BY_ADDRESS),),
    True: (("pe", _BY_ADDRESS), *_ONE_PLACE[:3]),
}


def _vector_place(
    name: str,
    spelling: str,
    switches: tuple[str, str],
    width: int = 32,
    moves: bool = True,
) -> Construct:
    """One wide vector passed by value, its unit rebuilt with another switch.

    GCC records the switch by itself, Clang when asked to.
    """
    text = (
        f"typedef float $vec __attribute__((vector_size({width})));"
        f"struct $rec {{ $vec v; }}; {spelling} $use({spelling} x) {{ return x; }}"
    )
    claim = Claim("use", frozenset({"VALUE_ABI_TRAIT_CHANGED"}))
    old, new = (("-grecord-gcc-switches", switch) for switch in switches)
    return Construct(
        name,
        "c",
        text,
        text,
        (claim,) if moves else (),
        silent=_VECTOR_STAYS[spelling.startswith("struct")] if moves else (),
        switches=(old, new),
    )


def _swap(
    name: str,
    lang: str,
    old: str,
    new: str,
    *,
    std: str = "",
    decl: str = "",
    carriers: str = "prfv",
    silent: tuple[tuple[str, str], ...] = (),
    at_type: frozenset[str] = frozenset(),
) -> Construct:
    """Type *old* -> *new* in each carrier: parameter, return, field, variable.

    The type may contain ``@``, the declarator position (``int (*@)(int)``).
    """

    def side(t: str) -> str:
        def d(n: str) -> str:
            return t.replace("@", n) if "@" in t else f"{t} {n}"

        ext = 'extern "C" ' if lang == "c++" else ""
        out = [decl]
        if "@" not in t or "r" not in carriers:
            alias = t.replace("@", "")
        else:
            alias = ""
        if "p" in carriers:
            out.append(f"{ext}void $param({d('a')}) {{ (void)a; }}")
        if "r" in carriers:
            if alias:
                out.append(f"{ext}{alias} $ret({alias} *p) {{ return *p; }}")
            else:
                out.append(f"typedef {d('$fn_t')};")
                out.append(f"{ext}$fn_t $ret($fn_t *p) {{ return *p; }}")
        if "f" in carriers:
            out.append(f"struct $rec {{ {d('m')}; int tail; }};")
            out.append(f"{ext}int $use(struct $rec *r) {{ return r->tail; }}")
        if "v" in carriers:
            init = "{}" if lang == "c++" else ""
            extern = 'extern "C" { ' if lang == "c++" else ""
            end = " }" if lang == "c++" else ""
            out.append(f"{extern}{d('$var')}{init};{end}")
        return "\n".join(out)

    # A swap of the pointer the ``ret`` reader takes is also a parameter change;
    # only the return is claimed, so the claim holds for every spelling.
    table = {
        "p": Claim("param", PARAMS),
        # A declarator type is returned through a typedef, which carries the edit.
        "r": Claim("ret|fn_t", RETURN | {"TYPEDEF_BASE_CHANGED"})
        if "@" in old
        else Claim("ret", RETURN),
        "f": Claim("rec", FIELD | SIZE),
        "v": Claim("var", VARIABLE),
    }
    return Construct(
        name,
        lang,
        side(old),
        side(new),
        tuple(table[c] for c in carriers),
        std,
        silent,
        at_type,
    )


_NO_WIDTH = (("clang", "_BitInt is written with its storage size only"),)

_BASE_TYPES: tuple[Construct, ...] = (
    _swap("bool", "c", "_Bool", "unsigned char"),
    _swap("char", "c", "char", "short"),
    _swap("schar", "c", "signed char", "unsigned char"),
    _swap("short", "c", "short", "unsigned short"),
    _swap("int", "c", "int", "unsigned int"),
    _swap("long", "c", "long", "unsigned long"),
    _swap("longlong", "c", "long long", "double"),
    _swap("int128", "c", "__int128", "unsigned __int128"),
    _swap("float", "c", "float", "int"),
    _swap("double", "c", "double", "long"),
    _swap("longdouble", "c", "long double", "__float128"),
    _swap("float16", "c", "_Float16", "short"),
    _swap("bfloat16", "c", "__bf16", "short"),
    _swap("cfloat", "c", "_Complex float", "double"),
    _swap(
        "cdouble",
        "c",
        "_Complex double",
        "_Complex long double",
        silent=tuple(
            (f"dsym-arm64{version}", "Apple's arm64 long double is a double")
            for version in (4, 5)
        )
        + tuple(
            (f"clang{n}/pe", "a complex passed by reference gets no parameter entry")
            for n in range(8, 17)
        ),
    ),
    _swap("dec32", "c", "_Decimal32", "float"),
    _swap("dec64", "c", "_Decimal64", "double"),
    _swap("dec128", "c", "_Decimal128", "__float128"),
    _swap("bitint", "c", "_BitInt(17)", "_BitInt(18)", std="c2x", silent=_NO_WIDTH),
    _swap(
        "ubitint",
        "c",
        "unsigned _BitInt(65)",
        "unsigned _BitInt(66)",
        std="c2x",
        silent=_NO_WIDTH,
    ),
    _swap("wchar", "c++", "wchar_t", "unsigned int"),
    _swap("char8", "c++", "char8_t", "unsigned char", std="c++20"),
    _swap("char16", "c++", "char16_t", "unsigned short"),
    _swap("char32", "c++", "char32_t", "unsigned int"),
    _swap("nullptr", "c++", "decltype(nullptr)", "void *"),
)

_DERIVED_TYPES: tuple[Construct, ...] = (
    _swap("ptr", "c", "int *", "long *"),
    _swap("ptr_level", "c", "int **", "int *"),
    _swap("ptr_void", "c", "void *", "char *"),
    _swap("ptr_const", "c", "const long *", "const short *"),
    _swap("fnptr_param", "c", "int (*@)(int)", "int (*@)(long)"),
    _swap("fnptr_ret", "c", "int (*@)(int)", "long (*@)(int)"),
    _swap("fnptr_arity", "c", "int (*@)(int)", "int (*@)(int, int)"),
    _swap("fnptr_variadic", "c", "int (*@)(int)", "int (*@)(int, ...)"),
    _swap("fnptr_nested", "c", "void (*@)(int (*)(int))", "void (*@)(int (*)(long))"),
    _swap("array", "c", "int @[4]", "int @[5]", carriers="fv"),
    _swap("array_elem", "c", "int @[4]", "float @[4]", carriers="fv"),
    _swap("array2d", "c", "int @[2][6]", "int @[3][4]", carriers="fv"),
    _swap("array_ptr", "c", "int (*@)[4]", "int (*@)[8]"),
    _swap("array_big", "c", "char @[70000]", "char @[70001]", carriers="fv"),
    _swap("array_zero", "c", "int @[0]", "int @[1]", carriers="f"),
    _swap(
        "vector",
        "c",
        "$v4f",
        "$v4i",
        decl="typedef float $v4f __attribute__((vector_size(16)));\n"
        "typedef int $v4i __attribute__((vector_size(16)));",
    ),
    _swap(
        "vector_width",
        "c",
        "$v",
        "$v2",
        decl="typedef float $v __attribute__((vector_size(8)));\n"
        "typedef float $v2 __attribute__((vector_size(16)));",
    ),
    _swap(
        "typedef_chain",
        "c",
        "$a2",
        "$b2",
        decl="typedef int $a1; typedef $a1 $a2; typedef float $b1; typedef $b1 $b2;",
    ),
    _swap(
        "record_value",
        "c",
        "struct $x",
        "struct $y",
        decl="struct $x { int a; }; struct $y { float a; };",
    ),
    _swap(
        "record_ptr",
        "c",
        "struct $x *",
        "struct $y *",
        decl="struct $x { int a; }; struct $y { float a; };",
    ),
    _swap(
        "union_value",
        "c",
        "union $x",
        "union $y",
        decl="union $x { int a; char b; }; union $y { float a; char b; };",
    ),
    _swap(
        "enum_value",
        "c",
        "enum $x",
        "enum $y",
        decl="enum $x { $x0, $x1 }; enum $y { $y0, $y1 };",
    ),
    _swap("lref", "c++", "int &", "long &", carriers="pf"),
    _swap("rref", "c++", "int &&", "long &&", carriers="pf"),
    _swap(
        "ref_kind", "c++", "int &", "int &&", carriers="pf", silent=_NO_RVALUE_REFERENCE
    ),
    _swap(
        "memptr_data",
        "c++",
        "int $o::*@",
        "float $o::*@",
        decl="struct $o { int i; float f; };",
    ),
    _swap(
        "memptr_func",
        "c++",
        "int ($o::*@)(int)",
        "int ($o::*@)(long)",
        decl="struct $o { int i; };",
    ),
    _swap(
        "memptr_owner",
        "c++",
        "int $o::*@",
        "int $q::*@",
        decl="struct $o { int i; }; struct $q { int i; };",
    ),
    _swap("atomic", "c", "_Atomic int", "_Atomic unsigned"),
    _swap(
        "atomic_ptr",
        "c",
        "_Atomic(int *)",
        "_Atomic(int) *",
        silent=(("dwarf<5", "DW_TAG_atomic_type is new in DWARF 5"),),
    ),
    _swap(
        "atomic_typedef",
        "c",
        "$a",
        "$b",
        decl="typedef _Atomic(int) $a; typedef _Atomic(unsigned) $b;",
    ),
    _swap(
        "atomic_typedef_chain",
        "c",
        "const $c *",
        "const $d *",
        decl="typedef short $s; typedef _Atomic $s $a; typedef $a $c;\n"
        "typedef _Atomic(long) $d;",
    ),
    _swap(
        "atomic_added",
        "c",
        "int",
        "_Atomic int",
        carriers="f",
        silent=(("dwarf<5", "DW_TAG_atomic_type is new in DWARF 5"),),
    ),
    _swap(
        "scoped_enum",
        "c++",
        "$x",
        "$y",
        decl="enum class $x : short { a, b }; enum class $y : short { a, b };",
    ),
    _swap(
        "tmpl_type_arg",
        "c++",
        "$box<int>",
        "$box<float>",
        decl="template <class T> struct $box { T v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_value_arg",
        "c++",
        "$buf<4>",
        "$buf<8>",
        decl="template <int N> struct $buf { char v[N]; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_pack",
        "c++",
        "$tup<int, char>",
        "$tup<int, char, long>",
        decl="template <class... T> struct $tup { char v[sizeof...(T)]; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_template",
        "c++",
        "$ad<$one>",
        "$ad<$two>",
        decl="template <class T> struct $one { T v; };\n"
        "template <class T> struct $two { T v; T w; };\n"
        "template <template <class> class C> struct $ad { C<int> c; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_enum_arg",
        "c++",
        "$pol<$fast>",
        "$pol<$slow>",
        decl="enum $e { $fast, $slow }; template <$e E> struct $pol { int v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_bool_arg",
        "c++",
        "$flag<true>",
        "$flag<false>",
        decl="template <bool B> struct $flag { int v; };",
        carriers="pfv",
    ),
    _swap(
        "alias_template",
        "c++",
        "$al<int>",
        "$al<float>",
        decl="template <class T> struct $in { T v; };\n"
        "template <class T> using $al = $in<T>;",
        carriers="pfv",
        at_type=frozenset({"TYPEDEF_BASE_CHANGED", "TYPE_REMOVED"}),
    ),
    _swap(
        "using_alias",
        "c++",
        "$al",
        "$bl",
        decl="using $al = int; using $bl = float;",
    ),
    _swap(
        "namespaced",
        "c++",
        "$ns::T",
        "$ms::T",
        decl="namespace $ns { struct T { int a; }; }\n"
        "namespace $ms { struct T { int a; int b; }; }",
        carriers="fv",
        silent=_NO_NAMESPACE,
    ),
    # Both types stay in DWARF on both sides and share an unqualified name and
    # a size, so only the qualified name of each reference states the edit.
    _swap(
        "same_name",
        "c++",
        "$ns::T",
        "$ms::T",
        decl="namespace $ns { struct T { int a; }; }\n"
        "namespace $ms { struct T { float a; }; }\n"
        "int $keep($ns::T *a, $ms::T *b) { return a->a + (int)b->a; }",
        carriers="prfv",
        silent=_NO_NAMESPACE,
    ),
    _swap(
        "same_name_ptr",
        "c++",
        "$ns::T *",
        "$ms::T *",
        decl="namespace $ns { struct T { int a; }; }\n"
        "namespace $ms { struct T { float a; }; }\n"
        "int $keep($ns::T *a, $ms::T *b) { return a->a + (int)b->a; }",
        carriers="prfv",
        silent=_NO_NAMESPACE,
    ),
    _swap(
        "same_name_enum",
        "c++",
        "$ns::E",
        "$ms::E",
        decl="namespace $ns { enum class E { a }; } namespace $ms { enum class E { b }; }\n"
        "int $keep($ns::E *a, $ms::E *b) { return a && b; }",
        silent=_NO_NAMESPACE,
    ),
    _swap(
        "tmpl_nested_arg",
        "c++",
        "$box<$box<int>>",
        "$box<$box<float>>",
        decl="template <class T> struct $box { T v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_ptr_arg",
        "c++",
        "$box<&$x>",
        "$box<&$y>",
        decl="extern int $x, $y; int $x, $y; template <int *P> struct $box { int v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_neg_arg",
        "c++",
        "$box<-1>",
        "$box<-2>",
        decl="template <int N> struct $box { int v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_char_arg",
        "c++",
        "$box<'a'>",
        "$box<'b'>",
        decl="template <char N> struct $box { int v; };",
        carriers="pfv",
    ),
    _swap(
        "tmpl_class_arg",
        "c++",
        "$box<$k{1}>",
        "$box<$k{2}>",
        std="c++20",
        decl="struct $k { int a; }; template <$k K> struct $box { int v; };",
        carriers="pfv",
    ),
    _swap(
        "memptr_const",
        "c++",
        "int ($o::*@)(int)",
        "int ($o::*@)(int) const",
        decl="struct $o { int i; };",
        silent=(("clang", "no const on the member function type's object pointer"),),
    ),
    _swap("ptr_volatile", "c", "int *", "volatile int *"),
    _swap("ptr_const_deep", "c", "int *const *", "int **"),
    _swap("typeof_int", "c", "__typeof__(1)", "__typeof__(1.0f)"),
    _swap("array_const", "c", "int (*@)[4]", "const int (*@)[4]"),
    _swap("array3d", "c", "char @[2][3][4]", "char @[4][3][2]", carriers="fv"),
    _swap(
        "anon_enum_ptr",
        "c",
        "$x",
        "$y",
        decl="typedef enum { $x0 } $x; typedef enum { $y0, $y1 } $y;",
    ),
    _swap(
        "nested_class",
        "c++",
        "$out::in1",
        "$out::in2",
        decl="struct $out { struct in1 { int a; }; struct in2 { float a; }; };",
        carriers="pfv",
    ),
)


def _record(
    name: str,
    lang: str,
    old: str,
    new: str,
    kinds: frozenset[str],
    *,
    extra: tuple[Claim, ...] = (),
    std: str = "",
    decl: str = "",
    key: str = "struct",
    silent: tuple[tuple[str, str], ...] = (),
) -> Construct:
    """A record body edit seen through one exported by-pointer accessor."""
    ext = 'extern "C" ' if lang == "c++" else ""

    def side(body: str) -> str:
        head = (
            body
            if re.search(r"\$rec\b[^*;{]*\{", body)
            else f"{key} $rec {{ {body} }};"
        )
        return (
            f"{decl}\n{head}\n"
            f"{ext}unsigned long $use({key} $rec *r) {{ return sizeof(*r); }}\n"
        )

    return Construct(
        name,
        lang,
        side(old),
        side(new),
        (*((Claim("rec", kinds),) if kinds else ()), *extra),
        std,
        silent,
    )


def _one(*names: str) -> frozenset[str]:
    return frozenset(names)


_FIELD_GONE = _one("TYPE_FIELD_REMOVED", "STRUCT_FIELD_REMOVED")
_FIELD_NEW = _one("TYPE_FIELD_ADDED", "TYPE_FIELD_ADDED_COMPATIBLE")
_BITS = _one("FIELD_BITFIELD_CHANGED")
_VTABLE = _one(
    "TYPE_VTABLE_CHANGED",
    "VIRTUAL_METHOD_ADDED",
    "FUNC_VIRTUAL_ADDED",
    "FUNC_VIRTUAL_REMOVED",
    "FUNC_PURE_VIRTUAL_ADDED",
    "VPTR_INTRODUCED",
)
_BASE = _one(
    "TYPE_BASE_CHANGED",
    "BASE_CLASS_POSITION_CHANGED",
    "BASE_CLASS_VIRTUAL_CHANGED",
    "BASE_CLASS_OFFSET_CHANGED",
    "VIRTUAL_BASE_OFFSET_CHANGED",
)

_RECORDS: tuple[Construct, ...] = (
    _record("field_order", "c", "int a; int b;", "int b; int a;", OFFSET),
    _record("field_removed", "c", "int a; int b;", "int a;", _FIELD_GONE),
    _record("field_added", "c", "int a;", "int a; int b;", _FIELD_NEW | SIZE),
    _record(
        "field_renamed",
        "c",
        "int a; int b;",
        "int a; int c;",
        _FIELD_GONE | _one("FIELD_RENAMED"),
    ),
    _record(
        "field_deep",
        "c",
        "struct { struct { int a; int b; } y; } x;",
        "struct { struct { int b; int a; } y; } x;",
        OFFSET | FIELD,
    ),
    _record(
        "bitfield_width",
        "c",
        "unsigned a:3; unsigned b:5;",
        "unsigned a:4; unsigned b:5;",
        _BITS,
    ),
    _record(
        "bitfield_order",
        "c",
        "unsigned a:3; unsigned b:5;",
        "unsigned b:5; unsigned a:3;",
        OFFSET,
    ),
    _record(
        "bitfield_dropped",
        "c",
        "unsigned a:32; int z;",
        "unsigned a; int z;",
        _BITS,
        silent=tuple(
            (who, "a bit-field as wide as its type is written as an ordinary member")
            for who in (f"clang{n}" for n in range(8, 16))
        ),
    ),
    _record(
        "bitfield_long",
        "c",
        "unsigned long a:33; unsigned long b:7;",
        "unsigned long a:34; unsigned long b:7;",
        _BITS,
    ),
    _record(
        "bitfield_bool", "c", "_Bool a:1; _Bool b:1;", "_Bool b:1; _Bool a:1;", OFFSET
    ),
    _record(
        "bitfield_zero",
        "c",
        "unsigned a:3; unsigned b:3;",
        "unsigned a:3; unsigned :0; unsigned b:3;",
        OFFSET,
    ),
    _record(
        "anon_union",
        "c",
        "int k; union { int a; float b; };",
        "union { int a; float b; }; int k;",
        OFFSET,
    ),
    _record(
        "anon_struct",
        "c",
        "int k; struct { int a; int b; };",
        "int k; struct { int b; int a; };",
        OFFSET,
    ),
    _record(
        "anon_nested",
        "c",
        "union { struct { int a; int b; }; long c; };",
        "union { struct { int b; int a; }; long c; };",
        OFFSET,
    ),
    _record(
        "flexible",
        "c",
        "int n; char d[];",
        "int n; short d[];",
        FIELD | _one("FLEXIBLE_ARRAY_MEMBER_CHANGED"),
    ),
    _record(
        "packed",
        "c",
        "struct $rec { char a; int b; };",
        "struct __attribute__((packed)) $rec { char a; int b; };",
        OFFSET | SIZE | _one("STRUCT_PACKING_CHANGED"),
    ),
    _record(
        "aligned_rec",
        "c",
        "struct $rec { int a; };",
        "struct __attribute__((aligned(32))) $rec { int a; };",
        SIZE | _one("STRUCT_ALIGNMENT_CHANGED", "TYPE_ALIGNMENT_CHANGED"),
    ),
    _record(
        "aligned_field",
        "c",
        "char a; int b;",
        "char a; __attribute__((aligned(16))) int b;",
        OFFSET,
    ),
    _record(
        "field_const",
        "c",
        "int a; int b;",
        "const int a; int b;",
        _one("FIELD_BECAME_CONST"),
    ),
    _record(
        "field_volatile",
        "c",
        "int a; int b;",
        "volatile int a; int b;",
        _one("FIELD_BECAME_VOLATILE"),
    ),
    _record(
        "field_cv_lost",
        "c",
        "const volatile int a;",
        "volatile int a;",
        _one("FIELD_LOST_CONST"),
    ),
    _record(
        "field_pointee_const",
        "c",
        "int *a;",
        "const int *a;",
        _one("FIELD_POINTEE_QUALIFIER_CHANGED"),
    ),
    _record(
        "field_far",
        "c",
        "char pad[200]; int a; int b;",
        "char pad[200]; int b; int a;",
        OFFSET,
    ),
    _record(
        "field_very_far",
        "c",
        "char pad[70000]; int a; int b;",
        "char pad[70000]; int b; int a;",
        OFFSET,
    ),
    _record(
        "union_added",
        "c",
        "int a;",
        "int a; float b;",
        _one("UNION_FIELD_ADDED"),
        key="union",
    ),
    _record(
        "union_removed",
        "c",
        "int a; float b;",
        "int a;",
        _one("UNION_FIELD_REMOVED"),
        key="union",
    ),
    _record(
        "union_type", "c", "int a; char c;", "float a; char c;", FIELD, key="union"
    ),
    _record(
        "self_ref",
        "c",
        "struct $rec *next; int a; int b;",
        "struct $rec *next; int b; int a;",
        OFFSET,
    ),
    _record(
        "vdtor_added",
        "c++",
        "struct $rec { ~$rec(); int a; };\n$rec::~$rec() {}",
        "struct $rec { virtual ~$rec(); int a; };\n$rec::~$rec() {}",
        _VTABLE | SIZE | OFFSET,
    ),
    _record(
        "pure_virtual",
        "c++",
        "struct $rec { virtual void f(); virtual void g(); };\nvoid $rec::f() {} void $rec::g() {}",
        "struct $rec { virtual void f(); virtual void g() = 0; };\nvoid $rec::f() {}",
        _VTABLE | _one("FUNC_REMOVED", "FUNC_VIRTUAL_BECAME_PURE"),
    ),
    _record(
        "diamond",
        "c++",
        "struct $rec : $l, $r { int z; $rec(); };\n$rec::$rec() {}",
        "struct $rec : $r, $l { int z; $rec(); };\n$rec::$rec() {}",
        _BASE,
        decl="struct $v { int v; }; struct $l : virtual $v { int l; }; struct $r : virtual $v { int r; };",
    ),
    _record(
        "base_ns",
        "c++",
        "struct $rec : $n::B { int a; };",
        "struct $rec : $m::B { int a; };",
        _BASE,
        decl="namespace $n { struct B { int x; }; } namespace $m { struct B { int x; }; }\n"
        "int $keep($n::B *a, $m::B *b) { return a->x + b->x; }",
        silent=_NO_NAMESPACE,
    ),
    _record(
        "base_access",
        "c++",
        "struct $rec : $b { int a; };",
        "struct $rec : private $b { int a; };",
        _BASE | _one("BASE_CLASS_ACCESS_NARROWED"),
        decl="struct $b { int x; };",
    ),
    _record(
        "empty_base",
        "c++",
        "struct $rec : $b { int a; };",
        "struct $rec : $b { int b; int a; };",
        OFFSET,
        decl="struct $b {};",
    ),
    _record("field_ref", "c++", "int &a;", "long &a;", FIELD),
    _record("field_fnptr", "c", "int (*cb)(int);", "int (*cb)(char *);", FIELD),
    _record(
        "bitfield_enum",
        "c",
        "enum { $p, $q } a:3; unsigned b:5;",
        "enum { $p, $q } a:2; unsigned b:5;",
        _BITS,
    ),
    _record("bitfield_signed", "c", "int a:3;", "unsigned a:3;", FIELD),
    _record(
        "bitfield_packed",
        "c",
        "struct __attribute__((packed)) $rec { unsigned a:3; unsigned long b:40; char c; };",
        "struct __attribute__((packed)) $rec { unsigned a:3; unsigned long b:41; char c; };",
        _BITS,
    ),
    _record(
        "union_nested",
        "c",
        "int k; union { struct { int a; int b; } s; long l; } u;",
        "int k; union { struct { int b; int a; } s; long l; } u;",
        OFFSET | FIELD,
    ),
    _record("bool_array", "c", "_Bool f[3];", "_Bool f[4];", FIELD | SIZE),
    _record(
        "base_added",
        "c++",
        "struct $rec { int a; };",
        "struct $rec : $b { int a; };",
        _BASE,
        decl="struct $b { int x; };",
    ),
    _record(
        "base_order",
        "c++",
        "struct $rec : $b, $d { int a; };",
        "struct $rec : $d, $b { int a; };",
        _BASE,
        decl="struct $b { int x; }; struct $d { int y; };",
    ),
    _record(
        "base_virtual",
        "c++",
        "struct $rec : $b { int a; $rec(); };\n$rec::$rec() {}",
        "struct $rec : virtual $b { int a; $rec(); };\n$rec::$rec() {}",
        _BASE,
        decl="struct $b { int x; };",
    ),
    _record(
        "base_field",
        "c++",
        "struct $b { int x; int y; }; struct $rec : $b { int a; };",
        "struct $b { int y; int x; }; struct $rec : $b { int a; };",
        frozenset(),
        extra=(Claim("b", OFFSET),),
    ),
    _record(
        "base_tmpl",
        "c++",
        "struct $rec : $b<int> { int a; };",
        "struct $rec : $b<float> { int a; };",
        _BASE,
        decl="template <class T> struct $b { T x; };",
    ),
    _record(
        "virtual_added",
        "c++",
        "struct $rec { virtual void f(); int a; };\nvoid $rec::f() {}",
        "struct $rec { virtual void f(); virtual void g(); int a; };\n"
        "void $rec::f() {} void $rec::g() {}",
        _VTABLE,
    ),
    _record(
        "virtual_order",
        "c++",
        "struct $rec { virtual void f(); virtual void g(); };\nvoid $rec::f() {} void $rec::g() {}",
        "struct $rec { virtual void g(); virtual void f(); };\nvoid $rec::f() {} void $rec::g() {}",
        _VTABLE,
    ),
    _record(
        "vptr_added",
        "c++",
        "struct $rec { void f(); int a; };\nvoid $rec::f() {}",
        "struct $rec { virtual void f(); int a; };\nvoid $rec::f() {}",
        _VTABLE | SIZE | OFFSET,
    ),
    _record(
        "class_layout",
        "c++",
        "class $rec { int a; int b; public: int c; };",
        "class $rec { int b; int a; public: int c; };",
        OFFSET,
        key="class",
    ),
    _record(
        "no_unique_address",
        "c++",
        "[[no_unique_address]] $e e; int a;",
        "$e e; int a;",
        OFFSET | SIZE,
        std="c++20",
        decl="struct $e {};",
    ),
    _record(
        "field_access",
        "c++",
        "struct $rec { int a; int b; };",
        "struct $rec { int a; private: int b; };",
        _one("FIELD_ACCESS_CHANGED"),
    ),
    _record(
        "tmpl_body",
        "c++",
        "template <class T> struct $t { T a; int b; };\nstruct $rec { $t<int> m; };",
        "template <class T> struct $t { int b; T a; };\nstruct $rec { $t<int> m; };",
        frozenset(),
        extra=(Claim("t", OFFSET),),
    ),
    _record(
        "inline_ns",
        "c++",
        "namespace $n { inline namespace v1 { struct T { int a; int b; }; } }\nstruct $rec { $n::T m; };",
        "namespace $n { inline namespace v1 { struct T { int b; int a; }; } }\nstruct $rec { $n::T m; };",
        frozenset(),
        extra=(Claim("n", OFFSET),),
        silent=_NO_NAMESPACE,
    ),
    _record(
        "nested_body",
        "c++",
        "struct $o { struct in { int a; int b; }; in m; };\nstruct $rec { $o m; };",
        "struct $o { struct in { int b; int a; }; in m; };\nstruct $rec { $o m; };",
        frozenset(),
        extra=(Claim("o", OFFSET),),
    ),
)


#: An assembler name carries the target's own prefix, as every C name does.
_ASM_NAME = """#define STR(x) #x
#define XSTR(x) STR(x)
#define NAME(x) XSTR(__USER_LABEL_PREFIX__) x
"""


def _plain(
    name: str,
    lang: str,
    old: str,
    new: str,
    *claims: tuple[str, frozenset[str]],
    std: str = "",
    silent: tuple[tuple[str, str], ...] = (),
) -> Construct:
    return Construct(
        name, lang, old, new, tuple(Claim(e, k) for e, k in claims), std, silent
    )


_ENUM = _one("ENUM_MEMBER_VALUE_CHANGED", "ENUM_LAST_MEMBER_VALUE_CHANGED")

_DECLARATIONS: tuple[Construct, ...] = (
    _plain(
        "enum_value_int",
        "c",
        "enum $e { $a, $b = 5, $c = 9 }; void $f(enum $e x) { (void)x; }",
        "enum $e { $a, $b = 6, $c = 9 }; void $f(enum $e x) { (void)x; }",
        ("e", _ENUM),
    ),
    _plain(
        "enum_value_neg",
        "c",
        "enum $e { $a = -5, $b = 0 }; void $f(enum $e x) { (void)x; }",
        "enum $e { $a = -6, $b = 0 }; void $f(enum $e x) { (void)x; }",
        ("e", _ENUM),
    ),
    _plain(
        "enum_value_wide",
        "c++",
        "enum $e : unsigned long { $a = 0xfffffffffffffff0ul, $b = 1 }; void $f($e *x) { (void)x; }",
        "enum $e : unsigned long { $a = 0xfffffffffffffff1ul, $b = 1 }; void $f($e *x) { (void)x; }",
        ("e", _ENUM),
    ),
    _plain(
        "enum_removed",
        "c",
        "enum $e { $a, $b, $c }; void $f(enum $e x) { (void)x; }",
        "enum $e { $a, $c = 2 }; void $f(enum $e x) { (void)x; }",
        ("e", _one("ENUM_MEMBER_REMOVED")),
    ),
    _plain(
        "enum_added",
        "c",
        "enum $e { $a, $b }; void $f(enum $e x) { (void)x; }",
        "enum $e { $a, $b, $c }; void $f(enum $e x) { (void)x; }",
        ("e", _one("ENUM_MEMBER_ADDED")),
    ),
    _plain(
        "enum_underlying",
        "c++",
        "enum class $e : int { a, b }; void $f($e *x) { (void)x; }",
        "enum class $e : short { a, b }; void $f($e *x) { (void)x; }",
        ("e", _one("ENUM_UNDERLYING_SIZE_CHANGED")),
    ),
    _plain(
        "enum_typedef",
        "c",
        "typedef enum { $a, $b = 5 } $e; void $f($e x) { (void)x; }",
        "typedef enum { $a, $b = 6 } $e; void $f($e x) { (void)x; }",
        ("e", _ENUM),
    ),
    _plain(
        "struct_to_union",
        "c",
        "struct $k { int a; int b; }; typedef struct $k $h; int $f($h *x) { return x->a; }",
        "union $k { int a; int b; }; typedef union $k $h; int $f($h *x) { return x->a; }",
        ("k", _one("TYPE_KIND_CHANGED")),
    ),
    _plain(
        "typedef_record",
        "c",
        "typedef struct { int a; int b; } $t; int $f($t *x) { return x->a; }",
        "typedef struct { int b; int a; } $t; int $f($t *x) { return x->a; }",
        ("t", OFFSET),
    ),
    _plain(
        "typedef_union",
        "c",
        "typedef union { int a; char b; } $t; int $f($t *x) { return x->a; }",
        "typedef union { long a; char b; } $t; int $f($t *x) { return x->a; }",
        ("t", SIZE | FIELD),
    ),
    _plain(
        "typedef_base",
        "c",
        "typedef int $t; $t $f($t x) { return x; }",
        "typedef float $t; $t $f($t x) { return x; }",
        ("", _one("TYPEDEF_BASE_CHANGED")),
    ),
    _plain(
        "variadic",
        "c",
        "int $f(int a) { return a; }",
        "int $f(int a, ...) { return a; }",
        ("f", _one("FUNC_VARIADIC_ADDED") | PARAMS),
    ),
    _plain(
        "arity",
        "c",
        "int $f(int a) { return a; }",
        "int $f(int a, int b) { return a + b; }",
        ("f", PARAMS),
    ),
    _plain(
        "void_return",
        "c",
        "void $f(int a) { (void)a; }",
        "int $f(int a) { return a; }",
        ("f", RETURN),
    ),
    _plain(
        "vla_param",
        "c",
        "int $f(int n, int a[n]) { return a[0]; }",
        "int $f(int n, long a[n]) { return (int)a[0]; }",
        ("f", PARAMS),
        std="c99",
    ),
    _plain(
        "knr",
        "c",
        "int $f(a) int a; { return a; }",
        "long $f(a) int a; { return a; }",
        ("f", RETURN),
        std="c99",
    ),
    _plain(
        "static_param",
        "c",
        "int $f(int a[static 2]) { return a[0]; }",
        "int $f(float a[static 2]) { return (int)a[0]; }",
        ("f", PARAMS),
        std="c99",
    ),
    _plain(
        "restrict_ptr",
        "c",
        "int $f(int *restrict a) { return *a; }",
        "int $f(long *restrict a) { return (int)*a; }",
        ("f", PARAMS),
    ),
    _plain(
        "var_const",
        "c",
        "int $v = 3;",
        "const int $v = 3;",
        ("v", _one("VAR_BECAME_CONST") | VARIABLE),
    ),
    _plain(
        "var_tls",
        "c",
        "_Thread_local int $v = 3;",
        "_Thread_local float $v = 3;",
        ("v", VARIABLE),
    ),
    _record(
        "member_aligned",
        "c",
        "int a; int b[3];",
        "_Alignas(16) int a; int b[3];",
        _one("TYPE_ALIGNMENT_CHANGED"),
        silent=_ALIGNMENT_ABSENT,
    ),
    _record(
        "array_member_aligned",
        "c",
        "char a[64];",
        "_Alignas(64) char a[64];",
        _one("TYPE_ALIGNMENT_CHANGED"),
        silent=_ALIGNMENT_ABSENT,
    ),
    Construct(
        "union_leaves_vector_register",
        "c",
        "union $rec { float f; }; void $use(union $rec r) { (void)r; }",
        "union $rec { float f; int i; }; void $use(union $rec r) { (void)r; }",
        (Claim("use", frozenset({"VALUE_ABI_TRAIT_CHANGED"})),),
        silent=_ONE_PLACE,
    ),
    _vector_place("vector_to_register", "$vec", ("-mno-avx", "-mavx")),
    _vector_place("vector_to_memory", "$vec", ("-mavx2", "-mno-avx")),
    _vector_place("vector_record_to_register", "struct $rec", ("-mno-avx", "-mavx")),
    _vector_place("vector_to_zmm", "$vec", ("-mavx2", "-mavx512f"), 64),
    _vector_place("vector_stays_in_register", "$vec", ("-mavx", "-mavx2"), moves=False),
    _vector_place("vector_stays_in_memory", "$vec", ("-mavx", "-mavx2"), 64, False),
    Construct(
        "bitfield_after",
        "c",
        *(
            "struct $rec { int *p; unsigned b : 3; unsigned c : 5; long l; };"
            "int $use(struct $rec *r) { return r->c; }",
        )
        * 2,
        (),
    ),
    _record(
        "nested_aligned",
        "c++",
        "struct In { alignas(8) char c[16]; }; In a[2]; int *p; unsigned b : 3;",
        "struct In { alignas(16) char c[16]; }; In a[2]; int *p; unsigned b : 3;",
        _one("TYPE_ALIGNMENT_CHANGED"),
        silent=_ALIGNMENT_ABSENT,
    ),
    _plain(
        "var_aligned",
        "c",
        "_Alignas(64) int $v = 3;",
        "_Alignas(8) int $v = 3;",
        ("v", _one("VAR_ALIGNMENT_CHANGED")),
        silent=_NO_ALIGNMENT,
    ),
    _plain(
        "var_extern",
        "c",
        "extern int $v; int $v = 3;",
        "extern float $v; float $v = 3;",
        ("v", VARIABLE),
    ),
    _plain(
        "var_inline",
        "c++",
        "inline int $v = 3; int *$f() { return &$v; }",
        "inline float $v = 3; float *$f() { return &$v; }",
        ("v", VARIABLE),
    ),
    _plain(
        "var_template",
        "c++",
        "template <class T> T $v{}; template int $v<int>;\n"
        "struct $r { int a; int b; }; template $r $v<$r>;",
        "template <class T> T $v{}; template int $v<int>;\n"
        "struct $r { int b; int a; }; template $r $v<$r>;",
        ("r", OFFSET),
    ),
    _plain(
        "static_member",
        "c++",
        "struct $r { static int s; int a; }; int $r::s = 1; void $f($r *x) { (void)x; }",
        "struct $r { static float s; int a; }; float $r::s = 1; void $f($r *x) { (void)x; }",
        ("r", VARIABLE),
    ),
    _plain(
        "ns_var",
        "c++",
        "namespace $n { int v = 1; }",
        "namespace $n { float v = 1; }",
        ("n", VARIABLE),
    ),
    _plain(
        "ns_func",
        "c++",
        "namespace $n { int f(int a) { return a; } }",
        "namespace $n { long f(int a) { return a; } }",
        ("n", RETURN),
    ),
    _plain(
        "method_ret",
        "c++",
        "struct $r { int m(int a); }; int $r::m(int a) { return a; }",
        "struct $r { long m(int a); }; long $r::m(int a) { return a; }",
        ("r", RETURN),
    ),
    _plain(
        "static_method",
        "c++",
        "struct $r { static int m(int); }; int $r::m(int a) { return a; }",
        "struct $r { static long m(int); }; long $r::m(int a) { return a; }",
        ("r", RETURN),
    ),
    _plain(
        "operator_ret",
        "c++",
        "struct $r { int a; int operator+(int) const; }; int $r::operator+(int b) const { return a + b; }",
        "struct $r { int a; long operator+(int) const; }; long $r::operator+(int b) const { return a + b; }",
        ("r", RETURN),
    ),
    _plain(
        "friend_ret",
        "c++",
        "struct $r { int a; __attribute__((used)) friend int $f(const $r &r) { return r.a; } }; int $g($r r) { return $f(r); }",
        "struct $r { int a; __attribute__((used)) friend long $f(const $r &r) { return r.a; } }; int $g($r r) { return $f(r); }",
        ("f", RETURN),
    ),
    _plain(
        "func_template",
        "c++",
        "template <class T> int $f() { return 1; } template int $f<int>();\nint $g(int a) { return a; }",
        "template <class T> int $f() { return 1; } template int $f<int>();\nlong $g(int a) { return a; }",
        ("g", RETURN),
    ),
    _plain(
        "auto_ret",
        "c++",
        "auto $f(int a) { return a; }",
        "auto $f(int a) { return (long)a; }",
        ("f", RETURN),
    ),
    _plain(
        "auto_method",
        "c++",
        "struct $r { auto m(int a); }; auto $r::m(int a) { return a; }",
        "struct $r { auto m(int a); }; auto $r::m(int a) { return (long)a; }",
        ("r", RETURN),
    ),
    _plain(
        "trailing_ret",
        "c++",
        "auto $f(int a) -> int { return a; }",
        "auto $f(int a) -> long { return a; }",
        ("f", RETURN),
    ),
    _plain(
        "covariant",
        "c++",
        "struct $a { int x; }; struct $b : $a { int y; };\n"
        "struct $r { virtual $a *m(); }; $a *$r::m() { return 0; }",
        "struct $a { int x; }; struct $b : $a { int y; };\n"
        "struct $r { virtual $b *m(); }; $b *$r::m() { return 0; }",
        ("r", RETURN | _one("FUNC_RETURN_COVARIANT_NARROWED")),
    ),
    _plain(
        "by_value_trivial",
        "c++",
        'struct $r { int a; }; extern "C" int $f($r r) { return r.a; }',
        'struct $r { int a; ~$r(); }; $r::~$r() {} extern "C" int $f($r r) { return r.a; }',
        (
            "",
            _one(
                "VALUE_ABI_TRAIT_CHANGED",
                "TRIVIALLY_COPYABLE_LOST",
                "CALLING_CONVENTION_CHANGED",
            ),
        ),
    ),
    _plain(
        "local_types",
        "c++",
        "struct $r { int a; }; int $f($r *p) { struct L { int z; } l{1}; auto g = [&](int q) { return q + l.z; }; return g(p->a); }",
        "struct $r { int a; }; int $f($r *p) { struct L { long z; } l{1}; auto g = [&](long q) { return (int)(q + l.z); }; return g(p->a); }",
    ),
    _plain(
        "ms_abi",
        "c",
        "int $f(int a) { return a; }",
        "__attribute__((ms_abi)) int $f(int a) { return a; }",
        ("f", _one("CALLING_CONVENTION_CHANGED")),
        silent=(
            ("gcc", "DW_AT_calling_convention is not written for it"),
            ("pe", "the Microsoft convention is already the default there"),
        ),
    ),
    _plain(
        "deducing_this",
        "c++",
        "struct $r { int a; int m(this $r &self); }; int $r::m(this $r &self) { return self.a; }",
        "struct $r { int a; long m(this $r &self); }; long $r::m(this $r &self) { return self.a; }",
        ("r", RETURN),
        std="c++23",
    ),
    _plain(
        "asm_label",
        "c",
        _ASM_NAME + 'int $f(int a) __asm__(NAME("$g")); int $f(int a) { return a; }',
        _ASM_NAME + 'long $f(int a) __asm__(NAME("$g")); long $f(int a) { return a; }',
        ("", RETURN),
    ),
    _plain(
        "alias",
        "c",
        'int $f(int a) { return a; } int $g(int) __attribute__((alias("$f")));',
        'long $f(int a) { return a; } long $g(int) __attribute__((alias("$f")));',
        ("f", RETURN),
    ),
    _plain(
        "ctor_param",
        "c++",
        "struct $r { $r(int, struct $b *); int a; }; struct $b { int x; }; $r::$r(int, $b *b) { a = b->x; }",
        "struct $r { $r(int, struct $b *); int a; }; struct $b { char y; int x; }; $r::$r(int, $b *b) { a = b->x; }",
        ("b", OFFSET | SIZE),
    ),
    _plain(
        "constexpr_var",
        "c++",
        "extern const int $v; constexpr int $v = 3;",
        "extern const float $v; constexpr float $v = 3;",
        ("v", VARIABLE),
        silent=(("clang13", "no entry for a constant folded into its initializer"),),
    ),
    _plain(
        "consteval_fn",
        "c++",
        "consteval int $h() { return 1; } int $f() { return $h(); }",
        "consteval int $h() { return 1; } long $f() { return $h(); }",
        ("f", RETURN),
        std="c++20",
    ),
    _plain(
        "concept_fn",
        "c++",
        "template <class T> concept $c = sizeof(T) > 1; auto $h($c auto x) { return x; }\nint $f(int a) { return $h(a); }",
        "template <class T> concept $c = sizeof(T) > 1; auto $h($c auto x) { return x; }\nlong $f(int a) { return $h(a); }",
        ("f", RETURN),
        std="c++20",
    ),
    _plain(
        "struct_binding",
        "c++",
        "struct $r { int a; int b; }; int $f($r r) { auto [x, y] = r; return x + y; }",
        "struct $r { int b; int a; }; int $f($r r) { auto [x, y] = r; return x + y; }",
        ("r", OFFSET),
    ),
    _plain(
        "volatile_ret",
        "c",
        "volatile int *$f(void) { return 0; }",
        "volatile long *$f(void) { return 0; }",
        ("f", RETURN),
    ),
    _plain(
        "many_params",
        "c",
        "int $f(int a, int b, int c, int d, int e, int f, int g, float h) { return a; }",
        "int $f(int a, int b, int c, int d, int e, int f, int g, double h) { return a; }",
        ("f", PARAMS),
    ),
    _plain(
        "anon_ns_type",
        "c++",
        "namespace { struct $h { int a; }; } int $f(int a) { $h h{a}; return h.a; }",
        "namespace { struct $h { long a; }; } int $f(int a) { $h h{a}; return (int)h.a; }",
    ),
    _plain(
        "using_decl",
        "c++",
        "namespace $n { struct T { int a; int b; }; } using $n::T; int $f($n::T *t) { return t->a; }",
        "namespace $n { struct T { int b; int a; }; } using $n::T; int $f($n::T *t) { return t->a; }",
        ("n", OFFSET),
        silent=_NO_NAMESPACE,
    ),
    _plain(
        "exception_type",
        "c++",
        "struct $r { int a; int b; }; void $f() { throw $r{1, 2}; }",
        "struct $r { int b; int a; }; void $f() { throw $r{1, 2}; }",
        ("r", OFFSET),
        silent=(
            ("gcc", "a type used only in a throw expression has no DIE"),
            ("macho", "dsymutil drops a type no kept entry refers to"),
        ),
    ),
    _plain(
        "exception_object",
        "c++",
        "struct $r { int a; int b; }; void $f() { $r x{1, 2}; throw x; }",
        "struct $r { int b; int a; }; void $f() { $r x{1, 2}; throw x; }",
        ("r", OFFSET),
        silent=tuple(
            (f"dsym-arm64{version}", "Apple's arm64 ABI hides the typeinfo")
            for version in (4, 5)
        ),
    ),
    _plain(
        "internal_func",
        "c",
        "static int $h(int a) { return a; } int $f(int a) { return $h(a); }",
        "static long $h(long a) { return a; } int $f(int a) { return (int)$h(a); }",
    ),
    _plain(
        "local_static",
        "c",
        "int $f(void) { static int n; return n++; }",
        "int $f(void) { static int n; static int k; return n++ + k; }",
    ),
    _plain(
        "param_renamed",
        "c",
        "int $f(int a) { return a; }",
        "int $f(int b) { return b; }",
    ),
    _plain(
        "ptr_incomplete",
        "c",
        "struct $o; void *$f(struct $o *p) { return p; }",
        "struct $o; void *$f(struct $o *p) { return (char *)p; }",
    ),
    _plain(
        "noreturn",
        "c",
        "_Noreturn void $f(void) { for (;;) ; }",
        "_Noreturn void $f(void) { for (;;) { } }",
    ),
)

#: Method qualifiers live in the mangled name, so the edit shows at the symbol;
#: these rows fix that DWARF pairs them instead of adding noise.
_QUALIFIERS: tuple[Construct, ...] = (
    _plain(
        "method_const",
        "c++",
        "struct $r { int m(); int a; }; int $r::m() { return a; }",
        "struct $r { int m() const; int a; }; int $r::m() const { return a; }",
        ("r", _one("FUNC_CV_CHANGED", "FUNC_REMOVED")),
    ),
    _plain(
        "method_ref",
        "c++",
        "struct $r { int m() &; int a; }; int $r::m() & { return a; }",
        "struct $r { int m() &&; int a; }; int $r::m() && { return a; }",
        ("r", _one("FUNC_REF_QUAL_CHANGED", "FUNC_REMOVED")),
    ),
    _plain(
        "func_removed",
        "c",
        "int $f(void) { return 1; } int $g(void) { return 2; }",
        "int $f(void) { return 1; }",
        ("g", _one("FUNC_REMOVED")),
    ),
    _plain(
        "var_removed",
        "c",
        "int $a = 1; int $b = 2;",
        "int $a = 1;",
        ("b", _one("VAR_REMOVED")),
    ),
    _plain(
        "func_deleted",
        "c++",
        "struct $r { int m(int); int n(); }; int $r::m(int a) { return a; } int $r::n() { return 1; }",
        "struct $r { int m(int) = delete; int n(); }; int $r::n() { return 1; }",
        ("r", _one("FUNC_DELETED_DWARF", "FUNC_DELETED", "FUNC_REMOVED")),
    ),
)

CONSTRUCTS: tuple[Construct, ...] = tuple(
    c
    for c in (
        *_BASE_TYPES,
        *_DERIVED_TYPES,
        *_RECORDS,
        *_DECLARATIONS,
        *_QUALIFIERS,
    )
)
CONSTRUCT_BY_NAME = {c.name: c for c in CONSTRUCTS}
