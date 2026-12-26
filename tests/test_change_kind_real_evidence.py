# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Change kinds read from headers, debug information, build data and sources.

The build and source pairs hand abicheck the compile commands and the source
tree that produced each library, the way a CI job would.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests._real_builds import (
    Pair,
    Tree,
    _kinds,
    case,
    check,
    compare_pair,
    require,
    run_compare as compare,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
]

_HEADER = ("-H", "old={old}/api.h", "-H", "new={new}/api.h")
_CXX = ("g++", "castxml")
_C = ("gcc", "castxml")


def _cxx(header: str, source: str = "", flags: str = "") -> Tree:
    return Tree(
        {"api.h": header, "a.cpp": f'#include "api.h"\n{source}'},
        (f"g++ -g -shared -fPIC {flags} a.cpp -o l.so",),
    )


def _c(header: str, source: str, compiler: str = "gcc") -> Tree:
    return Tree(
        {"api.h": header, "a.c": f'#include "api.h"\n{source}'},
        (f"{compiler} -g -shared -fPIC a.c -o l.so",),
    )


_NONNULL = "__attribute__((nonnull)) void f(int *);\n"
_TAKES_POINTER = "void f(int *);\n"
_NOTHING = "void f(int *p) {}\n"
_I386 = "clang --target=i386-linux-gnu -nostdlib -fuse-ld=lld"
_TIME = "struct E { time_t t; };\nvoid f(struct E *);\n"
_BASES = "struct A { int a; };\nstruct B { int b; };\n"
_CLASS = "struct S { virtual void v(); __attribute__((visibility({}))) void w(); };\n"
_BANNER = "extern const char banner[];\n"
_LAYOUT_BY_MACRO = (
    "#ifdef BIG\nunion S { int a; long b; };\n"
    "#else\nstruct S { char q[40]; };\n#endif\nint u(S *);\n"
)
_ALIGNED = (
    "#if BIG == 1\nstruct alignas(8) S { int a; };\n"
    "#elif BIG == 2\nstruct alignas(16) S { int a; };\n"
    "#else\nunion S { char q[40]; };\n#endif\nint u(S *);\n"
)
_SIZE = "int u(S *s) { return sizeof(*s); }\n"

HEADERS = [
    case(
        "func_contract_attribute_added",
        old=_c(_TAKES_POINTER, _NOTHING),
        new=_c(_NONNULL, _NOTHING),
        args=_HEADER,
        needs=_C,
    ),
    case(
        "func_contract_attribute_removed",
        old=_c(_NONNULL, _NOTHING),
        new=_c(_TAKES_POINTER, _NOTHING),
        args=_HEADER,
        needs=_C,
    ),
    case(
        "param_restrict_changed",
        old=_c("void f(int *restrict p);\n", _NOTHING),
        new=_c(_TAKES_POINTER, _NOTHING),
        args=_HEADER,
        needs=_C,
    ),
    case(
        "symbol_size_changed_const_object",
        old=_c(_BANNER, 'const char banner[] = "a";\n'),
        new=_c(_BANNER, 'const char banner[] = "abcdef";\n'),
        args=_HEADER,
        needs=_C,
    ),
    case(
        "time64_abi_changed",
        old=_c("typedef long time_t;\n" + _TIME, "void f(struct E *e) {}\n", _I386),
        new=_c(
            "typedef long long time_t;\n" + _TIME, "void f(struct E *e) {}\n", _I386
        ),
        args=_HEADER,
        needs=("clang", "ld.lld", "castxml"),
    ),
    case(
        "func_pure_virtual_added",
        old=_cxx(
            "struct S { void v(); virtual ~S(); };\n", "S::~S() {}\nvoid S::v() {}\n"
        ),
        new=_cxx(
            "struct S { virtual void v() = 0; virtual ~S(); };\n",
            "S::~S() {}\nvoid S::v() {}\n",
        ),
        args=_HEADER,
        needs=_CXX,
    ),
    case(
        "std_reexport_removed",
        old=_cxx(
            "#include <string>\nnamespace lib { using std::string; int f(); }\n",
            "int lib::f() { return 1; }\n",
        ),
        new=_cxx(
            "#include <string>\nnamespace lib { int f(); }\n",
            "int lib::f() { return 1; }\n",
        ),
        args=_HEADER,
        needs=_CXX,
    ),
    case(
        "virtual_base_offset_changed",
        old=_cxx(_BASES + "struct D : virtual A, virtual B { D(); };\n", "D::D() {}\n"),
        new=_cxx(_BASES + "struct D : virtual B, virtual A { D(); };\n", "D::D() {}\n"),
        args=_HEADER,
        needs=_CXX,
    ),
    case(
        "type_visibility_changed",
        old=_cxx(
            'struct __attribute__((visibility("default"))) S '
            "{ virtual void v(); void w(); };\n",
            "void S::v() {}\nvoid S::w() {}\n",
        ),
        new=_cxx(
            'struct __attribute__((visibility("hidden"))) S { virtual void v();'
            ' __attribute__((visibility("default"))) void w(); };\n',
            "void S::v() {}\nvoid S::w() {}\n",
        ),
        args=_HEADER,
        needs=_CXX,
    ),
    case(
        "header_binary_context_mismatch",
        old=_cxx(_LAYOUT_BY_MACRO, _SIZE),
        new=_cxx(_LAYOUT_BY_MACRO, _SIZE, "-DBIG"),
        args=(*_HEADER, "--set", "compile.frontend=clang"),
        needs=("g++", "clang"),
    ),
    case(
        "struct_alignment_changed",
        old=_cxx(_ALIGNED, _SIZE, "-gdwarf-5 -DBIG=1"),
        new=_cxx(_ALIGNED, _SIZE, "-gdwarf-5 -DBIG=2"),
        args=(*_HEADER, "--set", "compile.frontend=clang"),
        needs=("g++", "clang"),
    ),
]


