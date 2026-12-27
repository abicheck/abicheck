"""ADR-084: probe the ``BINARY_GATED`` / ``HEADER_OR_SOURCE_GATED`` split on real binaries.

``policy/binary_gated_contract.py`` sorts every ``API_BREAK`` kind by reading
its producer. This module checks that sorting empirically. For each kind in
:data:`PROBES` it compiles a minimal old/new shared library pair with ``-g``,
runs ``abicheck compare`` twice through the CLI (binary plus DWARF only, then
with the headers -- plus, where the producer needs it, the source tree and its
``compile_commands.json`` under ``--depth source``, or a build-configuration
matrix per side; see ``Probe.rich``), and asserts:

* (a) every ``API_BREAK`` kind a binary-only run produces is in
  ``BINARY_GATED``. This is the direction the gate cannot recover from: a
  ``HEADER_OR_SOURCE_GATED`` kind produced binary-only would keep a false
  ``API_BREAK``. It is checked over *every* finding of every probe, not only
  the probed kind;
* (b) a ``BINARY_GATED`` kind the binary-only run produced ends at
  ``COMPATIBLE_WITH_RISK`` there and is ``API_BREAK`` in the header run.

A ``HEADER_OR_SOURCE_GATED`` probe additionally asserts its kind is absent
binary-only and, where the fixture reaches it, present with headers (the
positive control: the fixture really is a trigger).

:data:`UNPROBED` lists every ``API_BREAK`` kind without a probe and why. It is
a shrink-only ratchet: the completeness test fails on a kind in neither table,
and on a kind in both.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from abicheck.model.change_catalog.assembled import API_BREAK_KINDS
from abicheck.policy.binary_gated_contract import (
    BINARY_GATED,
    HEADER_OR_SOURCE_GATED,
    OUT_OF_AXIS,
)
from abiforge.model.friend_template_grants import friend_template_grant_edit
from tests._abicheck_subprocess import abicheck_command
from tests._integration_platform import LINUX_ONLY

pytestmark = [
    pytest.mark.integration,
    # REACHED_BINARY_ONLY records what an ELF + DWARF binary-only run produces.
    # On macOS the DWARF stays in the object files unless dsymutil runs, so a
    # binary-only Mach-O run reaches a different set; the table is ELF-specific.
    LINUX_ONLY,
]

_REPO = Path(__file__).resolve().parent.parent
_CASES = _REPO / "catalog" / "cases"

_API_BREAK_VALUES = {k.value for k in API_BREAK_KINDS}
_BINARY_GATED_VALUES = {k.value for k in BINARY_GATED}
_HEADER_GATED_VALUES = {k.value for k in HEADER_OR_SOURCE_GATED}


@dataclass(frozen=True)
class Probe:
    """An old/new library pair expected to trigger one kind.

    Either ``case`` names a ``catalog/cases`` directory (``v1.h``/``v1.cpp``,
    ``v2.h``/``v2.cpp``), or the four inline texts are used. Inline sources
    are prefixed with ``#include "a.h"``.
    """

    case: str | None = None
    old_h: str = ""
    new_h: str = ""
    old_src: str = ""
    new_src: str | None = None
    #: Whether the header run is expected to reach the kind (positive control).
    header_reaches: bool = True
    #: What the richer run adds to the headers: nothing (``"headers"``), the
    #: source tree with its ``compile_commands.json`` under ``--depth source``
    #: (``"sources"``, L3 + L4), or a build-configuration probe matrix per
    #: side (``"matrix"``). The binary-only run never carries any of them.
    rich: str = "headers"
    #: Whether ``a.cpp`` includes ``a.h``; ``False`` leaves the public header
    #: outside every translation unit, so no build context covers its parse.
    include_header: bool = True
    #: The public header's file name (a module interface is told by its suffix).
    header_name: str = "a.h"
    #: A second translation unit, ``b.cpp`` (both sides, no extra flags).
    second_src: str | None = None
    #: ``-D`` macros the new side's ``a.cpp`` alone is compiled with.
    new_defines: tuple[str, ...] = ()
    #: ``-D`` macros the richer run's header parse uses (``compare -D``).
    parse_defines: tuple[str, ...] = ()
    header_flags: tuple[str, ...] = ()
    #: The minimum C++ standard of each side's matrix (``rich="matrix"``).
    cxx_floor: tuple[int, int] = (17, 17)
    client_body: str | None = None
    #: The text of a second public header, ``b.h``, on each side that has one.
    second_header: tuple[str | None, str | None] = (None, None)


def _inline(
    old_h: str,
    new_h: str,
    old_src: str = "",
    new_src: str | None = None,
    *,
    header_reaches: bool = True,
    **rich: Any,
) -> Probe:
    return Probe(
        old_h=old_h,
        new_h=new_h,
        old_src=old_src,
        new_src=new_src,
        header_reaches=header_reaches,
        **rich,
    )


_FRIEND_GRANT = friend_template_grant_edit()


#: Fixture table keyed by ``ChangeKind`` value.
PROBES: dict[str, Probe] = {
    # -- BINARY_GATED: DWARF-level type, field, enum, member, function facts --
    "type_became_abstract": _inline(
        "struct S { virtual ~S(); virtual int f(); int x; };\nint use(S*);",
        "struct S { virtual ~S(); virtual int f() = 0; int x; };\nint use(S*);",
        "S::~S() {}\nint S::f() { return 1; }\nint use(S* s) { return s->x; }",
        "S::~S() {}\nint use(S* s) { return s->x; }",
    ),
    "type_became_final": Probe(case="case125_class_became_final"),
    # The library keeps the definition, so its debug data shows no change.
    "type_became_opaque": _inline(
        "struct S { int x; };\nint use(S*);",
        "struct S;\nint use(S*);",
        "int use(S* s) { return s->x; }",
        "struct S { int x; };\nint use(S* s) { return s->x; }",
    ),
    "typedef_removed": _inline(
        "typedef int Handle;\nstruct S { Handle h; };\nint use(S*);",
        "struct S { int h; };\nint use(S*);",
        "int use(S* s) { return s->h; }",
    ),
    "enum_became_scoped": _inline(
        "enum E { A, B };\nstruct S { E e; };\nint use(S*);",
        "enum class E { A, B };\nstruct S { E e; };\nint use(S*);",
        "int use(S* s) { return (int)s->e; }",
    ),
    "enum_member_renamed": Probe(case="case31_enum_rename"),
    "field_access_changed": _inline(
        "class S { public: int a; int b; int get(); };\nint use(S*);",
        "class S { public: int a; int get(); private: int b; };\nint use(S*);",
        "int S::get() { return b; }\nint use(S* s) { return s->a; }",
    ),
    "base_class_access_narrowed": _inline(
        "struct B { int k; };\nstruct S : public B { int d; };\nint use(S*);",
        "struct B { int k; };\nstruct S : private B { int d; };\nint use(S*);",
        "int use(S* s) { return s->d; }",
    ),
    "field_became_const": _inline(
        "struct S { int a; int b; };\nint use(S*);",
        "struct S { const int a; int b; };\nint use(S*);",
        "int use(S* s) { return s->a; }",
    ),
    "field_lost_mutable": _inline(
        "struct S { mutable int a; int b; };\nint use(S*);",
        "struct S { int a; int b; };\nint use(S*);",
        "int use(S* s) { return s->a; }",
    ),
    "field_renamed": Probe(case="case35_field_rename"),
    "aggregate_designator_order_changed": _inline(
        "struct A {}; struct B {}; struct S { [[no_unique_address]] A a; [[no_unique_address]] B b; int i; }; int use(S*);",
        "struct A {}; struct B {}; struct S { [[no_unique_address]] B b; [[no_unique_address]] A a; int i; }; int use(S*);",
        "int use(S* s) { return s->i; }",
        header_flags=("--set", "compile.std=c++20"),
    ),
    "method_access_changed": Probe(case="case34_access_level"),
    "type_access_changed": _inline(
        "struct S { struct O {}; int a; };\nint use(S*);",
        "struct S { private: struct O {}; public: int a; };\nint use(S*);",
        "int use(S* s) { return s->a; }",
    ),
    "var_access_changed": _inline(
        "class S { public: static int v; int get(); };\nint use(S*);",
        "class S { public: int get(); private: static int v; };\nint use(S*);",
        "int S::v = 1;\nint S::get() { return v; }\nint use(S* s) { return s->get(); }",
    ),
    "func_constexpr_removed": _inline(
        "constexpr int f(){return 1;}\nint anchor();",
        "inline int f(){return 1;}\nint anchor();",
        "int anchor(){return f();}",
    ),
    "func_became_consteval": _inline(
        "constexpr int f(){return 1;}\nint anchor();",
        "consteval int f(){return 1;}\nint anchor();",
        "int anchor(){return f();}",
        header_flags=("--set", "compile.std=c++20"),
    ),
    "ctor_explicit_added": Probe(case="case106_ctor_became_explicit"),
    "func_became_final": _inline(
        "struct B { virtual ~B(); virtual int f(); };\nint use(B*);",
        "struct B { virtual ~B(); virtual int f() final; };\nint use(B*);",
        "B::~B() {}\nint B::f() { return 1; }\nint use(B* b) { return b->f(); }",
    ),
    "func_return_pointee_qualifier_added": Probe(
        case="case211_return_pointee_gained_const"
    ),
    "func_return_pointee_qualifier_changed": Probe(
        case="case215_return_double_pointer_lost_const"
    ),
    "param_pointee_qualifier_changed": _inline(
        'extern "C" int f(const int* p);',
        'extern "C" int f(volatile int* p);',
        'extern "C" int f(const int* p) { return *p; }',
        'extern "C" int f(volatile int* p) { return *p; }',
    ),
    "field_pointee_qualifier_changed": _inline(
        'struct S { char* model; };\nextern "C" int use(S* s);',
        'struct S { const char* model; };\nextern "C" int use(S* s);',
        'extern "C" int use(S* s) { return s->model != 0; }',
        'extern "C" int use(S* s) { return s->model != 0; }',
    ),
    "hidden_friend_removed": Probe(case="case96_hidden_friend_removed"),
    "removed_const_overload": _inline(
        "struct S { int g(); int g() const; int x; };",
        "struct S { int g(); int x; };",
        "int S::g() { return x; }\nint S::g() const { return x; }",
        "int S::g() { return x; }",
    ),
    "tag_type_renamed": Probe(case="case86_tag_struct_renamed"),
    "type_removed": _inline(
        'struct S { int a; };\nextern "C" int use(S*);',
        'extern "C" int use(void*);',
        "int use(S* s) { return s->a; }",
        "int use(void* s) { return *(int*)s; }",
    ),
    "inline_function_removed": _inline(
        '__attribute__((visibility("hidden"))) inline int helper(int x) { return x * 2; }\nint f(int);',
        "int f(int);",
        "int f(int x) { return helper(x); }",
        "int f(int x) { return x * 2; }",
    ),
    "experimental_removed_without_replacement": Probe(
        case="case100_experimental_removed_without_replacement"
    ),
    "mandatory_template_param_added": _inline(
        "template <class T> struct Box { T v; int get() const; };\n"
        "extern template struct Box<int>;",
        "template <class T, class U> struct Box { T v; U u; int get() const; };\n"
        "extern template struct Box<int, int>;",
        "template <class T> int Box<T>::get() const { return (int)v; }\n"
        "template struct Box<int>;",
        "template <class T, class U> int Box<T, U>::get() const { return (int)v; }\n"
        "template struct Box<int, int>;",
    ),
    # A namespace-scope using-declaration: the headers' re-export table
    # (``extract/headers/std_reexports.py``); DWARF records none.
    "std_reexport_removed": _inline(
        "#include <cstdlib>\nnamespace lib { using std::abs; int use(int); }",
        "#include <cstdlib>\nnamespace lib { int use(int); }",
        "namespace lib { int use(int x) { return x; } }",
    ),
    # -- HEADER_OR_SOURCE_GATED: the NON_BINARY_REASONS rows to probe first --
    "param_default_value_removed": Probe(case="case123_default_argument_removed"),
    "constant_changed": Probe(case="case124_header_constant_value_changed"),
    "constant_removed": _inline(
        "namespace lib { constexpr int kMax = 8;\nint use(int); }",
        "namespace lib { int use(int); }",
        "namespace lib { int use(int n) { return n * 8; } }",
    ),
    "class_template_friend_removed": _inline(
        _FRIEND_GRANT.before + "\nint use(const api::Node<int, false>&);",
        _FRIEND_GRANT.after + "\nint use(const api::Node<int, false>&);",
        "int use(const api::Node<int, false>& node) { return node.stable(); }",
        header_flags=("--set", "compile.frontend=clang", "--set", "compile.std=c++20"),
    ),
    # castxml reads the specification from its clang join (generation 46);
    # DWARF records no exception specification at all.
    "func_virtual_noexcept_added": _inline(
        "struct S { virtual ~S(); virtual int area() const; int w; };",
        "struct S { virtual ~S(); virtual int area() const noexcept; int w; };",
        "S::~S() {}\nint S::area() const { return w; }",
        "S::~S() {}\nint S::area() const noexcept { return w; }",
    ),
    # The declarations stay, so only the list of files shows the loss.
    "public_header_removed": _inline(
        "#pragma once\nint f(int);",
        "#pragma once\nint f(int);\nint g(int);",
        "int f(int x) { return x; }\nint g(int x) { return x; }",
        second_header=("#pragma once\nint g(int);", None),
    ),
    "public_include_removed": _inline(
        '#pragma once\n#include "b.h"\nint f(int);',
        "#pragma once\nint f(int);",
        '#include "b.h"\nint f(int x) { return x; }\nint g(int x) { return x; }',
        second_header=("#pragma once\nint g(int);", "#pragma once\nint g(int);"),
    ),
    "public_macro_removed": _inline(
        "#define LIB_MAX 8\nint f(int);",
        "int f(int);",
        "int f(int x) { return x; }",
    ),
    # -- HEADER_OR_SOURCE_GATED reached only with L3/L4 or a build matrix --
    "concept_removed": _inline(
        "namespace lib { template <class T> concept Addable = requires(T t) { t + t; }; }\n"
        "int f(int);",
        "int f(int);",
        "int f(int x) { return x; }",
        rich="sources",
    ),
    "ctor_explicit_condition_changed": _inline(
        "template <class T> struct Box { explicit(sizeof(T) > 4) Box(T) {} };\n"
        "int anchor();",
        "template <class T> struct Box { explicit(sizeof(T) > 2) Box(T) {} };\n"
        "int anchor();",
        "int anchor() { return 1; }",
        header_flags=("--set", "compile.std=c++20"),
    ),
    "concept_tightened": _inline(
        "template <class T> concept Small = requires(T t) { t + t; };\n"
        "template <Small T> T id(T x) { return x; }\nint f(int);",
        "template <class T> concept Small = requires(T t) { t + t; t - t; };\n"
        "template <Small T> T id(T x) { return x; }\nint f(int);",
        "int f(int x) { return id(x); }",
        rich="sources",
    ),
    "header_only_function_params_changed": _inline(
        "template <class T> T twice(T x) { return x + x; }\nint f(int);",
        "template <class T> T twice(T x, T y) { return x + y; }\nint f(int);",
        "int f(int x) { return x; }",
        rich="sources",
    ),
    "constexpr_value_changed": _inline(
        "namespace lib { constexpr int kMax = 8; int f(int); }",
        "namespace lib { constexpr int kMax = 9; int f(int); }",
        "namespace lib { int f(int x) { return x * kMax; } }",
        rich="sources",
    ),
    "public_typedef_target_changed": _inline(
        "namespace lib { using Handle = int; struct S { Handle h; }; int f(S*); }",
        "namespace lib { using Handle = unsigned; struct S { Handle h; }; int f(S*); }",
        "namespace lib { int f(S* s) { return (int)s->h; } }",
        rich="sources",
    ),
    "public_macro_value_changed": _inline(
        "#define LIB_MAX 8\nint f(int);",
        "#define LIB_MAX 9\nint f(int);",
        "int f(int x) { return x; }",
        rich="sources",
    ),
    "uninstantiated_template_removed": _inline(
        "template <class T> T twice(T x) { return x + x; }\nint f(int);",
        "int f(int);",
        "int f(int x) { return x; }",
        rich="sources",
    ),
    # A public header no translation unit includes: no build context reaches
    # its parse, while the build records an ABI-relevant flag (-fPIC).
    "header_build_context_mismatch": _inline(
        "int f(int);",
        "int f(int);",
        "int f(int x) { return x; }",
        rich="sources",
        include_header=False,
    ),
    # The new a.cpp sees S with a second member, b.cpp without it: one type,
    # two layouts. The header parse is pinned to one of them (-DWIDE).
    "odr_type_variant": _inline(
        "struct S { int a;\n#ifdef WIDE\n  int b;\n#endif\n};\nint f(S*);\nint g(S*);",
        "struct S { int a;\n#ifdef WIDE\n  int b;\n#endif\n};\nint f(S*);\nint g(S*);",
        "int f(S* s) { return s->a; }",
        rich="sources",
        second_src="int g(S* s) { return s->a; }",
        new_defines=("WIDE",),
        parse_defines=("WIDE",),
    ),
    "consumer_probe_rejected": _inline(
        "int f(int value = 0);",
        "int f(int value);",
        "int f(int value) { return value; }",
        rich="matrix",
        client_body="int client() { return f(); }",
    ),
    "cxx_standard_floor_raised": _inline(
        "int f(int);",
        "int f(int);",
        "int f(int x) { return x; }",
        rich="matrix",
        cxx_floor=(17, 20),
    ),
    "public_typedef_removed": _inline(
        "typedef int Handle;\nHandle f(Handle);",
        "int f(int);",
        "int f(int x) { return x; }",
        header_reaches=False,  # producer is L4 source replay
    ),
    "template_parameter_list_changed": _inline(
        "template <class T> struct Box { T value; };\nint f(int);",
        "template <int N> struct Box { int value[N]; };\nint f(int);",
        "int f(int x) { return x; }",
    ),
    "template_param_default_changed": _inline(
        "template <class T, class U = T> struct Box { T t; U u; };\nint use(Box<char, char>*);",
        "template <class T, class U = int> struct Box { T t; U u; };\nint use(Box<char, char>*);",
        "int use(Box<char, char>* b) { return b->t; }",
        header_reaches=False,  # producer is the clang header parse (ADR-085), not castxml
    ),
    "aggregate_initialization_lost": _inline(
        "struct P { int x, y; };\nint use(P*);",
        "struct P { int x, y; P() : x(0), y(0) {} };\nint use(P*);",
        "int use(P* p) { return p->x; }",
    ),
    "using_declaration_removed": _inline(
        "namespace a { struct T { int v; }; }\nnamespace b { using a::T; }\nint use(a::T*);",
        "namespace a { struct T { int v; }; }\nnamespace b {}\nint use(a::T*);",
        "int use(a::T* t) { return t->v; }",
    ),
    "namespace_alias_changed": _inline(
        "namespace a { int f(); }\nnamespace s = a;",
        "namespace a { int f(); }",
        "int a::f() { return 1; }",
    ),
    "base_member_hidden": _inline(
        "struct B { int f(int); };\nstruct S : B { int g(); };",
        "struct B { int f(int); };\nstruct S : B { int g(); int f(const char*); };",
        "int B::f(int x) { return x; }\nint S::g() { return 1; }",
        "int B::f(int x) { return x; }\nint S::g() { return 1; }\n"
        "int S::f(const char*) { return 2; }",
    ),
    "deleted_overload_added": _inline(
        "int f(double);",
        "int f(double);\nint f(int) = delete;",
        "int f(double x) { return x > 0; }",
    ),
    "module_export_removed": _inline(
        "export module m;\nexport struct P { int x; };",
        "export module m;\nstruct P { int x; };",
        "int anchor() { return 1; }",
        include_header=False,
        header_name="a.cppm",
        header_flags=(
            *("--set", "compile.std=c++20"),
            *("--set", "compile.frontend=clang"),
        ),
    ),
}

#: ``API_BREAK`` kinds without a probe, and why. Shrink-only: add a probe to
#: :data:`PROBES` and delete the row here; never add a row for a kind that
#: could be probed with a pair of C/C++ libraries.
UNPROBED: dict[str, str] = {}

#: ``BINARY_GATED`` probes whose binary-only (DWARF, no headers) run produces
#: the kind (probed with gcc at -O0 -g). Since extractor generation 46 a
#: binary-only dump records C++ member and namespace-scope functions from
#: their debug declarations, so a method's access, ``explicit``, const
#: overload and namespace are read from DWARF too, and an enum's scope and sign
#: from ``DW_AT_enum_class`` and ``DW_AT_type``. The other ``BINARY_GATED``
#: probes reach their kind only with headers: DWARF does not carry ``final``,
#: ``mutable``, a GCC ``= 0``, access of a static member, or whether a template
#: parameter has a default. Their ``BINARY_GATED`` placement is therefore conservative (a binary-only run
#: never produces them, so the gate never acts) and is kept: moving a kind out
#: needs proof that *no* binary-only input produces it, which one fixture
#: cannot give, while leaving it costs nothing (ADR-084 "Consequences").
REACHED_BINARY_ONLY: frozenset[str] = frozenset(
    {
        "base_class_access_narrowed",
        "ctor_explicit_added",
        "enum_became_scoped",
        "enum_member_renamed",
        "enum_underlying_signedness_changed",
        "experimental_removed_without_replacement",
        "field_access_changed",
        "field_became_const",
        "field_pointee_qualifier_changed",
        "field_renamed",
        "func_return_pointee_qualifier_added",
        "func_return_pointee_qualifier_changed",
        "method_access_changed",
        "param_pointee_qualifier_changed",
        "removed_const_overload",
        "tag_type_renamed",
        "type_became_abstract",
        "type_removed",
        "typedef_removed",
    }
)


def _compile(
    units: list[tuple[Path, tuple[str, ...]]], include: Path, out: Path
) -> list[dict[str, Any]]:
    """Build *units* (source, extra flags) into *out*, one object per unit;
    return their ``compile_commands.json`` entries."""
    entries: list[dict[str, Any]] = []
    objects: list[str] = []
    for src, extra in units:
        compiler = "gcc" if src.suffix == ".c" else "g++"
        args = [compiler, "-g", "-O0", "-fPIC", "-fvisibility=default"]
        if compiler == "g++":
            args.append("-std=c++20")
        obj = out.with_name(f"{src.stem}.o")
        args += [*extra, "-I", str(include), "-c", str(src), "-o", str(obj)]
        _run_compiler(args, src)
        entries.append(
            {"directory": str(src.parent), "arguments": args, "file": str(src)}
        )
        objects.append(str(obj))
    _run_compiler(["g++", "-shared", "-o", str(out), *objects], units[0][0])
    return entries


def _run_compiler(cmd: list[str], src: Path) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    # A configured compiler that ran and failed is a fixture bug, not a skip.
    assert r.returncode == 0, f"{' '.join(cmd)}\n{src.read_text()}\n{r.stderr}"


def _materialize(kind: str, probe: Probe, root: Path) -> tuple[Path, Path, Path, Path]:
    """Build the pair; return (old_lib, new_lib, old_header, new_header)."""
    out: list[Path] = []
    headers: list[Path] = []
    for tag in ("v1", "v2"):
        d = root / kind / tag
        d.mkdir(parents=True)
        if probe.case is not None:
            case = _CASES / probe.case
            src = next(
                p for p in (case / f"{tag}.cpp", case / f"{tag}.c") if p.exists()
            )
            header = next(
                p for p in (case / f"{tag}.h", case / f"{tag}.hpp") if p.exists()
            )
            include = case
        else:
            header = d / probe.header_name
            header.write_text((probe.old_h if tag == "v1" else probe.new_h) + "\n")
            body = (
                probe.old_src if tag == "v1" or probe.new_src is None else probe.new_src
            )
            src = d / "a.cpp"
            include_line = '#include "a.h"\n' if probe.include_header else ""
            src.write_text(include_line + body + "\n")
            include = d
            second_header = probe.second_header[tag == "v2"]
            if second_header is not None:
                (d / "b.h").write_text(second_header + "\n")
        units = [(src, _defines(probe.new_defines) if tag == "v2" else ())]
        if probe.second_src is not None:
            second = d / "b.cpp"
            second.write_text('#include "a.h"\n' + probe.second_src + "\n")
            units.append((second, ()))
        lib = d / "liba.so"
        entries = _compile(units, include, lib)
        if probe.rich == "sources":
            (d / "compile_commands.json").write_text(json.dumps(entries))
        if probe.rich == "matrix":
            _write_matrix(
                d / "matrix.json", tag, probe.cxx_floor[tag == "v2"], probe.client_body
            )
        out.append(lib)
        headers.append(header)
    return out[0], out[1], headers[0], headers[1]


def _defines(macros: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(f"-D{m}" for m in macros)


def _write_matrix(
    path: Path, version: str, cxx_floor: int, client_body: str | None
) -> None:
    """A build-configuration matrix snapshot, as ``abicheck probe`` writes it
    (``workflows/findings.matrix_snapshot_to_json``): one configuration, built
    at *cxx_floor*."""
    from abicheck.model.probe_matrix import MatrixSnapshot
    from abicheck.workflows.findings import matrix_snapshot_to_json

    if client_body is None:
        matrix = MatrixSnapshot(
            library="liba",
            version=version,
            spec_name="liba",
            cxx_stds={"default": cxx_floor},
        )
    else:
        from abicheck.probe_harness import parse_probe_spec, run_probe_matrix

        root = path.parent
        spec = parse_probe_spec(
            {
                "name": "liba",
                "release_root": str(root),
                "configurations": [
                    {
                        "id": "default",
                        "compiler": "g++",
                        "flags": [f"-std=c++{cxx_floor}"],
                        "include_dirs": [str(root)],
                    }
                ],
                "probes": [{"name": "client", "headers": ["a.h"], "body": client_body}],
            }
        )
        matrix = run_probe_matrix(
            spec,
            library_name="liba",
            version=version,
            work_dir=root / "objects",
            snapshot=False,
        )
    path.write_text(matrix_snapshot_to_json(matrix))


def _rich_args(probe: Probe, old: Path, new: Path) -> list[str]:
    """The richer run's evidence beyond the headers (see ``Probe.rich``)."""
    args = [*probe.header_flags, *(f"-D{m}" for m in probe.parse_defines)]
    for side, library in (("old", old), ("new", new)):
        if (second := library.parent / "b.h").is_file():
            args += ["--header", f"{side}={second}"]
    if probe.rich == "sources":
        args += ["--sources", f"old={old.parent}", "--sources", f"new={new.parent}"]
        args += ["--depth", "source"]
    elif probe.rich == "matrix":
        args += ["--build-info", f"old={old.parent / 'matrix.json'}"]
        args += ["--build-info", f"new={new.parent / 'matrix.json'}"]
    return args


