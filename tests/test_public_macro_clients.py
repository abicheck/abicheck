# SPDX-License-Identifier: Apache-2.0
"""What a macro edit does to a client, measured and then asked of abicheck.

Each client is compiled and run against both headers. When its rebuild fails or
prints another thing, the comparison must not call the headers compatible.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(platform.system() != "Linux", reason="stripped ELF"),
]

#: name -> (language, old header, new header, declarations, statements). What
#: stands before a form feed is in a header the public one includes.
_Edit = tuple[str, str, str, str, str]
_CHANGED: dict[str, _Edit] = {
    "unparen": (
        "c++",
        "#define CAP (1 + 2)",
        "#define CAP 1 + 2",
        "",
        'printf("%d\\n",(int)(CAP * 2));',
    ),
    "strparen": ("c++", '#define V "ab"', '#define V ("ab")', "", 'puts("x" V "y");'),
    "bool_int": (
        "c++",
        "#define F (1 == 1)",
        "#define F 1",
        'static void g(bool){puts("b");} static void g(int){puts("i");}',
        "puts(__PRETTY_FUNCTION__); g(F);",
    ),
    "longlong": (
        "c++",
        "#define F ((long)1)",
        "#define F ((long long)1)",
        'static void g(long){puts("l");} static void g(long long){puts("ll");}',
        "g(F);",
    ),
    "chars": (
        "c++",
        "#define F ((char)1)",
        "#define F ((signed char)1)",
        'static void g(char){puts("c");} static void g(signed char){puts("sc");}',
        "g(F);",
    ),
    "under_dep": (
        "c",
        "#define _N 1\n#define F _N",
        "#define _N 2\n#define F _N",
        "",
        'printf("%d\\n",(int)(F));',
    ),
    "under_fn": (
        "c",
        "#define _G(x) ((x)+1)\n#define F _G",
        "#define _G(x) ((x)+2)\n#define F _G",
        "",
        'printf("%d\\n",(int)(F(1)));',
    ),
    "xstr": (
        "c",
        '#define _STR(x) #x\n#define _XSTR(x) _STR(x)\n#define _MAJ 1\n#define NAME _XSTR(_MAJ) ".so"',
        '#define _STR(x) #x\n#define _XSTR(x) _STR(x)\n#define _MAJ 2\n#define NAME _XSTR(_MAJ) ".so"',
        "",
        "puts(NAME);",
    ),
    "paste": (
        "c",
        "#define P1 1\n#define F(v) P1##v",
        "#define P1 1\n#define F(v) 1##v",
        "#define P12 7",
        'printf("%d\\n",(int)(F(2)));',
    ),
    "packed": (
        "c",
        "#define LIB_PACKED __attribute__((packed))",
        "#define LIB_PACKED",
        "struct LIB_PACKED S{char c;int i;};",
        'printf("%d\\n",(int)(sizeof(struct S)));',
    ),
    "align": (
        "c",
        "#define LIB_ALIGN __attribute__((aligned(64)))",
        "#define LIB_ALIGN __attribute__((aligned(16)))",
        "struct LIB_ALIGN S{char c;};",
        'printf("%d\\n",(int)(sizeof(struct S)));',
    ),
    "feature_empty": (
        "c",
        "#ifndef LIB_HAS_X\n#define LIB_HAS_X\n#endif",
        "",
        "",
        '\n#ifdef LIB_HAS_X\nputs("x");\n#else\nputs("no");\n#endif\n',
    ),
    "enum_to_fn": (
        "c",
        "enum { FAST = 3 };\n#define MODE FAST",
        "enum { FAST = 3 };\n#define MODE(x) FAST",
        "",
        'printf("%d\\n",(int)(MODE));',
    ),
    "variadic_comma": (
        "c",
        "int lg(const char*,...);\n#define LOG(f) lg(f)",
        "int lg(const char*,...);\n#define LOG(f, ...) lg(f, __VA_ARGS__)",
        "",
        'LOG("x");',
    ),
    "hides_field": (
        "c",
        "struct S{int size;};",
        "struct S{int size;};\n#define size 5",
        "",
        'struct S s; s.size=1;printf("%d\\n",(int)(s.size));',
    ),
    "hides_scoped": (
        "c++",
        "enum class C{RED=1};",
        "enum class C{RED=1};\n#define RED 5",
        "",
        'printf("%d\\n",(int)(C::RED));',
    ),
    "hides_ns": (
        "c++",
        "namespace lib{ inline int f(){return 1;} }",
        "namespace lib{ inline int f(){return 1;} }\n#define lib other",
        "",
        'printf("%d\\n",(int)(lib::f()));',
    ),
    "enum_eq_macro": (
        "c++",
        "enum E{RED=1};",
        "enum E{RED=1};\n#define RED 1",
        "",
        'printf("%d\\n",(int)(E::RED));',
    ),
    "const_in_c": (
        "c",
        "#define CAP 16",
        "static const int CAP = 16;",
        "",
        'switch(api()){case CAP: puts("a");break; default: puts("b");}',
    ),
    "double_to_constexpr": (
        "c++",
        "#define R 1.5",
        "constexpr double R = 2.5;",
        "",
        'printf("%d\\n",(int)(R*10));',
    ),
    "int_to_constexpr_type": (
        "c++",
        "#define R 100",
        "constexpr unsigned R = 100;",
        "",
        'printf("%d\\n",(int)((api()-2 < R)));',
    ),
    "neg_zero": (
        "c++",
        "#define R 0.0",
        "#define R -0.0",
        "",
        'printf("%d\\n",(int)((1/R > 0)));',
    ),
    "cfg_version": (
        "c",
        "#define LIB_CONFIG_VERSION 1",
        "#define LIB_CONFIG_VERSION 2",
        "",
        'printf("%d\\n",(int)(LIB_CONFIG_VERSION));',
    ),
    "tls_version": (
        "c",
        "#define TLS_VERSION 12",
        "#define TLS_VERSION 13",
        "",
        'printf("%d\\n",(int)(TLS_VERSION));',
    ),
    "moved_changed": (
        "c",
        "#define CAP 16",
        "#define CAP 17\x0c",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "dep_private_header": (
        "c",
        "#define UNIT 4\x0c#define CAP (UNIT*2)",
        "#define UNIT 5\x0c#define CAP (UNIT*2)",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "macro_of_an_included_header": (
        "c",
        "#define UNIT 4\f#define CAP 16",
        "#define UNIT 5\f#define CAP 16",
        "",
        'printf("%d\\n", UNIT);',
    ),
    "value_beside_a_new_system_header": (
        "c",
        "#define CAP 16",
        "#include <stdint.h>\n#define CAP 17",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "removed_beside_a_new_system_header": (
        "c++",
        "#define CAP 16",
        "#include <string>",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "value_beside_a_lost_system_header": (
        "c",
        "#include <limits.h>\n#define CAP(x) ((x) + 1)",
        "#define CAP(x) ((x) + 2)",
        "",
        'printf("%d\\n",(int)(CAP(1)));',
    ),
    "value_through_a_new_system_macro": (
        "c",
        "#define CAP 127",
        "#include <stdint.h>\n#define CAP UINT8_MAX",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "the_system_header_a_macro_needs_is_gone": (
        "c",
        "#include <stdint.h>\n#define CAP UINT8_MAX",
        "#define CAP UINT8_MAX",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "a_system_header_defines_it_otherwise": (
        "c",
        "#define PIPE_BUF 512",
        "#include <linux/limits.h>",
        "",
        'printf("%d\\n",(int)(PIPE_BUF));',
    ),
    "changed_beside_a_raw_string": (
        "c++",
        '#define CAP 1\ninline const char *t() { return R"(\n#undef CAP\n)"; }',
        '#define CAP 2\ninline const char *t() { return R"(\n#undef CAP\n)"; }',
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "pub_and_private_change": (
        "c",
        "#define UNIT 4\x0c#define CAP 8",
        "#define UNIT 5\x0c#define CAP 9",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "cast_if": (
        "c",
        "#define CAP 16",
        "#define CAP ((int)16)",
        "",
        '\n#if CAP > 8\nputs("big");\n#endif\n',
    ),
    "if_width": (
        "c",
        "#define ALL 0xffffffff",
        "#define ALL (~0u)",
        "",
        '\n#if ALL == 0xffffffff\nputs("eq");\n#else\nputs("ne");\n#endif\n',
    ),
    "gate": (
        "c",
        "#define HAS_A 1\n#if HAS_A\n#define A 1\n#endif",
        "#define HAS_A 0\n#if HAS_A\n#define A 1\n#endif",
        "",
        'printf("%d\\n",(int)(A));',
    ),
    "type_name": (
        "c",
        "#define lib_t int",
        "#define lib_t long",
        "",
        'printf("%d\\n",(int)(sizeof(lib_t)));',
    ),
    "wide": (
        "c",
        '#define S L"\\x141"',
        '#define S L"\\x41"',
        "",
        'printf("%d\\n",(int)(S[0]));',
    ),
    "utf8": (
        "c",
        '#define S "\\xe9"',
        '#define S "é"',
        "",
        'printf("%d\\n",(int)(sizeof(S)));',
    ),
    "tls_hidden_method": (
        "c++",
        "struct A{int size(){return 1;}};",
        "struct A{int size(){return 1;}};\n#define size() count()",
        "",
        'A a;printf("%d\\n",(int)(a.size()));',
    ),
    "initializer": (
        "c",
        "#define INIT { 0, 1 }",
        "#define INIT { 0, 2 }",
        "",
        'int a[2]=INIT;printf("%d\\n",(int)(a[1]));',
    ),
    "do_while": (
        "c",
        "#define SET(x) do { x = 1; } while (0)",
        "#define SET(x) { x = 1; }",
        "",
        'int a=0; if(a) SET(a); else a=2;printf("%d\\n",(int)(a));',
    ),
}

_SAME: dict[str, _Edit] = {
    "release": (
        "c",
        '#define LIB_VERSION_MAJOR 1\n#define LIB_VERSION_MINOR 1\n#define LIB_VERSION_PATCH 0\n#define LIB_VERSION_NUM ((LIB_VERSION_MAJOR<<16)|(LIB_VERSION_MINOR<<8)|LIB_VERSION_PATCH)\n#define LIB_S2(x) #x\n#define LIB_S(x) LIB_S2(x)\n#define LIB_VERSION_STR LIB_S(LIB_VERSION_MAJOR) "." LIB_S(LIB_VERSION_MINOR) "." LIB_S(LIB_VERSION_PATCH)\n#define LIB_CHECK(a,b) (LIB_VERSION_MAJOR > (a) || LIB_VERSION_MINOR >= (b))\n#define LIB_TITLE "lib " LIB_VERSION_STR\n',
        '#define LIB_VERSION_MAJOR 1\n#define LIB_VERSION_MINOR 2\n#define LIB_VERSION_PATCH 0\n#define LIB_VERSION_NUM ((LIB_VERSION_MAJOR<<16)|(LIB_VERSION_MINOR<<8)|LIB_VERSION_PATCH)\n#define LIB_S2(x) #x\n#define LIB_S(x) LIB_S2(x)\n#define LIB_VERSION_STR LIB_S(LIB_VERSION_MAJOR) "." LIB_S(LIB_VERSION_MINOR) "." LIB_S(LIB_VERSION_PATCH)\n#define LIB_CHECK(a,b) (LIB_VERSION_MAJOR > (a) || LIB_VERSION_MINOR >= (b))\n#define LIB_TITLE "lib " LIB_VERSION_STR\n',
        "",
        'printf("%d\\n",(int)(LIB_CHECK(1,0)));',
    ),
    "paramrename": (
        "c",
        "#define F(x) ((x)*2)",
        "#define F(value) ((value)*2)",
        "",
        'printf("%d\\n",(int)(F(2)));',
    ),
    "hex": ("c", "#define F 0x10", "#define F 16", "", 'printf("%d\\n",(int)(F));'),
    "disabled": (
        "c",
        "#if 0\n#define F 1\n#define G(x) x\n#endif\n#define K 1",
        "#if 0\n#define F 2\n#define G(x) -x\n#endif\n#define K 1",
        "",
        'printf("%d\\n",(int)(K));',
    ),
    "guard_rename": (
        "c",
        "#ifndef LIB_API_H\n#define LIB_API_H\n#define K 1\nint api(void);\n#endif",
        "#ifndef LIB_API2_H\n#define LIB_API2_H\n#define K 1\nint api(void);\n#endif",
        "",
        'printf("%d\\n",(int)(K));',
    ),
    "a_new_system_header": (
        "c",
        "#define CAP 16\n#define WIDTH(x) ((x) * 8)",
        "#include <stdint.h>\n#define CAP 16\n#define WIDTH(x) ((x) * 8)",
        "",
        'printf("%d\\n",(int)(WIDTH(CAP)));',
    ),
    "a_new_system_header_a_macro_named": (
        "c",
        "#define CAP UINT8_MAX",
        "#include <stdint.h>\n#define CAP UINT8_MAX",
        "#include <stdint.h>",
        'printf("%d\\n",(int)(CAP));',
    ),
    "a_system_header_defines_the_same": (
        "c",
        "#ifndef INT64_MIN\n#define INT64_MIN (-9223372036854775807L - 1)\n#endif",
        "#include <stdint.h>\n#ifndef INT64_MIN\n"
        "#define INT64_MIN (-9223372036854775807L - 1)\n#endif",
        "",
        'printf("%ld\\n",(long)(INT64_MIN));',
    ),
    "a_pushed_macro": (
        "c",
        "#define CAP 1",
        '#define CAP 1\n#pragma push_macro("CAP")\n#undef CAP\n#define CAP 9\n'
        '#pragma pop_macro("CAP")',
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "moved": (
        "c",
        "#define CAP 16",
        "#define CAP 16\x0c",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "private_header_macro": (
        "c",
        "#define _HAVE_X 1\x0c#define CAP 4",
        "#define _HAVE_X 2\x0c#define CAP 4",
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
}


#: Edits a client sees and the comparison does not report.
_UNREPORTED: dict[str, _Edit] = {
    "changed_behind_a_pushed_macro": (
        "c",
        '#define CAP 1\n#pragma push_macro("CAP")\n#undef CAP\n#define CAP 9\n'
        '#pragma pop_macro("CAP")',
        '#define CAP 2\n#pragma push_macro("CAP")\n#undef CAP\n#define CAP 9\n'
        '#pragma pop_macro("CAP")',
        "",
        'printf("%d\\n",(int)(CAP));',
    ),
    "spelling_made_a_string": (
        "c",
        "#define CAP 16",
        "#define CAP (4 * 4)",
        "#define STR_(x) #x\n#define STR(x) STR_(x)",
        "puts(STR(CAP));",
    ),
    "branch_the_header_did_not_take": (
        "c",
        "#ifdef LIB_LARGE\n#define CAP 64\n#else\n#define CAP 16\n#endif",
        "#ifdef LIB_LARGE\n#define CAP 128\n#else\n#define CAP 16\n#endif",
        "",
        'printf("%d\\n", CAP);',
    ),
}

_TWO_PART_RELEASE: _Edit = (
    "c",
    "#define {0}_VERSION_MAJOR 1\n#define {0}_VERSION_MINOR 4",
    "#define {0}_VERSION_MAJOR 1\n#define {0}_VERSION_MINOR 5",
    "",
    'printf("%d\\n", {0}_VERSION_MINOR >= 4);',
)


def _write(root: Path, text: str) -> None:
    config, _, body = text.rpartition("\f")
    root.mkdir()
    (root / "cfg.h").write_text(f"#pragma once\n{config}\n")
    include = '#include "cfg.h"\n' if config else ""
    # An include guard of its own makes a header no ``#pragma once`` has.
    once = "" if body.startswith("#ifndef") and "_H" in body else "#pragma once\n"
    (root / "api.h").write_text(f"{once}{include}{body}\nint api(void);\n")


def _printed(
    root: Path, compiler: str, client: str, flags: tuple[str, ...]
) -> str | None:
    """What the client prints with this side's header, None when it is rejected."""
    built = subprocess.run(
        [compiler, "-w", *flags, client]
        + ["-I", root, "-L", root, "-lapi", "-o", root / "c"],
        capture_output=True,
        text=True,
    )
    if built.returncode:
        return None
    env = {"LD_LIBRARY_PATH": str(root)}
    return subprocess.run(
        [root / "c"], env=env, capture_output=True, text=True, check=True
    ).stdout


