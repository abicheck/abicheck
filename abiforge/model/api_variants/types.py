"""The operand types of the API variants, and how each is written and read.

One ``VType`` per category the language or the System V psABI treats apart:
each integer width and sign, the character kinds, the floating kinds, a
vector, the enum kinds, each pointer and reference kind, an array, and the
class kinds that travel in integer registers, in SSE registers, in memory and
by address. ``formal/lean/AbiLean/ApiVariants/Types.lean`` states the size,
the register class and the conversions of the same names; gcc and clang judge
both (``abiforge.run.api_variants``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

CXX = ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26")
C = ("c11", "c17", "c23")
STDS = (*C, *CXX)


def lang(std: str) -> str:
    return "c++" if std.startswith("c++") else "c"


@dataclass(frozen=True)
class VType:
    name: str
    #: The declarator, ``{}`` standing for the declared name.
    decl: str
    #: An initializer of the test value, and an expression that is 1 for an
    #: object ``{}`` which holds it.
    value: str
    holds: str
    #: Public declarations the type needs.
    header: str = ""
    #: What both programs define for themselves: objects a pointer points to.
    defs: str = ""
    #: The first C and the first C++ standard that has it; ``""``: none.
    c: str = "c11"
    cxx: str = "c++11"
    #: ``struct X`` for a type whose elaborated spelling differs from its name.
    elaborated: str = ""
    size: int = 0
    align: int = 0
    category: str = "integer"
    #: ``&`` or ``&&`` for a reference, whatever its spelling.
    bind: str = ""

    def declare(self, name: str) -> str:
        return self.decl.replace("{}", name)

    def test(self, expr: str) -> str:
        return self.holds.replace("{}", expr)

    def exists(self, std: str) -> bool:
        first = self.cxx if lang(std) == "c++" else self.c
        return bool(first) and STDS.index(std) >= STDS.index(first)

    @property
    def unit(self) -> str:
        """The type with no declared name."""
        return self.decl.replace("{}", "").strip()


def _num(
    name: str, spelled: str, value: str, size: int, category: str = "integer", **kw: str
) -> VType:
    return VType(
        name,
        spelled + " {}",
        value,
        f"({{}} == {value})",
        size=size,
        align=size,
        category=category,
        **kw,  # type: ignore[arg-type]
    )


_CELL = "static int v_cell = 7;"
_HAS = (
    "struct VHas { int v; int w; int get(int k) const { return v + k; } "
    "int half(double k) const { return v + (int)(k / 2); } };"
)
_HASD = "static VHas v_has = {7, 9};"

_ALL = (
    _num("schar", "signed char", "-7", 1),
    _num("char", "char", "7", 1, "character"),
    _num("uchar", "unsigned char", "7", 1),
    _num("short", "short", "-7", 2),
    _num("ushort", "unsigned short", "7", 2),
    _num("int", "int", "-7", 4),
    _num("uint", "unsigned int", "7", 4),
    _num("long", "long", "-7", 8),
    _num("ulong", "unsigned long", "7", 8),
    _num("llong", "long long", "-7", 8),
    _num("ullong", "unsigned long long", "7", 8),
    _num("bool", "bool", "true", 1, "bool", header="@bool"),
    _num("wchar", "wchar_t", "7", 4, "character", header="#include <stddef.h>"),
    _num("char8", "char8_t", "7", 1, "character", c="", cxx="c++20"),
    _num("char16", "char16_t", "7", 2, "character", header="@uchar"),
    _num("char32", "char32_t", "7", 4, "character", header="@uchar"),
    _num("float", "float", "7", 4, "floating"),
    _num("double", "double", "7", 8, "floating"),
    _num("ldouble", "long double", "7", 16, "floating"),
    _num("int128", "__int128", "-7", 16, "int128"),
    _num("uint128", "unsigned __int128", "7", 16, "int128"),
    VType(
        "vector",
        "VVec {}",
        "{7, 7, 7, 7}",
        "({}[3] == 7)",
        "typedef float VVec __attribute__((vector_size(16)));",
        size=16,
        align=16,
        category="vector",
    ),
    VType(
        "enum",
        "enum VColor {}",
        "V_BLUE",
        "({} == V_BLUE)",
        "enum VColor { V_RED = 1, V_BLUE = 7 };",
        size=4,
        align=4,
        elaborated="enum VColor {}",
        category="enum",
    ),
    VType(
        "enum_fixed",
        "enum VTiny {}",
        "V_LAST",
        "({} == V_LAST)",
        "enum VTiny : unsigned char { V_FIRST = 1, V_LAST = 7 };",
        size=1,
        align=1,
        c="c23",
        elaborated="enum VTiny {}",
        category="enum",
    ),
    VType(
        "enum_class",
        "VMode {}",
        "VMode::last",
        "({} == VMode::last)",
        "enum class VMode { first = 1, last = 7 };",
        size=4,
        align=4,
        c="",
        elaborated="enum VMode {}",
        category="enum",
    ),
    VType(
        "ptr",
        "int *{}",
        "&v_cell",
        "(*{} == 7)",
        defs=_CELL,
        size=8,
        align=8,
        category="pointer",
    ),
    VType(
        "ptr_const",
        "const int *{}",
        "&v_cell",
        "(*{} == 7)",
        defs=_CELL,
        size=8,
        align=8,
        category="pointer",
    ),
    VType(
        "ptr_void",
        "void *{}",
        "&v_cell",
        "(*(int *){} == 7)",
        defs=_CELL,
        size=8,
        align=8,
        category="pointer",
    ),
    VType(
        "handle",
        "struct VNode *{}",
        "(struct VNode *)&v_cell",
        "(*(int *){} == 7)",
        "struct VNode;",
        _CELL,
        size=8,
        align=8,
        elaborated="struct VNode *{}",
        category="pointer",
    ),
    VType(
        "ref",
        "int &{}",
        "v_cell",
        "({} == 7)",
        defs=_CELL,
        c="",
        size=8,
        align=8,
        category="reference",
        bind="&",
    ),
    VType(
        "ref_const",
        "const int &{}",
        "v_cell",
        "({} == 7)",
        defs=_CELL,
        c="",
        size=8,
        align=8,
        category="reference",
        bind="&",
    ),
    VType(
        "rref",
        "int &&{}",
        "static_cast<int &&>(v_cell)",
        "({} == 7)",
        defs=_CELL,
        c="",
        size=8,
        align=8,
        category="reference",
        bind="&&",
    ),
    VType(
        "fnptr",
        "int (*{})(int)",
        "v_same",
        "({}(7) == 7)",
        defs="static int v_same(int v) { return v; }",
        size=8,
        align=8,
        category="pointer to function",
    ),
    VType(
        "memobj",
        "int VHas::*{}",
        # Not the first member: that one's offset is zero, as empty memory is.
        "&VHas::w",
        "(v_has.*{} == 9)",
        _HAS,
        _HASD,
        c="",
        size=8,
        align=8,
        category="pointer to member",
    ),
    VType(
        "memfn",
        "int (VHas::*{})(int) const",
        "&VHas::get",
        "((v_has.*{})(1) == 8)",
        _HAS,
        _HASD,
        c="",
        size=16,
        align=8,
        category="pointer to member",
    ),
    VType(
        "nullptr",
        "decltype(nullptr) {}",
        "nullptr",
        "({} == nullptr)",
        c="",
        size=8,
        align=8,
        category="pointer",
    ),
    VType(
        "array",
        "int {}[2]",
        "{7, 7}",
        "({}[1] == 7)",
        size=8,
        align=4,
        category="array",
    ),
    VType(
        "small",
        "struct VSmall {}",
        # Two values: a client that reads the wrong member must see it.
        "{7, 9}",
        "({}.b == 9)",
        "struct VSmall { int a; int b; };",
        size=8,
        align=4,
        elaborated="struct VSmall {}",
        category="trivially copyable class",
    ),
    VType(
        "point",
        "struct VPoint {}",
        "{7, 7}",
        "({}.y == 7)",
        "struct VPoint { float x; float y; };",
        size=8,
        align=4,
        elaborated="struct VPoint {}",
        category="trivially copyable class",
    ),
    VType(
        "big",
        "struct VBig {}",
        "{{7, 7, 7}}",
        "({}.v[2] == 7)",
        "struct VBig { long v[3]; };",
        size=24,
        align=8,
        elaborated="struct VBig {}",
        category="trivially copyable class",
    ),
    VType(
        "union",
        "union VEither {}",
        "{7}",
        "({}.i == 7)",
        "union VEither { int i; float f; };",
        size=4,
        align=4,
        elaborated="union VEither {}",
        category="trivially copyable class",
    ),
    VType(
        "nontrivial",
        "VOwner {}",
        "VOwner(7)",
        "({}.v == 7)",
        "struct VOwner { explicit VOwner(int k) : v(k) {} "
        "VOwner(const VOwner &o) : v(o.v) {} ~VOwner() {} int v; };",
        c="",
        size=4,
        align=4,
        elaborated="struct VOwner {}",
        category="non-trivial class",
    ),
    VType(
        "instance",
        "VPack<int> {}",
        "{7}",
        "({}.item == 7)",
        "template <class V> struct VPack { V item; };",
        c="",
        size=4,
        align=4,
        elaborated="struct VPack<int> {}",
        category="template instance",
    ),
)

TYPES: dict[str, VType] = {t.name: t for t in _ALL}

#: Types that only stand as the new side of a retype: the same category with
#: another target or argument.
_NEW_ONLY = (
    replace(
        TYPES["ptr"],
        name="ptr_long",
        decl="long *{}",
        value="&v_wide",
        defs="static long v_wide = 7;",
    ),
    replace(
        TYPES["ptr_const"],
        name="ptr_const_long",
        decl="const long *{}",
        value="&v_wide",
        defs="static long v_wide = 7;",
    ),
    replace(
        TYPES["handle"],
        name="handle_other",
        decl="struct VOther *{}",
        value="(struct VOther *)&v_cell",
        header="struct VOther;",
        elaborated="struct VOther *{}",
    ),
    replace(
        TYPES["ref"],
        name="ref_long",
        decl="long &{}",
        value="v_wide",
        defs="static long v_wide = 7;",
    ),
    replace(
        TYPES["ref_const"],
        name="ref_const_long",
        decl="const long &{}",
        value="v_wide",
        defs="static long v_wide = 7;",
    ),
    replace(
        TYPES["rref"],
        name="rref_long",
        decl="long &&{}",
        value="static_cast<long &&>(v_wide)",
        defs="static long v_wide = 7;",
    ),
    replace(
        TYPES["fnptr"],
        name="fnptr_double",
        decl="int (*{})(double)",
        value="v_round",
        defs="static int v_round(double v) { return (int)v; }",
    ),
    replace(
        TYPES["memobj"],
        name="memobj_long",
        decl="long VWide::*{}",
        value="&VWide::v",
        holds="(v_wider.*{} == 7)",
        header="struct VWide { int w; long v; };",
        defs="static VWide v_wider = {9, 7};",
    ),
    replace(
        TYPES["memfn"],
        name="memfn_double",
        decl="int (VHas::*{})(double) const",
        value="&VHas::half",
        holds="((v_has.*{})(2.0) == 8)",
    ),
    replace(
        TYPES["array"],
        name="array_long",
        decl="long {}[2]",
        size=16,
        align=8,
    ),
    replace(
        TYPES["instance"],
        name="instance_long",
        decl="VPack<long> {}",
        elaborated="struct VPack<long> {}",
        size=8,
        align=8,
    ),
)
ALL_TYPES: dict[str, VType] = {**TYPES, **{t.name: t for t in _NEW_ONLY}}

_NUMERIC = ("integer", "character", "floating", "int128", "bool", "enum")


def valued_as(new: VType, old: VType) -> VType:
    """*new* holding the number *old* held, for a release that changes the type
    of a value and not the value."""
    if old.category not in _NUMERIC or new.category not in _NUMERIC:
        return new
    value = f"({new.unit}){old.value}"
    return replace(new, value=value, holds=f"({{}} == {value})")


#: Which type an edit makes of an operand, by what the edit is to do to its
#: size. A type absent from a row has no partner of that kind that a release
#: would plausibly pick, so the pair is not of the class.
GROWS = {
    "schar": "short", "char": "int", "uchar": "ushort", "short": "int",
    "ushort": "uint", "int": "long", "uint": "ulong", "long": "int128",
    "ulong": "uint128", "llong": "int128", "ullong": "uint128", "bool": "int",
    "wchar": "long", "char8": "char32", "char16": "char32", "char32": "ulong",
    "float": "double", "double": "ldouble", "enum": "long", "enum_fixed": "enum",
    "enum_class": "long", "array": "array_long",
    "small": "big", "point": "big", "union": "small", "nontrivial": "small",
    "instance": "instance_long",
}  # fmt: skip
SHRINKS = {
    "short": "schar", "ushort": "uchar", "int": "short", "uint": "ushort",
    "long": "int", "ulong": "uint", "llong": "int", "ullong": "uint",
    "wchar": "char16", "char16": "char", "char32": "char16", "double": "float",
    "ldouble": "double", "int128": "long", "uint128": "ulong", "enum": "enum_fixed",
    "enum_class": "uchar", "vector": "point", "big": "small", "small": "union",
    "point": "float", "memfn": "memobj",
}  # fmt: skip
SAME_SIZE = {
    "schar": "uchar", "char": "schar", "uchar": "bool", "short": "ushort",
    "ushort": "short", "int": "float", "uint": "int", "long": "double",
    "ulong": "long", "llong": "double", "ullong": "llong", "bool": "uchar",
    "wchar": "float", "char8": "uchar", "char16": "ushort", "char32": "float",
    "float": "int", "double": "long", "ldouble": "int128", "int128": "ldouble",
    "uint128": "vector", "vector": "ldouble", "enum": "int", "enum_fixed": "uchar",
    "enum_class": "int", "ptr": "ptr_long", "ptr_const": "ptr_const_long",
    "ptr_void": "ptr", "handle": "handle_other", "ref": "ref_long",
    "ref_const": "ref_const_long", "rref": "rref_long", "fnptr": "fnptr_double",
    "memobj": "memobj_long", "memfn": "memfn_double", "nullptr": "ptr_void",
    "small": "point", "point": "small", "union": "float", "nontrivial": "int",
    "instance": "int",
}  # fmt: skip
#: What a release most plausibly makes of a parameter, a result or an object.
RETYPE = {**SAME_SIZE, **SHRINKS, **GROWS}

__all__ = [
    "ALL_TYPES",
    "C",
    "CXX",
    "GROWS",
    "RETYPE",
    "SAME_SIZE",
    "SHRINKS",
    "STDS",
    "TYPES",
    "VType",
    "lang",
    "valued_as",
]