def _compare(
    old: Path,
    new: Path,
    report: Path,
    headers: tuple[Path, Path] | None,
    extra: list[str] | None = None,
) -> list[dict]:
    cmd = abicheck_command(
        "compare",
        str(old),
        str(new),
        "-o",
        f"json={report}",
    )
    if headers is not None:
        cmd += ["--header", f"old={headers[0]}", "--header", f"new={headers[1]}"]
    cmd += extra or []
    r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=600)
    assert r.returncode in (0, 2, 4), f"{cmd}\n{r.stderr[-2000:]}"
    return json.loads(report.read_text())["changes"]


@dataclass(frozen=True)
class Outcome:
    binary_only: list[dict]
    with_headers: list[dict]


def _probe_outcome(kind: str, root: Path) -> Outcome:
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("g++ and castxml are required")
    probe = PROBES[kind]
    if "compile.frontend=clang" in probe.header_flags and not shutil.which("clang++"):
        pytest.skip("the selected header backend requires clang++")
    old, new, old_h, new_h = _materialize(kind, probe, root)
    return Outcome(
        binary_only=_compare(old, new, root / kind / "b.json", None),
        with_headers=_compare(
            old,
            new,
            root / kind / "h.json",
            (old_h, new_h),
            _rich_args(probe, old, new),
        ),
    )