def _binary(source: str, flags: str = "", versions: str = "V1") -> Tree:
    return Tree(
        {"a.cpp": source, "v.map": f"{versions} {{ global: *; }};\n"},
        (f"g++ -g -shared -fPIC {flags} a.cpp -o l.so",),
    )


_MATH = 'extern "C" float f(float x) { return x; }\n'
_FAST = "-O2 -ffast-math -grecord-gcc-switches"
_VIRTUAL = "struct S { virtual void v(); };\nvoid S::v() {}\n"
_VERSIONED = "-Wl,--version-script=v.map"
_USES_STD = (
    "namespace std {{ inline namespace __{} {{ struct S {{ int a; }}; }} }}\n"
    "void f(std::S *) {{}}\n"
)
_UNNAMED = (
    "union U {{ int a; struct {{ {} }}; }};\n"
    'extern "C" int use(union U *u) {{ return u->a; }}\n'
)

BINARIES = [
    case(
        "vector_abi_changed",
        old=_binary(_MATH, _FAST),
        new=_binary(_MATH, f"{_FAST} -mveclibabi=svml"),
        needs=("g++",),
    ),
    case(
        "vtable_symbol_identity_changed",
        old=_binary(_VIRTUAL, _VERSIONED),
        new=_binary(_VIRTUAL, _VERSIONED, "V2"),
        needs=("g++",),
    ),
    case(
        "libcpp_abi_version_changed",
        old=_binary(_USES_STD.format(1)),
        new=_binary(_USES_STD.format(2)),
        needs=("g++",),
    ),
    case(
        "struct_field_offset_changed",
        old=_binary(_UNNAMED.format("int x; char c;")),
        new=_binary(_UNNAMED.format("char c; int x;")),
        needs=("g++",),
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), [*HEADERS, *BINARIES])
def test_headers_and_debug_info_produce_and_explain_the_kind(
    kinds: tuple[str, ...], pair: Pair, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)


def test_a_position_dependent_program_is_reported_from_its_dumps(
    tmp_path: Path,
) -> None:
    """``compare`` takes no program as a library, but does take its dump."""
    from click.testing import CliRunner

    from abicheck.cli import main

    require("gcc")
    link = "gcc -rdynamic -nostartfiles -Wl,-e,f"
    dumps = []
    for side, flags in (("old", "-pie -fPIE"), ("new", "-no-pie")):
        root = tmp_path / side
        root.mkdir()
        source = {"a.c": "int f(int x) { return x; }\n"}
        Tree(source, (f"{link} {flags} a.c -o app",)).build(root)
        dumps.append(str(root / "app.abi.json"))
        dumped = CliRunner().invoke(main, ["dump", str(root / "app"), "-o", dumps[-1]])
        assert dumped.exit_code == 0, dumped.output
    report = compare(dumps)
    assert "pie_disabled" in {c["kind"] for c in report["changes"]}
    check(report, ())


