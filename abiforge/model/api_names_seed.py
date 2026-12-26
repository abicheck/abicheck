"""The ``cxx_names`` seed: what a C++ public header lets a client *write*.

Every fixture here leaves the library's exports alone or nearly so, and
changes which names, overloads, templates or constant expressions the header
offers. A fixture is one role (``nm.<name>``) with its baseline text, plus the
client line that uses it. Gated (``nm.gate``): only
``abiforge.operators.api_names`` edits it.

Language features newer than C++11 are guarded with ``__cplusplus``, so one
baseline builds under every standard and an operator names the range its own
edit needs.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Fixture:
    """One declaration group and the client statement that needs its old form."""

    construct: str
    header: str
    client: str
    source: str = ""
    #: The first standard the fixture exists in (``__cplusplus`` value).
    since: int = 201103
    #: Client text that must sit at namespace scope.
    client_decl: str = ""


def guarded(text: str, since: int) -> str:
    if since <= 201103 or not text:
        return text
    return f"#if __cplusplus >= {since}\n{text}\n#endif"


FIXTURES: dict[str, Fixture] = {
    # -- using-declarations, directives, namespace aliases
    "using": Fixture(
        "using_declaration",
        "struct NmUb { int g(int v); };\n"
        "struct NmUd : NmUb { using NmUb::g; int g(const char *s); };",
        "NmUd ud; r += ud.g(3);",
        "int NmUb::g(int v) { return v; }\n"
        "int NmUd::g(const char *s) { return s != 0; }",
    ),
    "inherit": Fixture(
        "using_declaration",
        "struct NmIb { explicit NmIb(int v); int v; };\n"
        "struct NmId : NmIb { using NmIb::NmIb; };",
        "NmId id(4); r += id.v;",
        "NmIb::NmIb(int n) : v(n) {}",
    ),
    "nsusing": Fixture(
        "using_declaration",
        "namespace nm_src { struct Tok { int v; }; }\n"
        "namespace nm_dst { using nm_src::Tok; }",
        "nm_dst::Tok tok = {5}; r += tok.v;",
    ),
    "directive": Fixture(
        "using_declaration",
        "namespace nm_v1 { inline int nm_dir() { return 6; } }\n"
        "namespace nm_api { using namespace nm_v1; }",
        "r += nm_api::nm_dir();",
    ),
    "alias": Fixture(
        "using_declaration",
        "namespace nm_impl { struct Al { int v; }; }\n"
        "namespace nm_other { struct Bl { int v; }; }\nnamespace nm_al = nm_impl;",
        "nm_al::Al al = {7}; r += al.v;",
    ),
    # -- overload sets
    "hide": Fixture(
        "class",
        "struct NmHb { int g(int v); };\nstruct NmHd : NmHb { int z; };",
        "NmHd hd; r += hd.g(2);",
        "int NmHb::g(int v) { return v; }",
    ),
    "deleted": Fixture(
        "class",
        "struct NmDl { int g(double v); };",
        "NmDl dl; r += dl.g(3);",
        "int NmDl::g(double v) { return (int)v; }",
    ),
    "moves": Fixture(
        "class",
        "struct NmMvPart { NmMvPart(); NmMvPart(const NmMvPart &); "
        "NmMvPart(NmMvPart &&); ~NmMvPart(); int v; };\n"
        "struct NmMv { NmMvPart part; };",
        "NmMv mv; NmMv mw(static_cast<NmMv &&>(mv)); r += mw.part.v;",
        "NmMvPart::NmMvPart() : v(1) {}\nNmMvPart::NmMvPart(const NmMvPart &) : v(1) {}\n"
        "NmMvPart::NmMvPart(NmMvPart &&) : v(1) {}\nNmMvPart::~NmMvPart() {}",
    ),
    "cookie": Fixture(
        "class",
        "void *nm_take(decltype(sizeof(0)) n); void nm_free(void *p); int nm_freed();\n"
        "struct NmCk { int v; static void *operator new[](decltype(sizeof(0)) n) "
        "{ return nm_take(n); } static void operator delete[](void *p) "
        "{ nm_free(p); } };\nNmCk *nm_cks(int n);",
        "NmCk *cks = nm_cks(3); r += cks[2].v; delete[] cks; r += 10 * nm_freed();",
        # nm_free reports whether it was handed the address operator new returned.
        "static void *nm_block;\nstatic int nm_ok;\n"
        "void nm_free(void *p) { nm_ok = p == nm_block; }\n"
        "int nm_freed() { return nm_ok; }\n"
        "void *nm_take(decltype(sizeof(0)) n) { return nm_block = ::operator new(n); }\n"
        "NmCk *nm_cks(int n) { NmCk *p = new NmCk[n]; p[n - 1].v = 2; return p; }",
    ),
    "dtor": Fixture(
        "class",
        "struct NmDt { NmDt(); ~NmDt(); int v; };",
        "NmDt dt; r += dt.v + 10 * noexcept(dt.~NmDt());",
        "NmDt::NmDt() : v(1) {}\nNmDt::~NmDt() {}",
    ),
    # -- access
    "faccess": Fixture(
        "struct",
        "struct NmFa { NmFa(); int seen; private: int kept; };",
        "NmFa fa; r += fa.seen;",
        "NmFa::NmFa() : seen(1), kept(2) { (void)kept; }",
    ),
    "maccess": Fixture(
        "class",
        "struct NmMa { NmMa(); int v; private: int tune(int n); };",
        "NmMa ma; r += ma.v;",
        "NmMa::NmMa() : v(1) {}\nint NmMa::tune(int n) { return n; }",
    ),
    "pointee": Fixture(
        "struct",
        "struct NmPt { int *data; };",
        "int cell = 1; NmPt pt; pt.data = &cell; *pt.data = 4; r += cell;",
    ),
    # -- attributes, constant evaluation, static assertions
    "attribute": Fixture(
        "function",
        "int nm_attr(int v);",
        "r += nm_attr(2);",
        "int nm_attr(int v) { return v; }",
    ),
    "constexpr": Fixture(
        "inline_function",
        "inline constexpr int nm_cube(int v) { return v * v * v; }",
        'static_assert(nm_cube(3) == 27, ""); r += nm_cube(2);',
    ),
    "enumsign": Fixture(
        "enum_class",
        "enum class NmSg : signed char { ZERO = 0, ONE = 1 };\nint nm_sign(NmSg v);",
        "r += nm_sign(static_cast<NmSg>(-1));",
        "int nm_sign(NmSg v) { return static_cast<int>(v); }",
    ),
    "assert": Fixture(
        "template",
        'template <class T> struct NmSa { static_assert(sizeof(T) > 2, ""); T v; };',
        "NmSa<long long> sa = {3}; r += (int)sa.v;",
    ),
    # -- templates no translation unit of the library instantiates
    "ftmpl": Fixture(
        "template",
        "template <class T> T nm_twice(T v) { return v + v; }",
        "r += nm_twice(4);",
    ),
    "atmpl": Fixture(
        "template",
        "template <class T> using NmPtr = T *;",
        "int at = 3; NmPtr<int> ap = &at; r += *ap;",
    ),
    "ctmpl": Fixture(
        "template",
        "template <class T> struct NmBox { T v; int size() const { return 1; } };",
        "const NmBox<int> cb = {2}; r += cb.size() + cb.v;",
    ),
    "named": Fixture(
        "template",
        "template <class T> struct NmHeld { T v; };\nint nm_held(NmHeld<int> *h);",
        "NmHeld<int> hd2 = {6}; r += nm_held(&hd2);",
        "int nm_held(NmHeld<int> *h) { return h->v; }",
    ),
    "vtmpl": Fixture(
        "template",
        "template <class T> inline constexpr int nm_width = 1;\n"
        "static_assert(nm_width<int *> > 0);",
        "static_assert(nm_width<int> == 1);",
        since=201703,
    ),
    "friendt": Fixture(
        "class",
        "template <class T> struct NmReader;\n"
        "struct NmFr { NmFr(); private: int v; template <class> friend struct NmReader; };",
        "NmFr fr; r += NmReader<int>::read(fr);",
        "NmFr::NmFr() : v(3) {}",
        client_decl="template <class T> struct NmReader "
        "{ static int read(NmFr &f) { return f.v; } };",
    ),
    "guide": Fixture(
        "template",
        "template <class T> struct NmGd { T v; };\nNmGd(int) -> NmGd<int>;",
        "NmGd gd{1}; r += static_cast<int>(gd.v);",
        since=201703,
    ),
    "concept": Fixture(
        "concept",
        "template <class T> concept NmSized = sizeof(T) > 2;",
        "static_assert(NmSized<int>);",
        since=202002,
    ),
    "explicit": Fixture(
        "class",
        "template <class T> struct NmEx { explicit(sizeof(T) > 4) NmEx(T n) : v(n) {} T v; };",
        "NmEx<int> ex(1); NmEx<int> ey = 1; r += ex.v + ey.v;",
        since=202002,
    ),
    "designated": Fixture(
        "no_unique_address",
        "struct NmEa {}; struct NmEb {};\n"
        "struct NmPk { [[no_unique_address]] NmEa a; [[no_unique_address]] NmEb b; int v; };",
        "NmPk pk{.a = {}, .b = {}, .v = 7}; r += pk.v;",
        since=202002,
    ),
    "constinit": Fixture(
        "tls_variable",
        "extern constinit thread_local int nm_tls;",
        "r += nm_tls;",
        "constinit thread_local int nm_tls = 3;",
        since=202002,
    ),
}

GATE = "nm.gate"
ROLES: dict[str, tuple[str, str]] = {
    GATE: ("", ""),
    "nm.anchor": ("int nm_anchor(int v);", "int nm_anchor(int v) { return v; }"),
    **{
        f"nm.{name}": (guarded(f.header, f.since), guarded(f.source, f.since))
        for name, f in FIXTURES.items()
    },
}

HEADER: tuple[str, ...] = (
    "#ifndef EDIT_SEED_NM_HPP",
    "#define EDIT_SEED_NM_HPP",
    "#pragma GCC visibility push(default)",
    *(f"@@{role}@@" for role in ROLES if role != GATE),
    "#pragma GCC visibility pop",
    "#endif",
)
SOURCE: tuple[str, ...] = (
    '#include "edit_seed.h"',
    *(f"@@{role}@@" for role in ROLES if role != GATE),
)
CONSTRUCTS: dict[str, str] = {
    "nm.anchor": "function",
    **{f"nm.{name}": f.construct for name, f in FIXTURES.items()},
}


def _client_part(f: Fixture, text: str) -> str:
    """*text* where the client's standard has the fixture and, when the fixture
    needs a definition, the library's standard has it too."""
    if f.source and f.since > 201103 and text:
        text = f"#if EDIT_LIBRARY_STD >= {f.since // 100}\n{text}\n#endif"
    return guarded(text, f.since)


#: One client per fixture, so an edit breaks only the client that uses it.
CLIENTS: dict[str, str] = {
    name: '#include "edit_seed.h"\n#include <cstdio>\n'
    + _client_part(f, f.client_decl)
    + "\nint main() {\n  int r = nm_anchor(0);\n"
    + _client_part(f, f.client)
    + '\n  std::printf("r=%d\\n", r);\n  return 0;\n}\n'
    for name, f in FIXTURES.items()
}