def _of_kind(changes: list[dict], kind: str) -> list[dict]:
    return [c for c in changes if c["kind"] == kind]


#: A probed kind whose with-headers observation survives under the header
#: tier's kind. The L4 replay copy is dropped as ``deduplicated`` when the
#: header tier reports the same constant (``compare.finding_dedup``), so the
#: fixture's API_BREAK is carried by ``constant_changed``.
_SURVIVING_KIND: dict[str, tuple[str, str]] = {
    "constexpr_value_changed": ("constant_changed", "API_BREAK"),
    # The header tier owns this typedef change and classifies it BREAKING (its
    # default verdict); the replay copy's API_BREAK is dropped as a duplicate.
    "public_typedef_target_changed": ("typedef_base_changed", "BREAKING"),
}


def test_tables_partition_api_break_kinds() -> None:
    """Every API_BREAK kind outside OUT_OF_AXIS is probed or justified, never both."""
    in_scope = _API_BREAK_VALUES - {k.value for k in OUT_OF_AXIS}
    assert set(PROBES) <= in_scope
    assert not set(PROBES) & set(UNPROBED)
    assert set(PROBES) | set(UNPROBED) == in_scope, sorted(
        in_scope - set(PROBES) - set(UNPROBED)
    )
    assert all(UNPROBED.values()), "every unprobed kind needs a justification"