@dataclass(frozen=True)
class Project:
    """A clang project and the compile commands of its build."""

    files: dict[str, str]
    #: Compile flags for every source, or per source file.
    flags: str | dict[str, str] = ""
    link: str = ""

    def commands(self, root: Path) -> list[dict[str, str]]:
        out = []
        for name in (f for f in self.files if f.endswith(".cpp")):
            flags = self.flags if isinstance(self.flags, str) else self.flags[name]
            out.append(
                {
                    "directory": str(root),
                    "file": str(root / name),
                    "command": f"clang++ -g -fPIC -Iinclude {flags} -c {name}"
                    f" -o {name}.o",
                }
            )
        return out

    def build(self, root: Path) -> None:
        root.mkdir()
        commands = self.commands(root)
        objects = " ".join(f"{name}.o" for name in self.files if name.endswith(".cpp"))
        link = f"clang++ -shared {self.link} {objects} -o l.so"
        Tree(self.files, (*(c["command"] for c in commands), link)).build(root)
        (root / "compile_commands.json").write_text(
            json.dumps(commands), encoding="utf-8"
        )


def _project(header: str, source: str, **more: str) -> Project:
    files = {
        "include/api.h": header,
        "a.cpp": f'#include "api.h"\n{source}',
        **{
            name.replace("__", "/").replace("_dot_", "."): t for name, t in more.items()
        },
    }
    return Project(files)


def _flags(flags: str | dict[str, str], link: str = "", **files: str) -> Project:
    base = {"include/api.h": _DECL, "a.cpp": f'#include "api.h"\n{_F}'}
    return Project(
        {**base, **{f"{name}.cpp": text for name, text in files.items()}}, flags, link
    )


_DECL = "int f(int x);\n"
_F = "int f(int x) { return x; }\n"
_Q = "int q() { return 1; }\n"
_ARM = "--target=arm-linux-gnueabi"
_ARM_LINK = f"{_ARM} -nostdlib -fuse-ld=lld"

BUILD = [
    (("sanitizer_mode_changed",), _flags(""), _flags("-fsanitize=address")),
    (
        ("whole_program_vtables_mode_changed",),
        _flags("", "-fuse-ld=lld"),
        _flags("-fwhole-program-vtables -flto", "-flto -fuse-ld=lld"),
    ),
    (("stdlib_debug_mode_changed",), _flags(""), _flags("-D_GLIBCXX_DEBUG")),
    (
        ("compile_context_conflict",),
        _flags({"a.cpp": "", "b.cpp": ""}, b=_Q),
        _flags({"a.cpp": "-fexceptions -DM=1", "b.cpp": "-fno-exceptions -DM=2"}, b=_Q),
    ),
    (
        ("float_abi_changed",),
        _flags(f"{_ARM} -mfloat-abi=softfp", _ARM_LINK),
        _flags(f"{_ARM} -mfloat-abi=hard", _ARM_LINK),
    ),
    (
        ("toolchain_version_changed",),
        _flags("--target=x86_64-linux-gnu"),
        _flags("--target=x86_64-pc-linux-gnu"),
    ),
]


def _compare_projects(
    old: Project, new: Project, tmp: Path, *extra: str, headers: bool
) -> dict[str, object]:
    require("clang++", "ld.lld")
    args = []
    for side, project in (("old", old), ("new", new)):
        root = tmp / side
        project.build(root)
        args += [str(root / "l.so")]
        extra += ("--build-info", f"{side}={root / 'compile_commands.json'}")
        if headers:
            extra += ("-H", f"{side}={root / 'include'}", "--sources", f"{side}={root}")
    return compare([*args, *extra])


@pytest.mark.parametrize(("kinds", "old", "new"), BUILD, ids=[b[0][0] for b in BUILD])
def test_build_data_produces_and_explains_the_kind(
    kinds: tuple[str, ...], old: Project, new: Project, tmp_path: Path
) -> None:
    report = _compare_projects(old, new, tmp_path, "--depth", "build", headers=False)
    check(report, kinds)


