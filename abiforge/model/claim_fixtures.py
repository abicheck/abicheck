# SPDX-License-Identifier: Apache-2.0
"""Small old/new library pairs, one ABI property family per pair.

Each pair says how to build two libraries and nothing about the answer. The
expected facts come from binutils and the compiler (``run/claim_observers``),
so an entry here cannot bless a wrong report. ``unchanged`` pairs are the
controls: their observers must find no change either.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Side:
    header: str
    source: str
    version_script: str = ""
    #: Further translation units, and compiler flags of the whole build.
    more_sources: tuple[str, ...] = ()
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Pair:
    name: str
    family: str
    old: Side
    new: Side
    lang: str = "c"
    unchanged: bool = False

    @property
    def suffix(self) -> str:
        return "hpp" if self.lang == "c++" else "h"


def _record(fields: str, tag: str = "struct", attribute: str = "") -> Side:
    header = (
        f"{tag} {attribute} Rec {{ {fields} }};\n"
        f"int touch({tag} Rec *r);\nextern int anchor;\n"
    )
    return Side(
        header, f"int touch({tag} Rec *r) {{ return r != 0; }}\nint anchor = 1;\n"
    )


def _function(declaration: str, body: str = "return 0;", types: str = "") -> Side:
    return Side(
        f"{types}{declaration};\nextern int anchor;\n",
        f"{declaration} {{ {body} }}\nint anchor = 1;\n",
    )


def _symbols(definitions: str, script: str = "", header: str | None = None) -> Side:
    return Side(
        header if header is not None else "int kept(void);\nextern int anchor;\n",
        definitions,
        script,
    )


_KEPT = "int kept(void) { return 1; }\nint anchor = 1;\n"
_BOTH = "int kept(void);\nint gone(void);\nextern int anchor;\n"
_BOTH_VARS = "int kept(void);\nextern int anchor;\nextern int extra;\n"
_GONE = _KEPT + "int gone(void) { return 2; }\n"


def _cxx(header: str, source: str) -> Side:
    return Side(header, source)


_POLY = (
    "namespace n {{ struct Mix {{ int m; virtual void mix(); }};\n"
    "struct Base {{ int b; {virtuals} }};\n"
    "struct D : {bases} {{ int d; void own(); }}; }}\n"
    "int use(n::D *, n::Base *);\n"
)


def _poly(virtuals: str, bases: str, extra: str = "") -> Side:
    return Side(
        _POLY.format(virtuals=virtuals, bases=bases),
        "void n::Mix::mix() {}\nvoid n::Base::f() {}\nvoid n::D::own() {}\n"
        # G++ describes D in DWARF only where its vtable is emitted.
        f"n::D made;\nint use(n::D *, n::Base *) {{ return 0; }}\n{extra}",
    )


_F = "virtual void f();"
_FG = "virtual void f(); virtual void g();"
_GF = "virtual void g(); virtual void f();"
_G = "void n::Base::g() {}\n"


def pairs() -> tuple[Pair, ...]:
    """Every pair, changed ones first, then the same inputs held constant."""
    plain = _record("char a; int b; int c;")
    changed = [
        Pair(
            "record_insert", "record", plain, _record("char a; long x; int b; int c;")
        ),
        Pair("record_append", "record", plain, _record("char a; int b; int c; int d;")),
        Pair("record_remove", "record", plain, _record("char a; int c;")),
        Pair(
            "record_swap",
            "record",
            _record("int b; long c;"),
            _record("long c; int b;"),
        ),
        Pair("record_widen", "record", plain, _record("char a; long b; int c;")),
        Pair(
            "record_pack",
            "record",
            plain,
            _record("char a; int b; int c;", attribute="__attribute__((packed))"),
        ),
        Pair(
            "record_align",
            "record",
            plain,
            _record("char a; int b; int c;", attribute="__attribute__((aligned(16)))"),
        ),
        Pair(
            "record_pad",
            "record",
            _record("char a; int b;"),
            _record("char a; char p; int b;"),
        ),
        Pair(
            "bitfield_width",
            "record",
            _record("unsigned a:3; unsigned b:5; int c;"),
            _record("unsigned a:4; unsigned b:5; int c;"),
        ),
        Pair(
            "record_nested",
            "record",
            _record("struct In { char q; } in; int b;"),
            _record("struct In { char q; long z; } in; int b;"),
        ),
        Pair(
            "array_extent",
            "record",
            _record("int a[3]; int b;"),
            _record("int a[4]; int b;"),
        ),
        Pair(
            "union_grow",
            "record",
            _record("int i; char c;", "union"),
            _record("int i; char c; double d;", "union"),
        ),
        Pair(
            "union_shrink",
            "record",
            _record("int i; double d;", "union"),
            _record("int i;", "union"),
        ),
        Pair(
            "enum_value",
            "enum",
            _function(
                "int e(enum Color c)", types="enum Color { RED = 0, BLUE = 1 };\n"
            ),
            _function(
                "int e(enum Color c)", types="enum Color { RED = 0, BLUE = 2 };\n"
            ),
        ),
        Pair(
            "enum_remove",
            "enum",
            _function(
                "int e(enum Color c)", types="enum Color { RED = 0, BLUE = 1 };\n"
            ),
            _function("int e(enum Color c)", types="enum Color { RED = 0 };\n"),
        ),
        Pair(
            "enum_add",
            "enum",
            _function("int e(enum Color c)", types="enum Color { RED = 0 };\n"),
            _function(
                "int e(enum Color c)", types="enum Color { RED = 0, BLUE = 1 };\n"
            ),
        ),
        Pair(
            "enum_wide",
            "enum",
            _function(
                "int e(enum Color c)", types="enum Color { RED = 0, TOP = 1 };\n"
            ),
            _function(
                "int e(enum Color c)",
                types="enum Color { RED = 0, TOP = 0x100000000 };\n",
            ),
        ),
        Pair(
            "union_retype",
            "record",
            _record("int i; int d;", "union"),
            _record("int i; float d;", "union"),
        ),
        Pair(
            "symbol_strengthen",
            "symbol",
            _symbols(
                _KEPT + "__attribute__((weak)) int gone(void) { return 2; }\n",
                header=_BOTH,
            ),
            _symbols(_GONE, header=_BOTH),
        ),
        Pair(
            "object_remove",
            "symbol",
            _symbols(_KEPT + "int extra = 3;\n", header=_BOTH_VARS),
            _symbols(_KEPT),
        ),
        Pair(
            "object_add",
            "symbol",
            _symbols(_KEPT),
            _symbols(_KEPT + "int extra = 3;\n", header=_BOTH_VARS),
        ),
        Pair(
            "object_hide",
            "symbol",
            _symbols(_KEPT + "int extra = 3;\n", header=_BOTH_VARS),
            _symbols(
                _KEPT + '__attribute__((visibility("hidden"))) int extra = 3;\n',
                header=_BOTH_VARS,
            ),
        ),
        Pair(
            "const_object_size",
            "symbol",
            _symbols(
                _KEPT + "const int table[2] = {1};\n",
                header="int kept(void);\nextern int anchor;\nextern const int table[];\n",
            ),
            _symbols(
                _KEPT + "const int table[4] = {1};\n",
                header="int kept(void);\nextern int anchor;\nextern const int table[];\n",
            ),
        ),
        Pair(
            "undeclared_remove",
            "symbol",
            _symbols(_GONE + "int extra = 3;\n"),
            _symbols(_KEPT),
        ),
        Pair(
            "undeclared_add",
            "symbol",
            _symbols(_KEPT),
            _symbols(_GONE + "int extra = 3;\n"),
        ),
        Pair(
            "method_virtual",
            "cxx",
            _poly(_F + " void g();", "Base", _G),
            _poly(_FG, "Base", _G),
            "c++",
        ),
        Pair(
            "polymorphic_field",
            "cxx",
            _poly(_F, "Base"),
            _poly(_F + " int extra;", "Base"),
            "c++",
        ),
        Pair("symbol_remove", "symbol", _symbols(_GONE, header=_BOTH), _symbols(_KEPT)),
        Pair("symbol_add", "symbol", _symbols(_KEPT), _symbols(_GONE, header=_BOTH)),
        Pair(
            "symbol_hide",
            "symbol",
            _symbols(_GONE, header=_BOTH),
            _symbols(
                _KEPT
                + '__attribute__((visibility("hidden"))) int gone(void) { return 2; }\n',
                header=_BOTH,
            ),
        ),
        Pair(
            "symbol_weaken",
            "symbol",
            _symbols(_GONE, header=_BOTH),
            _symbols(
                _KEPT + "__attribute__((weak)) int gone(void) { return 2; }\n",
                header=_BOTH,
            ),
        ),
        Pair(
            "symbol_protect",
            "symbol",
            _symbols(_GONE, header=_BOTH),
            _symbols(
                _KEPT
                + '__attribute__((visibility("protected"))) int gone(void) { return 2; }\n',
                header=_BOTH,
            ),
        ),
        Pair(
            "version_move",
            "symbol",
            _symbols(_KEPT, "V1 { global: kept; anchor; local: *; };\n"),
            _symbols(
                _KEPT, "V1 { global: anchor; local: *; };\nV2 { global: kept; } V1;\n"
            ),
        ),
        Pair(
            "version_drop",
            "symbol",
            _symbols(
                _GONE,
                "V1 { global: kept; anchor; };\nV2 { global: gone; } V1;\n",
                _BOTH,
            ),
            _symbols(_KEPT, "V1 { global: kept; anchor; local: *; };\n"),
        ),
        Pair(
            "alias_remove",
            "symbol",
            _symbols(
                _KEPT + 'int gone(void) __attribute__((alias("kept")));\n', header=_BOTH
            ),
            _symbols(_KEPT),
        ),
        Pair(
            "object_size",
            "symbol",
            _symbols(
                "int kept(void) { return 1; }\nint anchor[2] = {1};\n",
                header="int kept(void);\nextern int anchor[2];\n",
            ),
            _symbols(
                "int kept(void) { return 1; }\nint anchor[4] = {1};\n",
                header="int kept(void);\nextern int anchor[4];\n",
            ),
        ),
        Pair(
            "param_add",
            "function",
            _function("int f(int a)"),
            _function("int f(int a, int b)"),
        ),
        Pair(
            "param_drop",
            "function",
            _function("int f(int a, int b)"),
            _function("int f(int a)"),
        ),
        Pair(
            "param_widen",
            "function",
            _function("int f(int a)"),
            _function("int f(long a)"),
        ),
        Pair(
            "param_depth",
            "function",
            _function("int f(int *a)"),
            _function("int f(int **a)"),
        ),
        Pair(
            "param_class",
            "function",
            _function("int f(int a)"),
            _function("int f(double a)"),
        ),
        Pair(
            "return_widen",
            "function",
            _function("int f(int a)"),
            _function("long f(int a)"),
        ),
        Pair(
            "return_depth",
            "function",
            _function("int *f(int a)"),
            _function("int **f(int a)"),
        ),
        Pair(
            "variadic_add",
            "function",
            _function("int f(int a)"),
            _function("int f(int a, ...)"),
        ),
        Pair(
            "variadic_drop",
            "function",
            _function("int f(int a, ...)"),
            _function("int f(int a)"),
        ),
        Pair(
            "return_memory",
            "function",
            _function(
                "struct P f(int a)",
                "struct P p = {0}; return p;",
                "struct P { long x[2]; };\n",
            ),
            _function(
                "struct P f(int a)",
                "struct P p = {0}; return p;",
                "struct P { long x[3]; };\n",
            ),
        ),
        Pair("vtable_append", "cxx", _poly(_F, "Base"), _poly(_FG, "Base", _G), "c++"),
        Pair(
            "vtable_reorder",
            "cxx",
            _poly(_FG, "Base", _G),
            _poly(_GF, "Base", _G),
            "c++",
        ),
        Pair("vtable_remove", "cxx", _poly(_FG, "Base", _G), _poly(_F, "Base"), "c++"),
        Pair("base_add", "cxx", _poly(_F, "Base"), _poly(_F, "Base, Mix"), "c++"),
        Pair(
            "base_order", "cxx", _poly(_F, "Base, Mix"), _poly(_F, "Mix, Base"), "c++"
        ),
        Pair(
            "base_virtual", "cxx", _poly(_F, "Base"), _poly(_F, "virtual Base"), "c++"
        ),
        Pair(
            "overload_param",
            "cxx",
            _cxx(
                "namespace n { int f(int); int f(long); }\n",
                "int n::f(int) { return 1; }\nint n::f(long) { return 2; }\n",
            ),
            _cxx(
                "namespace n { int f(int); int f(double); }\n",
                "int n::f(int) { return 1; }\nint n::f(double) { return 2; }\n",
            ),
            "c++",
        ),
        Pair(
            "layout_and_signature",
            "cxx",
            _cxx(
                "namespace n { struct R { int a; }; int f(R *); int g(R *); }\n",
                "int n::f(R *) { return 1; }\nint n::g(R *) { return 1; }\n",
            ),
            _cxx(
                "namespace n { struct R { int z; int a; }; int f(R **); int g(R *); }\n",
                "int n::f(R **) { return 1; }\nint n::g(R *) { return 1; }\n",
            ),
            "c++",
        ),
        Pair(
            "layout_and_arity",
            "function",
            _function("int f(struct R *r)", types="struct R { int a; };\n"),
            _function(
                "int f(struct R *r, int n)", types="struct R { int z; int a; };\n"
            ),
        ),
    ]
    controls = [
        replace(p, name=f"{p.name}_same", new=p.old, unchanged=True)
        for p in changed
        if p.name
        in {
            "record_insert",
            "bitfield_width",
            "union_grow",
            "enum_value",
            "version_move",
            "return_memory",
            "vtable_reorder",
            "base_virtual",
        }
    ]
    return (*changed, *controls)