def _measure_and_compare(
    tmp_path: Path,
    backend: str,
    edit: _Edit,
    flags: tuple[str, ...] = (),
    *,
    directory: bool = False,
) -> tuple[str | None, str | None, str]:
    """The client on the old and on the new header, and the reported verdict."""
    if not shutil.which(backend):
        pytest.skip("missing native frontend")
    language, old, new, declarations, statements = edit
    compiler, suffix = ("gcc", "c") if language == "c" else ("g++", "cpp")
    client = tmp_path / f"client.{suffix}"
    client.write_text(
        f'#include <stdio.h>\n#include "api.h"\n{declarations}\n'
        f"int main(void) {{ {statements}\nreturn 0; }}\n"
    )
    source = tmp_path / f"api.{suffix}"
    source.write_text(
        '#include "api.h"\nint api(void) { return 1; }\n'
        "int lg(const char *f, ...) { return 0; }\n"
    )
    args: list[object] = ["compare"]
    printed = []
    for side, text in (("old", old), ("new", new)):
        root = tmp_path / side / "include"
        root.parent.mkdir()
        _write(root, text)
        if directory:
            (root / "other.h").write_text("#pragma once\n#define OTHER 1\n")
        subprocess.run(
            [compiler, "-w", "-g0", "-s", "-shared", "-fPIC", source, "-I", root]
            + ["-o", root / "libapi.so"],
            check=True,
        )
        args += [
            root / "libapi.so",
            "-H",
            f"{side}={root if directory else root / 'api.h'}",
        ]
        printed.append(_printed(root, compiler, str(client), flags))
    assert printed[0] is not None, "the client is of the old header"
    if language == "c":
        args += ["--set", "compile.lang=c"]
    report = tmp_path / "report.json"
    args += ["--set", f"compile.frontend={backend}", "-o", f"json={report}"]
    result = CliRunner().invoke(main, [str(a) for a in args])
    assert report.exists(), result.output
    return printed[0], printed[1], json.loads(report.read_text())["verdict"]


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("name", sorted(_CHANGED))
def test_an_edit_a_client_sees_is_not_compatible(
    tmp_path: Path, backend: str, name: str
) -> None:
    before, after, verdict = _measure_and_compare(tmp_path, backend, _CHANGED[name])
    assert before != after
    assert verdict in ("COMPATIBLE_WITH_RISK", "API_BREAK")