_TEMPLATE = "template <class X> X tw(X x) { return x + x; }\n"
_GENERATED = '#include "generated/c.h"\n' + _DECL
_HANDLE = "typedef struct { int a; } *P;\nint f(P);\n"
_USE_HANDLE = "int f(P p) { return p->a; }\n"
_MANY = _DECL + "".join(f"int g{i}(int);\n" for i in range(1, 7))
_OTHER = "int other(int x) { return x; }\n"
_HIDDEN = "int hid(int x) { return x; }\n"
_CALLER = "static int h(int x) {{ return x; }}\nint f(int x) {{ return {}; }}\nint q() {{ return h(1); }}\n"
_DEFAULTS = (
    "template <class T> struct W {{ int m(int y = {}) {{ return y; }} }};\n"
    "extern template struct W<int>;\n" + _DECL
)
_ONE_OR_TWO = (
    "#ifdef BIG\nstruct S { int a; long b; };\n#else\nstruct S { int a; };\n#endif\n"
    + _DECL
)
_ALIAS_IF_BIG = "#ifdef BIG\ntypedef {} A;\n#endif\n" + _DECL
_USE_ALIAS = '#define BIG\n#include "api.h"\nint q() { return sizeof(A); }\n'


def _helper_in(name: str, helper: str) -> Project:
    source = (
        f"static int {helper}(int x) {{ return x; }}\n"
        f"int f(int x) {{ return {helper}(x); }}\n"
    )
    return Project(
        {"include/api.h": _DECL, f"src/{name}.cpp": f'#include "api.h"\n{source}'}
    )


_CALLS_H = "int f(int x) { return h(0) + x; }\n"

SOURCES = [
    (
        ("declaration_identity_reconciled",),
        _helper_in("one", "alpha"),
        _helper_in("two", "beta"),
    ),
    (("uninstantiated_template_removed",), _project(_TEMPLATE + _DECL, _F), _flags("")),
    (
        ("default_argument_changed",),
        _project(_DEFAULTS.format(1), _F + "template struct W<int>;\n"),
        _project(_DEFAULTS.format(2), _F + "template struct W<int>;\n"),
    ),
    (
        ("public_typedef_target_changed",),
        # Only the source that defines BIG sees the alias; the header scan does not.
        _project(_ALIAS_IF_BIG.format("int"), _F, b_dot_cpp=_USE_ALIAS),
        _project(_ALIAS_IF_BIG.format("long"), _F, b_dot_cpp=_USE_ALIAS),
    ),
    (
        ("generated_header_changed",),
        _project(_GENERATED, _F, include__generated__c_dot_h="typedef int cfg_t;\n"),
        _project(_GENERATED, _F, include__generated__c_dot_h="typedef long cfg_t;\n"),
    ),
    (
        ("declaration_coordinates_shifted",),
        _project(_HANDLE, _USE_HANDLE),
        _project("\n\n\n\n" + _HANDLE, _USE_HANDLE),
    ),
    (
        ("call_graph_public_entry_reachability_changed",),
        _project(_DECL, _CALLER.format("x")),
        _project(_DECL, _CALLER.format("h(x)")),
    ),
    (
        ("odr_source_conflict",),
        _project("struct S { int a; };\n" + _DECL, _F),
        _project(
            _ONE_OR_TWO,
            _F,
            b_dot_cpp='#define BIG\n#include "api.h"\nint q(S *s) { return s->a; }\n',
        ),
    ),
    (
        ("public_reachability_changed",),
        _project(_DECL, "int hid(int x);\nint f(int x) { return hid(x); }\n" + _HIDDEN),
        _project(
            _DECL + "int hid(int x);\n", "int f(int x) { return hid(x); }\n" + _HIDDEN
        ),
    ),
    (
        ("public_dependency_role_changed",),
        _project("struct D { int a; };\nvoid f(D);\n", "void f(D d) {}\n"),
        _project("struct D { int a; };\nD f(D);\n", "D f(D d) { return d; }\n"),
    ),
    (
        (
            "source_surface_dso_mismatch",
            "source_binary_provenance_mismatch",
        ),
        _project(_MANY, _F),
        _project(_MANY, _OTHER),
    ),
]


_GUARDED = (
    "#ifndef HAVE_CLAMP\n#define HAVE_CLAMP\n"
    "static inline int clamp(int x) {{ return x > {0} ? {0} : x; }}\n#endif\n"
)


def _two_headers(second: str) -> Project:
    """Two sources, each including its own header next to the public one."""
    return Project(
        {
            "include/api.h": "int f(int x);\nint g(int x);\n",
            "include/one.h": _GUARDED.format(9),
            "include/two.h": second,
            "a.cpp": '#include "one.h"\nint f(int x) { return clamp(x); }\n',
            "b.cpp": '#include "two.h"\nint g(int x) { return x; }\n',
        }
    )


