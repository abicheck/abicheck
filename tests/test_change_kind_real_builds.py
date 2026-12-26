# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Small compiled pairs for change kinds that no other real build produces.

Each pair compiles two versions of a library with the host compiler and runs
``abicheck compare`` on them. It proves two things per kind: a real build
produces the finding, and the report explains it (consequence, consumer step,
maintainer remedy) without contradicting its grade.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from tests._explanation_checks import explanation_problems

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
    pytest.mark.skipif(
        shutil.which("gcc") is None or shutil.which("castxml") is None,
        reason="needs gcc and castxml",
    ),
]


@dataclass(frozen=True)
class Side:
    source: str = ""
    #: Public header text. ``None`` compares the binaries alone.
    header: str | None = None
    flags: tuple[str, ...] = ()
    #: GNU ld version script.
    versions: str | None = None


def _build(side: Side, root: Path, cxx: bool) -> list[str]:
    root.mkdir()
    ext, compiler = ("cpp", "g++") if cxx else ("c", "gcc")
    source = side.source
    if side.header is not None:
        (root / "api.h").write_text(side.header, encoding="utf-8")
        source = f'#include "api.h"\n{source}'
    (root / f"lib.{ext}").write_text(source, encoding="utf-8")
    flags = list(side.flags)
    if side.versions is not None:
        (root / "lib.map").write_text(side.versions, encoding="utf-8")
        flags.append(f"-Wl,--version-script={root / 'lib.map'}")
    lib = root / "libpair.so"
    command = [compiler, "-shared", "-fPIC", "-g", "-Og", "-Wl,-soname,libpair.so.1"]
    built = subprocess.run(
        [*command, *flags, "-o", str(lib), str(root / f"lib.{ext}")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert built.returncode == 0, built.stderr
    return [str(lib)]


def _compare(old: Side, new: Side, tmp: Path, cxx: bool) -> dict[str, object]:
    args = ["compare", *_build(old, tmp / "old", cxx), *_build(new, tmp / "new", cxx)]
    for name, side in (("old", old), ("new", new)):
        if side.header is not None:
            args += ["-H", f"{name}={tmp / name / 'api.h'}"]
    result = CliRunner().invoke(main, [*args, "-o", "json=-"])
    assert result.exit_code in (0, 1, 2, 4), result.output
    report: dict[str, object] = json.loads(result.stdout)
    return report


_F = "int f(int x) { return x; }\n"
_TLS = "__thread int t;\nint f(void) { return t++; }\n"


def _binary(kind: str, old: Side, new: Side) -> object:
    return pytest.param((kind,), old, new, False, id=kind)


def _swap(kind: str, reverse: str, old: Side, new: Side) -> list[object]:
    return [_binary(kind, old, new), _binary(reverse, new, old)]


_PLAIN = Side(_F)

C_BINARY = [
    _binary("executable_stack", _PLAIN, Side(_F, flags=("-Wl,-z,execstack",))),
    _binary(
        "rpath_changed",
        Side(_F, flags=("-Wl,--disable-new-dtags,-rpath,/a",)),
        Side(_F, flags=("-Wl,--disable-new-dtags,-rpath,/b",)),
    ),
    _binary(
        "rpath_type_changed",
        Side(_F, flags=("-Wl,--disable-new-dtags,-rpath,/a",)),
        Side(_F, flags=("-Wl,--enable-new-dtags,-rpath,/a",)),
    ),
    _binary(
        "bind_now_disabled",
        Side(_F, flags=("-Wl,-z,norelro,-z,now",)),
        Side(_F, flags=("-Wl,-z,norelro,-z,lazy",)),
    ),
    _binary(
        "hash_style_removed",
        Side(_F, flags=("-Wl,--hash-style=both",)),
        Side(_F, flags=("-Wl,--hash-style=gnu",)),
    ),
    _binary(
        "static_tls_removed",
        Side(_TLS, flags=("-ftls-model=initial-exec",)),
        Side(_TLS, flags=("-ftls-model=global-dynamic",)),
    ),
    _binary(
        "symbolic_binding_mode_changed",
        _PLAIN,
        Side(_F, flags=("-Wl,-Bsymbolic",)),
    ),
    _binary(
        "dynamic_loading_flags_changed", _PLAIN, Side(_F, flags=("-Wl,-z,nodelete",))
    ),
    _binary(
        "writable_executable_segment", _PLAIN, Side(_F, flags=("-Wl,-N", "-nostdlib"))
    ),
    *_swap(
        "dt_relr_introduced",
        "dt_relr_removed",
        Side("int v; int *p = &v; int **q = &p;\n"),
        Side(
            "int v; int *p = &v; int **q = &p; static int s; int *r = &s;\n",
            flags=("-Wl,-z,pack-relative-relocs",),
        ),
    ),
    _binary(
        "ifunc_removed",
        Side(
            'static int a(void){return 1;}\nstatic void *r(void){return (void*)a;}\nint f(void) __attribute__((ifunc("r")));\n'
        ),
        Side("int f(void){return 1;}\n"),
    ),
    _binary(
        "protected_visibility_changed",
        Side("int v = 1;\n"),
        Side('__attribute__((visibility("protected"))) int v = 1;\n'),
    ),
    _binary(
        "symbol_type_changed", Side("int f(void){return 1;}\n"), Side("int f = 1;\n")
    ),
    _binary(
        "needed_order_changed",
        Side(_F, flags=("-Wl,--no-as-needed", "-lm", "-lresolv")),
        Side(_F, flags=("-Wl,--no-as-needed", "-lresolv", "-lm")),
    ),
    _binary(
        "symbol_version_defined_removed",
        Side(_F, versions="V1 { global: f; local: *; };\nV2 { } V1;\n"),
        Side(_F, versions="V1 { global: f; local: *; };\n"),
    ),
    _binary(
        "symbol_size_changed_internal",
        Side("int _table[4] = {1};\n"),
        Side("int _table[8] = {1};\n"),
    ),
    _binary(
        "x86_isa_baseline_raised",
        Side(_F, flags=("-Wl,-z,x86-64-v2",)),
        Side(_F, flags=("-Wl,-z,x86-64-v3",)),
    ),
    *_swap(
        "text_relocation_introduced",
        "text_relocation_removed",
        Side("extern int x; int *f(void);\nint *f(void){return &x;}\n"),
        Side(
            'extern int x;\n__asm__(".text\\n.globl f\\nf: .quad x\\n");\n',
            flags=("-Wl,-z,notext",),
        ),
    ),
]


def _header(
    kinds: str,
    old: str,
    new: str,
    *,
    cxx: bool = True,
    body: str = "",
    flags: tuple[tuple[str, ...], tuple[str, ...]] = ((), ()),
) -> object:
    names = tuple(kinds.split())
    return pytest.param(
        names, Side(body, old, flags[0]), Side(body, new, flags[1]), cxx, id=names[0]
    )


_S = "struct S {{ {0} }};\nvoid use(S *);\n"


def _member(kinds: str, old: str, new: str) -> object:
    return _header(kinds, _S.format(old), _S.format(new), body="void use(S *) {}\n")


def _decl(kinds: str, old: str, new: str, body: str, prefix: str = "") -> object:
    return _header(kinds, f"{prefix}{old}\n", f"{prefix}{new}\n", body=body)


HEADERS = [
    _member("ctor_explicit_removed", "explicit S(int); int a;", "S(int); int a;"),
    _member("field_became_mutable", "int a;", "mutable int a;"),
    _member("field_lost_mutable", "mutable int a;", "int a;"),
    _member("field_lost_const", "const int a = 1;", "int a = 1;"),
    _member("field_lost_volatile", "volatile int a;", "int a;"),
    _member("field_default_initializer_changed", "int a = 1;", "int a = 2;"),
    _member("field_default_initializer_removed", "int a = 1;", "int a;"),
    _member("field_deprecated_added", "int a;", "[[deprecated]] int a;"),
    _member("field_deprecated_removed", "[[deprecated]] int a;", "int a;"),
    _member(
        "union_field_type_changed",
        "union U { int a; int b; } u;",
        "union U { float a; int b; } u;",
    ),
    _member(
        "removed_const_overload",
        "int *get(); const int *get() const; int a;",
        "int *get(); int a;",
    ),
    _header(
        "enum_became_scoped",
        "enum E { A };\nvoid use(E);\n",
        "enum class E : unsigned { A };\nvoid use(E);\n",
        body="void use(E) {}\n",
    ),
    _header(
        "enum_lost_scoped",
        "enum class E : unsigned { A };\nvoid use(E);\n",
        "enum E : unsigned { A };\nvoid use(E);\n",
        body="void use(E) {}\n",
    ),
    _header(
        "enum_deprecated_added",
        "enum E { A };\nvoid use(E);\n",
        "enum [[deprecated]] E { A };\nvoid use(E);\n",
        body="void use(E) {}\n",
    ),
    _header(
        "enum_deprecated_removed",
        "enum [[deprecated]] E { A };\nvoid use(E);\n",
        "enum E { A };\nvoid use(E);\n",
        body="void use(E) {}\n",
    ),
    _header(
        "type_deprecated_added",
        "struct S { int a; };\nvoid use(S *);\n",
        "struct [[deprecated]] S { int a; };\nvoid use(S *);\n",
        body="void use(S *) {}\n",
    ),
    _header(
        "type_deprecated_removed",
        "struct [[deprecated]] S { int a; };\nvoid use(S *);\n",
        "struct S { int a; };\nvoid use(S *);\n",
        body="void use(S *) {}\n",
    ),
    _header(
        "type_lost_final",
        "struct S final { int a; };\nvoid use(S *);\n",
        "struct S { int a; };\nvoid use(S *);\n",
        body="void use(S *) {}\n",
    ),
    _member(
        "type_lost_abstract",
        "virtual void v() = 0; virtual ~S() {}",
        "virtual void v() {} virtual ~S() {}",
    ),
    _decl("func_deprecated_removed", "[[deprecated]] int f(int);", "int f(int);", _F),
    _decl(
        "var_deprecated_added",
        "extern int v;",
        "[[deprecated]] extern int v;",
        "int v = 1;\n",
    ),
    _decl(
        "var_deprecated_removed",
        "[[deprecated]] extern int v;",
        "extern int v;",
        "int v = 1;\n",
    ),
    _decl("param_renamed", "int f(int width);", "int f(int height);", _F),
    _decl("func_noexcept_added", "int f(int);", "int f(int) noexcept;", ""),
    _decl(
        "param_became_va_list",
        'extern "C" void f(int, char *);',
        'extern "C" void f(int, va_list);',
        "",
        "#include <cstdarg>\n",
    ),
    _decl(
        "param_lost_va_list",
        'extern "C" void f(int, va_list);',
        'extern "C" void f(int, char *);',
        "",
        "#include <cstdarg>\n",
    ),
    _decl("return_pointer_level_changed", "int *f();", "int **f();", ""),
    _decl(
        "public_api_exposes_stl_by_value",
        "int g();",
        "int g();\nstd::string f(std::string);",
        "int g() { return 0; }\nstd::string f(std::string s) { return s; }\n",
        "#include <string>\n",
    ),
    _decl(
        "typedef_version_sentinel",
        "typedef int png_libpng_version_1_6_45;\nint f(int);",
        "typedef int png_libpng_version_1_6_46;\nint f(int);",
        _F,
    ),
    _member(
        "func_override_specifier_added",
        "struct B { virtual void v(); }; struct D : B { void v(); } d;",
        "struct B { virtual void v(); }; struct D : B { void v() override; } d;",
    ),
    _member(
        "func_override_specifier_removed",
        "struct B { virtual void v(); }; struct D : B { void v() override; } d;",
        "struct B { virtual void v(); }; struct D : B { void v(); } d;",
    ),
    _member(
        "ctor_overload_ambiguity_risk", "S(int); int a;", "S(int); S(long); int a;"
    ),
    _header(
        "source_level_kind_changed",
        "struct S { int a; };\nvoid use(S *);\n",
        "class S { public: int a; };\nvoid use(S *);\n",
        body="void use(S *) {}\n",
    ),
    _decl("constant_added", "int f(int);", "int f(int);\nconstexpr int LIMIT = 3;", _F),
    _decl("var_lost_const", "extern const int v;", "extern int v;", ""),
    _member("standard_layout_lost", "int a;", "int a; virtual void v() {}"),
    pytest.param(
        ("var_added_elf_only",),
        Side(_F, "int f(int);\n"),
        Side(_F + "int extra = 1;\n", "int f(int);\n"),
        True,
        id="var_added_elf_only",
    ),
]


#: Debug information alone: no header is given.
_UNION = "union U {{ int a; {0} }};\nint use(union U *u) {{ return u->a; }}\n"
DEBUG = [
    _binary(
        "struct_field_removed",
        Side(_UNION.format("float b;")),
        Side(_UNION.format("")),
    ),
]


def _pair(kind: str, old: Side, new: Side, *, cxx: bool = True) -> object:
    return pytest.param((kind,), old, new, cxx, id=kind)


_ALLOC = """#include <cstdlib>
void *operator new(std::size_t n) { return std::malloc(n); }
void operator delete(void *p) noexcept { std::free(p); }
"""
_PUTS = '#include <stdio.h>\nint f(int x) { puts("a"); return x; }\n'
_COPY = """#include <string.h>
void f(char *s) { char b[8]; strcpy(b, s); strcpy(s, b); }
"""
_KEEP = "int (*keep)(int) = f;\n"
_DECL = "int f(int);\n"
_INLINE = "inline int f(int x) { return x; }\n"
_BASES = """struct A { virtual void f(); };
struct B { virtual void g(); };
"""
_OVERRIDES = "void D::f() {}\nvoid D::g() {}\n"
_BATCH = "\n".join(f"int f{i}(int x) {{ return x + {i}; }}" for i in range(8))

#: Facts about the surface, imports and packing that need their own sources.
MIXED = [
    _pair(
        "func_added_elf_only",
        Side(_F, _DECL),
        Side(_F + "int g() { return 1; }\n", _DECL),
    ),
    _pair(
        "public_surface_grew",
        Side(_F, _DECL),
        Side(_F + "int g() { return 1; }\n", _DECL + "int g();\n"),
    ),
    _pair(
        "var_export_added",
        Side("", "extern int v;\n"),
        Side("int v = 1;\n", "extern int v;\n"),
    ),
    _pair("func_became_inline", Side(_F + _KEEP, _DECL), Side(_KEEP, _INLINE)),
    _pair("func_lost_inline", Side(_KEEP, _INLINE), Side(_F + _KEEP, _DECL)),
    _pair(
        "struct_field_type_changed",
        Side(
            "int u(S *s) { return s->a; }\n",
            "#include <memory>\nstruct S { int a; std::shared_ptr<int> p; };\nint u(S *);\n",
        ),
        Side(
            "int u(S *s) { return s->a; }\n",
            "#include <memory>\nstruct S { int a; std::unique_ptr<int> p; };\nint u(S *);\n",
        ),
    ),
    _pair(
        "vtable_thunk_set_changed",
        Side(
            _OVERRIDES,
            _BASES + "struct D : A, B { void f() override; void g() override; };\n",
        ),
        Side(
            _OVERRIDES,
            _BASES + "struct D : B, A { void f() override; void g() override; };\n",
        ),
    ),
    _pair(
        "tail_padding_reuse_changed",
        Side(
            "int u(B *b) { return b->x; }\n",
            "struct B { int x; char c; B() {} };\nint u(B *);\n",
        ),
        Side(
            "int u(B *b) { return b->x; }\n",
            "struct B { int x; char c; char d; B() {} };\nint u(B *);\n",
        ),
    ),
    _pair("allocator_replacement_added", Side(_F), Side(_F + _ALLOC)),
    _pair("allocator_replacement_removed", Side(_F + _ALLOC), Side(_F)),
    _pair(
        "symbol_binding_became_unique",
        Side("namespace n { int v = 1; }\nint f() { return n::v; }\n"),
        Side("namespace n { inline int v = 1; }\nint f() { return n::v; }\n"),
    ),
    _pair(
        "symbol_renamed_batch",
        Side(f"namespace v1 {{ {_BATCH} }}\n"),
        Side(f"namespace v2 {{ {_BATCH} }}\n"),
    ),
    _pair("imported_symbol_removed", Side(_PUTS), _PLAIN, cxx=False),
    _pair(
        "symbol_version_required_added_compat",
        Side(_F, flags=("-nostdlib",)),
        Side(_PUTS),
        cxx=False,
    ),
    _pair(
        "symbol_version_required_removed",
        Side(_PUTS),
        Side(_F, flags=("-nostdlib",)),
        cxx=False,
    ),
    _pair(
        "needed_removed",
        Side(_F, flags=("-Wl,--no-as-needed", "-lm")),
        _PLAIN,
        cxx=False,
    ),
    _pair(
        "version_script_missing",
        Side(_F, versions="V1 { global: f; local: *; };\n"),
        _PLAIN,
        cxx=False,
    ),
    _pair(
        "fortify_source_weakened",
        Side(_COPY, flags=("-O2", "-U_FORTIFY_SOURCE", "-D_FORTIFY_SOURCE=2")),
        Side(_COPY, flags=("-O2", "-U_FORTIFY_SOURCE")),
        cxx=False,
    ),
    _pair("dwarf_info_missing", _PLAIN, Side(_F, flags=("-g0",)), cxx=False),
    _pair("layer_coverage_asymmetric", Side(_F, _DECL), Side(_F, _DECL, ("-g0",))),
]


@pytest.mark.parametrize(
    ("kinds", "old", "new", "cxx"), [*C_BINARY, *HEADERS, *DEBUG, *MIXED]
)
def test_a_real_build_produces_and_explains_the_kind(
    kinds: tuple[str, ...], old: Side, new: Side, cxx: bool, tmp_path: Path
) -> None:
    report = _compare(old, new, tmp_path, cxx)
    seen = {c["kind"] for c in report["changes"]}  # type: ignore[attr-defined]
    assert set(kinds) <= seen
    assert explanation_problems(report) == []