#: The edits whose meaning depends on where else a macro is defined, and samples.
_ACROSS_HEADERS = sorted(
    name
    for name, edit in (_CHANGED | _SAME).items()
    if "#include" in edit[1] + edit[2]
    or "\f" in edit[1] + edit[2]
    or name in ("gate", "hides_field", "guard_rename", "release", "a_pushed_macro")
)


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("name", _ACROSS_HEADERS)
def test_a_directory_of_headers_is_compared_like_one_header(
    tmp_path: Path, backend: str, name: str
) -> None:
    edit = (_CHANGED | _SAME)[name]
    before, after, verdict = _measure_and_compare(
        tmp_path, backend, edit, directory=True
    )
    assert (before == after) is (name in _SAME)
    assert (verdict in ("NO_CHANGE", "COMPATIBLE")) is (name in _SAME)


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("name", sorted(_SAME))
def test_an_edit_no_client_sees_is_compatible(
    tmp_path: Path, backend: str, name: str
) -> None:
    before, after, verdict = _measure_and_compare(tmp_path, backend, _SAME[name])
    assert before == after
    assert verdict in ("NO_CHANGE", "COMPATIBLE")


@pytest.mark.parametrize("directory", [False, True])
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_lost_system_header_is_no_macro_edit(
    tmp_path: Path, backend: str, directory: bool
) -> None:
    """A client of the macro sees nothing. One that took ``std::vector`` from the
    header does, so the include is what the report names, as a risk."""
    edit = (
        "c++",
        "#include <vector>\n#define CAP 16",
        "#define CAP 16",
        "",
        'printf("%d\\n",(int)(CAP));',
    )
    before, after, verdict = _measure_and_compare(
        tmp_path, backend, edit, directory=directory
    )
    assert before == after
    assert verdict == "COMPATIBLE_WITH_RISK"
    changes = json.loads((tmp_path / "report.json").read_text())["changes"]
    kinds = {c["kind"] for c in changes}
    assert "foreign_include_removed" in kinds
    assert not any("macro" in kind for kind in kinds)


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_the_release_number_is_reported_as_one(tmp_path: Path, backend: str) -> None:
    _measure_and_compare(tmp_path, backend, _SAME["release"])
    changes = json.loads((tmp_path / "report.json").read_text())["changes"]
    found = {(c["kind"], c["symbol"]) for c in changes}
    assert ("public_macro_version_changed", "LIB_VERSION_MINOR") in found
    assert ("public_macro_version_changed", "LIB_VERSION_NUM") in found


@pytest.mark.known_gap_canary
@pytest.mark.parametrize("name", sorted(_UNREPORTED))
def test_a_macro_edit_that_is_not_reported(tmp_path: Path, name: str) -> None:
    edit = _UNREPORTED[name]
    flags = ("-DLIB_LARGE",) if name == "branch_the_header_did_not_take" else ()
    before, after, verdict = _measure_and_compare(tmp_path, "clang", edit, flags)
    assert before != after
    assert verdict == "NO_CHANGE"


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("stem", ["LIBAPI", "TLS"])
def test_a_release_of_two_numbers_is_the_librarys_by_name(
    tmp_path: Path, backend: str, stem: str
) -> None:
    """The library is ``libapi``: ``TLS_VERSION_MAJOR`` may be a protocol's."""
    language, *texts = _TWO_PART_RELEASE
    edit = (language, *(text.format(stem) for text in texts))
    before, after, verdict = _measure_and_compare(tmp_path, backend, edit)
    assert before == after
    assert verdict == ("API_BREAK" if stem == "TLS" else "COMPATIBLE")