SOURCES += [
    (
        ("declaration_identity_reconciled_unresolved",),
        _project(_DECL, "static int h(int) { return 1; }\n" + _CALLS_H),
        _project(_DECL, "static int h(long) { return 1; }\n" + _CALLS_H),
    ),
    (
        ("identity_collision_detected",),
        _two_headers("int other(int x);\n"),
        _two_headers(_GUARDED.format(5)),
    ),
]


@pytest.mark.parametrize(
    ("kinds", "old", "new"), SOURCES, ids=[s[0][0] for s in SOURCES]
)
def test_source_replay_produces_and_explains_the_kind(
    kinds: tuple[str, ...], old: Project, new: Project, tmp_path: Path
) -> None:
    require("castxml")
    extra = ["--depth", "source", "--diagnostic-comparison"]
    check(_compare_projects(old, new, tmp_path, *extra, headers=True), kinds)


def test_a_lost_mapping_is_reported_when_no_header_finding_names_the_symbol(
    tmp_path: Path,
) -> None:
    """Headers declared as C name ``f``, the C++ sources and library ``_Z1fi``.

    Read as C++, the headers name ``_Z1fi`` too: ``func_visibility_changed``
    then says the same, and the two source findings are dropped as its repeat.
    """
    require("castxml")
    config = tmp_path / "c.yml"
    config.write_text("compile:\n  lang: c\n", encoding="utf-8")
    extra = ["--depth", "source", "--diagnostic-comparison", "--config", str(config)]
    report = _compare_projects(
        _project(_MANY, _F), _project(_MANY, _OTHER), tmp_path, *extra, headers=True
    )
    found = set(_kinds(report))
    assert "source_decl_binary_symbol_mismatch" in found
    assert "source_to_binary_mapping_changed" in found
    check(report, ())


def test_a_role_change_beside_an_unreadable_source_is_reported_as_unknown(
    tmp_path: Path,
) -> None:
    """A compile database that still names a deleted source gives a partial graph,
    which cannot say which roles a dependency did not have."""
    header = "struct S {{ int a; }};\n{} f(S *s);\n"
    old = _project(header.format("int"), "int f(S *s) { return s->a; }\n")
    new = _project(header.format("S"), "S f(S *s) { return *s; }\n")

    class Stale(Project):
        def commands(self, root: Path) -> list[dict[str, str]]:
            (entry,) = super().commands(root)
            return [entry, {**entry, "file": str(root / "deleted.cpp")}]

        def build(self, root: Path) -> None:
            Project(self.files).build(root)
            database = json.dumps(self.commands(root))
            (root / "compile_commands.json").write_text(database, encoding="utf-8")

    complete = _compare_projects(old, new, _subdir(tmp_path, "complete"), headers=True)
    kinds = {c["kind"] for c in complete["changes"]}
    assert "public_dependency_role_changed" in kinds
    assert "public_dependency_role_unknown" not in kinds
    stale = _compare_projects(
        Stale(old.files), new, _subdir(tmp_path, "stale"), headers=True
    )
    check(stale, ("public_dependency_role_unknown",))
    assert "public_dependency_role_changed" not in {c["kind"] for c in stale["changes"]}


def test_declarations_that_only_share_a_name_are_no_identity_collision(
    tmp_path: Path,
) -> None:
    """A header seen by two sources, overloads, a redeclaration, one C function
    declared in two namespaces, static members, and an identical copy."""
    shared = (
        "#pragma once\nstatic inline int half(int x) { return x / 2; }\n"
        "static inline int half(long x) { return (int)(x / 2); }\n"
        "static inline int late(int x);\n"
        "static inline int late(int x) { return x; }\n"
        "struct A { static int make() { return 1; } };\n"
        "struct B { static int make() { return 2; } };\n"
        "namespace n { static inline int half(int x) { return x; } }\n"
        'namespace p { extern "C" int c_api(int); }\n'
        'namespace q { extern "C" int c_api(int); }\n'
    )
    files = {
        "include/api.h": "int f(int x);\nint g(int x);\n",
        "include/shared.h": shared,
        "include/one.h": _GUARDED.format(9),
        "include/two.h": _GUARDED.format(9),
        "a.cpp": '#include "shared.h"\n#include "one.h"\n' + _F,
        "b.cpp": '#include "shared.h"\n#include "two.h"\nint g(int x) { return x; }\n',
    }
    more = {**files, "include/api.h": files["include/api.h"] + "int k(int x);\n"}
    more["b.cpp"] += "int k(int x) { return x; }\n"
    report = _compare_projects(Project(files), Project(more), tmp_path, headers=True)
    kinds = {c["kind"] for c in report["changes"]}
    assert "func_added" in kinds
    assert "identity_collision_detected" not in kinds