def test_unprobed_ratchet_is_shrink_only() -> None:
    """The unprobed list may only shrink (raise the probe count instead)."""
    assert len(UNPROBED) <= 1, sorted(UNPROBED)


@pytest.mark.parametrize("kind", sorted(PROBES))
def test_binary_only_api_breaks_are_binary_gated(kind: str, tmp_path: Path) -> None:
    """Each probe owns its two compares, shared by all gate assertions."""
    outcome = _probe_outcome(kind, tmp_path)
    leaked = sorted(
        {c["kind"] for c in outcome.binary_only if c["kind"] in _API_BREAK_VALUES}
        - _BINARY_GATED_VALUES
        - {k.value for k in OUT_OF_AXIS}
    )
    assert leaked == [], (
        f"{kind}: header/source-gated kinds produced binary-only: {leaked}"
    )
    kept = [
        c["kind"]
        for c in outcome.binary_only
        if c.get("compatibility_decision") == "API_BREAK"
    ]
    assert kept == [], f"{kind}: binary-only run kept API_BREAK for {kept}"
    if kind in _BINARY_GATED_VALUES:
        _assert_binary_gated(kind, outcome)
    if kind in _HEADER_GATED_VALUES:
        _assert_header_gated(kind, outcome)


def _assert_binary_gated(kind: str, outcome: Outcome) -> None:
    """(b) produced binary-only -> COMPATIBLE_WITH_RISK; with headers -> API_BREAK.

    Whether the fixture reaches the kind binary-only is pinned by
    :data:`REACHED_BINARY_ONLY`, so a detector that gains or loses binary
    reach shows up here instead of passing silently.
    """
    produced = _of_kind(outcome.binary_only, kind)
    assert bool(produced) == (kind in REACHED_BINARY_ONLY), (
        f"{kind}: binary-only reach changed; update REACHED_BINARY_ONLY "
        f"(and the known-gaps record) after checking the gate still holds"
    )
    if produced:
        assert {c["compatibility_decision"] for c in produced} == {
            "COMPATIBLE_WITH_RISK"
        }
        assert {c["modulation_rule"] for c in produced} == {"binary_gated_api_break"}
    with_headers = _of_kind(outcome.with_headers, kind)
    assert with_headers, f"{kind}: fixture is not a trigger even with headers"
    assert {c["compatibility_decision"] for c in with_headers} == {"API_BREAK"}


def _assert_header_gated(kind: str, outcome: Outcome) -> None:
    """A HEADER_OR_SOURCE_GATED kind is not produced binary-only; the fixture is a real trigger."""
    assert _of_kind(outcome.binary_only, kind) == []
    if PROBES[kind].header_reaches:
        surviving, decision = _SURVIVING_KIND.get(kind, (kind, "API_BREAK"))
        if surviving != kind:
            assert _of_kind(outcome.with_headers, kind) == []
        assert {
            c["compatibility_decision"]
            for c in _of_kind(outcome.with_headers, surviving)
        } == {decision}
