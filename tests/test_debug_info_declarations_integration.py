"""What debug info alone establishes about functions, variables and scopes.

Each case is one library edit, built by GCC with ``-g`` and compared without
headers. The compiler and the linker are the oracle: a client of the old headers
is run against both libraries, and its source is compiled against the new
headers. An old program that behaves differently needs a finding, a source that
no longer compiles needs at least a risk, and an edit that does neither may not
be called breaking. The expected verdict is then compared exactly, with the
break and the harmless siblings of each class side by side.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF library"),
    pytest.mark.skipif(
        platform.machine().lower() not in ("x86_64", "amd64"),
        reason="the register rules are those of x86-64",
    ),
    pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++"),
]

BREAKING, API_BREAK = "BREAKING", "API_BREAK"
RISK, CLEAN, SAME = "COMPATIBLE_WITH_RISK", "COMPATIBLE", "NO_CHANGE"


@dataclass(frozen=True)
class Edit:
    name: str
    verdict: str
    #: Kinds the report must name.
    kinds: str
    headers: tuple[str, str]
    sources: tuple[str, str]
    #: Body of the client's ``main``; it prints what it sees.
    client: str
    #: Whether the old program and the old source survive.
    runs: bool = True
    compiles: bool = True
    c: bool = False
    versions: tuple[str, ...] = ()


def _c(
    name: str,
    verdict: str,
    kinds: str,
    headers: tuple[str, str],
    sources: tuple[str, str],
    client: str,
    **oracle: bool,
) -> Edit:
    return Edit(name, verdict, kinds, headers, sources, client, c=True, **oracle)


_BODY = (
    "W::W() : p(new Impl()) {} W::~W() { delete p; } int W::g() const { return p->a; }"
)

RESULTS = [
    _c(
        "void_to_int",
        API_BREAK,
        "func_return_changed",
        ("void f(int a);", "int f(int a);"),
        ("void f(int a) {}", "int f(int a) { return a; }"),
        "f(1);",
    ),
    _c(
        "void_to_pointer",
        API_BREAK,
        "func_return_changed",
        ("struct o; void f(struct o *p);", "struct o; struct o *f(struct o *p);"),
        ("void f(struct o *p) {}", "struct o *f(struct o *p) { return p; }"),
        "f(0);",
    ),
    _c(
        "void_to_double",
        API_BREAK,
        "func_return_changed",
        ("void f(int a);", "double f(int a);"),
        ("void f(int a) {}", "double f(int a) { return a; }"),
        "f(1);",
    ),
    _c(
        "void_to_struct_in_memory",
        BREAKING,
        "func_return_changed",
        (
            "struct b { long a[4]; }; void f(int *a);",
            "struct b { long a[4]; }; struct b f(int *a);",
        ),
        (
            "void f(int *a) { *a = 2; }",
            "struct b f(int *a) { struct b r = {{0}}; *a = 2; return r; }",
        ),
        "int v = 1; f(&v); return v;",
        runs=False,
    ),
    _c(
        "void_to_x87",
        BREAKING,
        "func_return_changed",
        ("void f(int a);", "long double f(int a);"),
        ("void f(int a) {}", "long double f(int a) { return a; }"),
        "volatile long double x = 1, y = 2; for (int i = 0; i < 20; i++) f(i);"
        'printf("%Lf", x + y * x);',
        runs=False,
    ),
    _c(
        "result_dropped",
        BREAKING,
        "func_return_changed",
        ("int f(int a);", "void f(int a);"),
        (
            "int f(int a) { return a + 40; }",
            '__attribute__((noinline)) void f(int a) { __asm__("xor %eax, %eax"); }',
        ),
        'printf("%d", f(2));',
        runs=False,
        compiles=False,
    ),
    Edit(
        "virtual_void_to_int",
        BREAKING,
        "func_return_changed",
        (
            "struct s { virtual void f(int k); }; int call(s &x);",
            "struct s { virtual int f(int k); }; int call(s &x);",
        ),
        (
            "void s::f(int k) {} int call(s &x) { x.f(1); return 5; }",
            "int s::f(int k) { return 5; } int call(s &x) { return x.f(1); }",
        ),
        'struct t : s { void f(int) override { asm volatile("mov $9, %%eax" ::: '
        '"rax"); } } x; printf("%d", call(x));',
        runs=False,
        compiles=False,
    ),
]

_V1 = 'int f_v1(int a) { return a; }\n__asm__(".symver f_v1, f@%sV1");\n'
EXPORTS = [
    Edit(
        "retyped_beside_old_version",
        API_BREAK,
        "func_params_changed",
        ("int f(int);", "int f(double);"),
        (
            _V1 % "@",
            _V1 % ""
            + 'int f_v2(double a) { return a; }\n__asm__(".symver f_v2, f@@V2");',
        ),
        'printf("%d", f(3));',
        c=True,
        versions=("V1", "V2"),
    ),
    Edit(
        "reimplemented_beside_old_version",
        RISK,
        "symbol_version_alias_changed",
        ("int f(int);", "int f(int);"),
        (
            _V1 % "@",
            _V1 % ""
            + 'int f_v2(int a) { return a + 1; }\n__asm__(".symver f_v2, f@@V2");',
        ),
        'printf("%d", f(3));',
        c=True,
        versions=("V1", "V2"),
    ),
    _c(
        "retyped_behind_alias",
        BREAKING,
        "func_params_changed",
        ("int f(int);", "int f(double);"),
        (
            'static int impl(int a) { return a; }\nint f(int) __attribute__((alias("impl")));',
            "static int impl(double a) { return a; }\n"
            'int f(double) __attribute__((alias("impl")));',
        ),
        'printf("%d", f(3));',
        runs=False,
    ),
    _c(
        "same_behind_alias",
        SAME,
        "",
        ("int f(int);", "int f(int);"),
        (
            'static int impl(int a) { return a; }\nint f(int) __attribute__((alias("impl")));',
            "static int renamed(int a) { return a; }\n"
            'int f(int) __attribute__((alias("renamed")));',
        ),
        'printf("%d", f(3));',
    ),
]


def _aligned(name: str, verdict: str, declared: str, value: str, bytes_: int) -> Edit:
    # The header has already defined the record.
    definition = declared.replace("{ long a; int b; } ", "")
    attribute = f"__attribute__((aligned({bytes_})))"
    return _c(
        name,
        verdict,
        "var_alignment_changed" if verdict == BREAKING else "",
        (f"extern {declared};", f"extern {declared} {attribute};"),
        (f"{definition} = {value};",) * 2,
        "(void)&v;",
    )


VARIABLES = [
    _aligned("pointer_raised", BREAKING, "const char *v", '"a"', 64),
    _aligned("function_pointer_raised", BREAKING, "int (*v)(int)", "0", 32),
    _aligned("record_raised", BREAKING, "struct r { long a; int b; } v", "{1, 2}", 64),
    _aligned("pointer_natural", SAME, "const char *v", '"a"', 8),
    # GCC aligns a 16-byte object to 16 by itself; a client relies on 8 only.
    _aligned("record_natural", CLEAN, "struct r { long a; int b; } v", "{1, 2}", 8),
]


def _member(
    name: str,
    verdict: str,
    kinds: str,
    old: str,
    new: str,
    client: str,
    *,
    compiles: bool = True,
    key: str = "class",
) -> Edit:
    return Edit(
        name,
        verdict,
        kinds,
        (
            f"{key} s {{ {old} public: s(); int h(); int v; }};",
            f"{key} s {{ {new} public: s(); int h(); int v; }};",
        ),
        ("s::s() : v(1) {} int s::h() { return v; }",) * 2,
        client,
        compiles=compiles,
    )


MEMBERS = [
    _member(
        "inline_result",
        RISK,
        "func_return_changed",
        "public: int g() const { return 1; }",
        "public: long g() const { return 1; }",
        "int (s::*m)() const = &s::g; (void)m;",
        compiles=False,
    ),
    _member(
        "inline_result_private",
        SAME,
        "",
        "int g() const { return 1; }",
        "long g() const { return 1; }",
        's x; printf("%d", x.h());',
    ),
    _member(
        "inline_const",
        SAME,
        "",
        "public: int g() { return 1; }",
        "public: int g() const { return 1; }",
        's x; printf("%d", x.g());',
    ),
    *(
        _member(
            f"constant_{what}_{key}",
            RISK,
            f"var_{what}_changed",
            f"public: static {how} int k = 1;",
            f"public: static {how} {after};",
            client,
            compiles=False,
            key=key,
        )
        for key, how in (("class", "const"), ("struct", "constexpr"))
        for what, after, client in (
            ("type", "long k = 1", "static_assert(sizeof s::k == sizeof(int));"),
            ("value", "int k = 2", "switch (1) { case s::k: break; case 2: break; }"),
        )
    ),
    _member(
        "constant_private",
        SAME,
        "",
        "static constexpr int k = 1;",
        "static constexpr long k = 1;",
        's x; printf("%d", x.h());',
    ),
]


def _explicit(
    name: str, verdict: str, access: str, client: str, compiles: bool
) -> Edit:
    header = "class s {{ {}: {}s(int); public: s(); int v; }};"
    return Edit(
        name,
        verdict,
        "ctor_explicit_added",
        (header.format(access, ""), header.format(access, "explicit ")),
        ("s::s() : s(1) {} s::s(int a) : v(a) {}",) * 2,
        client,
        compiles=compiles,
    )


SCOPES = [
    Edit(
        "c_function_left_namespace",
        RISK,
        "declaration_renamed",
        ('namespace n { extern "C" int f(int); }', 'extern "C" int f(int);'),
        ("int n::f(int a) { return a; }", "int f(int a) { return a; }"),
        'printf("%d", n::f(3));',
        compiles=False,
    ),
    Edit(
        "c_function_changed_namespace",
        RISK,
        "declaration_renamed",
        (
            'namespace n { extern "C" int f(int); }',
            'namespace m { extern "C" int f(int); }',
        ),
        ("int n::f(int a) { return a; }", "int m::f(int a) { return a; }"),
        'printf("%d", n::f(3));',
        compiles=False,
    ),
    Edit(
        "c_function_left_and_reexported",
        SAME,
        "",
        (
            'namespace n { extern "C" int f(int); }',
            'extern "C" int f(int); namespace n { using ::f; }',
        ),
        ("int n::f(int a) { return a; }", "int f(int a) { return a; }"),
        'printf("%d", n::f(3));',
    ),
    Edit(
        "c_function_inline_version",
        SAME,
        "",
        (
            'namespace n { inline namespace v1 { extern "C" int f(int); } }',
            'namespace n { inline namespace v2 { extern "C" int f(int); } }',
        ),
        ("int n::v1::f(int a) { return a; }", "int n::v2::f(int a) { return a; }"),
        'printf("%d", n::f(3));',
    ),
    _explicit("explicit_private", CLEAN, "private", "s x; (void)x;", True),
    _explicit("explicit_public", RISK, "public", "s x = 3; (void)x;", False),
]

TYPEDEFS = [
    _c(
        "standard_alias_unused",
        SAME,
        "",
        (
            "#include <stdint.h>\nstruct s { uint32_t a; uint8_t *p; }; int f(struct s *);",
            "struct s { unsigned int a; unsigned char *p; }; int f(struct s *);",
        ),
        ("int f(struct s *x) { return x->a; }",) * 2,
        'struct s x = {3, 0}; printf("%d", f(&x));',
    ),
    _c(
        "size_alias_unused",
        SAME,
        "",
        ("#include <stddef.h>\nint f(size_t);", "int f(unsigned long);"),
        ("int f(size_t a) { return a; }", "int f(unsigned long a) { return a; }"),
        'printf("%d", f(3));',
    ),
    _c(
        "own_alias_removed",
        RISK,
        "typedef_removed",
        ("typedef unsigned int own; int f(own);", "int f(unsigned int);"),
        ("int f(own a) { return a; }", "int f(unsigned int a) { return a; }"),
        'own a = 3; printf("%d", f(a));',
        compiles=False,
    ),
]


def _private(
    name: str,
    verdict: str,
    kinds: str,
    old: str,
    new: str,
    source: str = "W::W() {} int W::g() const { return 1; } void W::set() {}",
    client: str = 'W w; w.set(); printf("%d", w.g());',
    **oracle: bool,
) -> Edit:
    header = "class W {{ {} public: W(); int g() const; void set(); }};"
    return Edit(
        name,
        verdict,
        kinds,
        (header.format(old), header.format(new)),
        (source, source),
        client,
        **oracle,
    )


_IMPL = "struct W::Impl { int a; %s}; "
_INLINE = "int m; public: bool ok() const { return m == B; } private:"
_SET = "W::W() : m(A) {} int W::g() const { return 1; } void W::set() { m = B; }"
_GET = "struct W::Z; W::W() : z(new Z()) {} int W::g() const { return 1; } void W::set() {}"
PRIVATE = [
    _private(
        "enum_of_library_code",
        RISK,
        "enum_member_value_changed",
        "enum E { A, B }; E e;",
        "enum E { A, C, B }; E e;",
    ),
    _private(
        "record_behind_pointer",
        RISK,
        "type_size_changed",
        "struct Z { int q; }; Z *z;",
        "struct Z { int q; int r; }; Z *z;",
    ),
    _private(
        "pointer_target",
        RISK,
        "type_field_type_changed",
        "struct I; I *i;",
        "struct J; J *i;",
    ),
    Edit(
        "implementation_struct",
        RISK,
        "type_size_changed",
        ("class W { struct Impl; Impl *p; public: W(); ~W(); int g() const; };",) * 2,
        (
            _IMPL % "" + _BODY,
            _IMPL % "int b; " + _BODY,
        ),
        'W w; printf("%d", w.g());',
    ),
    _private(
        "enum_of_inline_code",
        RISK,
        "enum_member_value_changed",
        "enum E { A = 1, B = 2 }; " + _INLINE,
        "enum E { A = 1, B = 3 }; " + _INLINE,
        _SET,
        'W w; w.set(); printf("%d", w.ok());',
        runs=False,
    ),
    _private(
        "enum_held_and_read_inline",
        BREAKING,
        "enum_member_value_changed",
        "enum E { A = 1, B = 2 }; E e; " + _INLINE,
        "enum E { A = 1, B = 3 }; E e; " + _INLINE,
        _SET,
        'W w; w.set(); printf("%d", w.ok());',
        runs=False,
    ),
    _private(
        "record_held_by_value",
        BREAKING,
        "type_size_changed",
        "struct Z { int q; }; Z z;",
        "struct Z { int q; long r[8]; }; Z z;",
        "W::W() : z() {} int W::g() const { return 1; } void W::set() {}",
        # The caller's W is too small for the new constructor.
        "struct { W w; long after[16]; } x; for (long &a : x.after) a = 7;"
        'new (&x.w) W; printf("%ld", x.after[0]);',
        runs=False,
    ),
    _private(
        "record_returned_to_clients",
        BREAKING,
        "type_size_changed",
        "struct Z { int q; }; Z *z; public: Z *get(); private:",
        "struct Z { int p; int q; }; Z *z; public: Z *get(); private:",
        _GET.replace("struct W::Z; ", "") + " W::Z *W::get() { z->q = 5; return z; }",
        'W w; printf("%d", w.get()->q);',
        runs=False,
    ),
    _private(
        "public_nested_enum",
        BREAKING,
        "enum_member_value_changed",
        "int m; public: enum E { A = 1, B = 2 }; int kind() const; private:",
        "int m; public: enum E { A = 1, B = 3 }; int kind() const; private:",
        _SET + " int W::kind() const { return m; }",
        'W w; w.set(); printf("%d", w.kind() == W::B);',
        runs=False,
    ),
]

EDITS = [*RESULTS, *EXPORTS, *VARIABLES, *MEMBERS, *SCOPES, *TYPEDEFS, *PRIVATE]


def _run(*command: object, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _build(edit: Edit, root: Path) -> list[Path]:
    compiler, suffix = ("gcc", "c") if edit.c else ("g++", "cpp")
    flags: list[str] = []
    if edit.versions:
        nodes, parent = "", ""
        for version in edit.versions:
            nodes += f"{version} {{ global: f; }}{parent};\n"
            parent = f" {version}"
        (root / "v.map").write_text(nodes)
        flags.append(f"-Wl,--version-script={root / 'v.map'}")
    libraries = []
    for side, header, source in zip(
        ("old", "new"), edit.headers, edit.sources, strict=True
    ):
        place = root / side
        place.mkdir()
        (place / "api.h").write_text(header + "\n")
        (place / f"lib.{suffix}").write_text(f'#include "api.h"\n{source}\n')
        library = place / "libedit.so"
        built = _run(
            *(compiler, "-g", "-Og", "-fPIC", "-shared", "-Wl,-soname,libedit.so"),
            *(*flags, f"lib.{suffix}", "-o", library),
            cwd=place,
        )
        assert built.returncode == 0, built.stderr
        libraries.append(library)
    return libraries


def _judge(edit: Edit, root: Path) -> tuple[bool, bool]:
    """Whether the old program and the old source survive the edit."""
    compiler, suffix = ("gcc", "c") if edit.c else ("g++", "cpp")
    source = root / f"client.{suffix}"
    extra = "" if edit.c else "#include <new>\n"
    source.write_text(
        f'#include <stdio.h>\n{extra}#include "api.h"\n'
        f"int main(void) {{ {edit.client} return 0; }}\n"
    )
    program = root / "client"
    built = {}
    for side in ("new", "old"):
        built[side] = _run(
            *(compiler, "-O1", "-w", "-I", root / side, source, "-L", root / side),
            *("-ledit", "-o", program),
            cwd=root,
        )
    assert built["old"].returncode == 0, built["old"].stderr
    seen = [
        _run("env", f"LD_LIBRARY_PATH={root / side}", program, cwd=root)
        for side in ("old", "new")
    ]
    same = (seen[0].returncode, seen[0].stdout) == (seen[1].returncode, seen[1].stdout)
    return same, built["new"].returncode == 0


def _compare(libraries: list[Path], root: Path) -> dict[str, object]:
    report = root / "report.json"
    result = CliRunner().invoke(
        main, ["compare", *map(str, libraries), "-o", f"json={report}"]
    )
    assert report.exists(), result.output
    return dict(json.loads(report.read_text()))


@pytest.mark.parametrize("edit", EDITS, ids=lambda edit: edit.name)
def test_debug_info_verdict_agrees_with_old_programs(edit: Edit, tmp_path: Path):
    libraries = _build(edit, tmp_path)
    runs, compiles = _judge(edit, tmp_path)
    assert (runs, compiles) == (edit.runs, edit.compiles)
    report = _compare(libraries, tmp_path)
    kinds = {change["kind"] for change in report["changes"]}  # type: ignore[index]
    assert report["verdict"] == edit.verdict, kinds
    assert set(edit.kinds.split()) <= kinds
    if not (runs and compiles):
        assert report["verdict"] not in (SAME, CLEAN)


_BASES = (
    "struct A { virtual int a(); int x; }; struct B { virtual int b(); int x; };"
    " struct D : %s { virtual int d(); int y; };"
)


@pytest.mark.parametrize(
    ("before", "after", "verdict"),
    [
        ("private B", "public B", "compatible"),
        ("protected B", "public B", "compatible"),
        ("public B", "private B", "breaking"),
        ("private B", "public A", "breaking"),
        ("private virtual B", "public B", "breaking"),
        ("private B", "public B, public A", "breaking"),
    ],
)
def test_type_descriptor_says_which_base_changed(
    before: str, after: str, verdict: str, tmp_path: Path
):
    """Symbols only. A descriptor's size changes with a base's access as well as
    with the bases; the descriptor itself says which."""
    source = (
        "int A::a() { return 1; } int B::b() { return 2; } int D::d() { return 3; }"
    )
    edit = Edit(
        "bases",
        "",
        "",
        (_BASES % before, _BASES % after),
        (source, source),
        "",
    )
    libraries = _build(edit, tmp_path)
    for library in libraries:
        assert _run("strip", "--strip-unneeded", library, cwd=tmp_path).returncode == 0
    report = _compare(libraries, tmp_path)
    found = {
        change["severity"]
        for change in report["changes"]  # type: ignore[attr-defined]
        if change["kind"] == "rtti_inheritance_changed"
    }
    assert found == {verdict}