def _subdir(tmp: Path, name: str) -> Path:
    path = tmp / name
    path.mkdir()
    return path


def test_two_types_sharing_a_name_keep_their_identity_between_checkouts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without clang the graph holds CastXML's declarations, where each of two
    same-named types is known by its header's absolute path."""
    require("g++", "castxml")
    header = (
        "#pragma once\nnamespace { struct Opt { int a; }; }\n"
        "inline int use(Opt *o) { return o->a; }\n"
        "struct Opt { long b; int c; };\nint f(int x);\n"
    )
    more = _cxx(header + "int g(int x);\n", _F + "int g(int x) { return x; }\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool in ("sh", "gcc", "g++", "as", "ld", "castxml", "c++filt"):
        if found := shutil.which(tool):
            (tools / tool).symlink_to(found)
    monkeypatch.setenv("PATH", str(tools))
    pair = Pair(_cxx(header, _F), more, args=_HEADER)
    report = compare_pair(pair, tmp_path)
    check(report, ())
    assert "declaration_identity_unchanged" in {c["kind"] for c in report["changes"]}


@pytest.mark.parametrize("target", ["*P", "P", "**P", "P[2]"])
@pytest.mark.parametrize("tag", ["struct", "union"])
def test_an_unnamed_typedef_target_keeps_its_identity_when_it_moves(
    target: str, tag: str, tmp_path: Path
) -> None:
    """Clang spells the target with its line; moving it is not a new target."""
    header = f"typedef {tag} {{ int a; }} {target};\nint f(P *);\n"
    source = "int f(P *) { return 1; }\n"
    old, new = _project(header, source), _project(f"// moved\n\n  {header}", source)
    report = _compare_projects(old, new, tmp_path, "--depth", "source", headers=True)
    kinds = {c["kind"] for c in report["changes"]}  # type: ignore[attr-defined]
    assert "public_typedef_target_changed" not in kinds


def _action_graph(link: str) -> str:
    """What ``bazel aquery --output=jsonproto`` prints for one library."""
    names = ["a.cpp", "a.o", "libl.so"]
    compiled = {
        "targetId": 1,
        "mnemonic": "CppCompile",
        "arguments": [
            "clang++",
            "-g",
            "-fPIC",
            "-Iinclude",
            "-c",
            "a.cpp",
            "-o",
            "a.o",
        ],
        "inputDepSetIds": [1],
        "outputIds": [2],
        "primaryOutputId": 2,
    }
    linked = {
        "targetId": 1,
        "mnemonic": "CppLink",
        "arguments": ["clang++", "-shared", "-o", "libl.so", "a.o", *link.split()],
        "inputDepSetIds": [2],
        "outputIds": [3],
        "primaryOutputId": 3,
    }
    return json.dumps(
        {
            "artifacts": [{"id": i, "pathFragmentId": i} for i in (1, 2, 3)],
            "pathFragments": [{"id": i, "label": n} for i, n in enumerate(names, 1)],
            "targets": [{"id": 1, "label": "//:l"}],
            "depSetOfFiles": [
                {"id": 1, "directArtifactIds": [1]},
                {"id": 2, "directArtifactIds": [2]},
            ],
            "actions": [compiled, linked],
        }
    )


def test_a_new_version_script_in_a_bazel_action_graph_is_an_export_policy_change(
    tmp_path: Path,
) -> None:
    require("clang++")
    args: list[str] = []
    for side, link in (("old", ""), ("new", "-Wl,--version-script=v.map")):
        root = tmp_path / side
        project = _flags("", link)
        Project({**project.files, "v.map": "{ global: *; };\n"}, "", link).build(root)
        (root / "aquery.json").write_text(_action_graph(link), encoding="utf-8")
        args += ["--build-info", f"{side}={root / 'aquery.json'}"]
    report = compare([str(tmp_path / s / "l.so") for s in ("old", "new")] + args)
    assert "link_export_policy_changed" in {c["kind"] for c in report["changes"]}
    check(report, ())
