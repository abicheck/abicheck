"""A first constructor ends aggregate initialization, and only that is reported.

Oracle: the compiler. For each set of members added to a class without
constructors, g++ says which brace initializers of the old class still
compile. The finding is expected exactly when the class can still be made with
no arguments (else its lost default constructor is the finding) and one of
those initializers is rejected.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_types import Verdict
from abicheck.compare.aggregate_initialization import lost_aggregate_initialization
from abicheck.model import AbiSnapshot, Function, RecordType, TypeField
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from abicheck.model.vocabulary import ScopeOrigin

#: case -> members added to ``struct S { int a; int b; }``
_ADDED = {
    "Default": "{0}();",
    "DefaultAndFull": "{0}(); {0}(int, int);",
    "AllDefaulted": "{0}(int = 0, int = 0);",
    "OneDefaulted": "{0}(int = 0);",
    "EveryCount": "{0}(); {0}(int); {0}(int, int);",
    "ExplicitFull": "{0}(); explicit {0}(int, int = 0);",
    "ExplicitDefaulted": "explicit {0}(int = 0, int = 0);",
    "List": "{0}(); {0}(std::initializer_list<int>);",
    "Template": "{0}(); template <class... A> {0}(A...);",
    "Private": "{0}(); private: {0}(int, int); public:",
    "Defaulted": "{0}() = default;",
    "Destructor": "~{0}();",
    "Method": "int sum() const;",
    "Assignment": "{0} &operator=(const {0} &);",
}
_OLD = "struct {0} {{ int a; int b; }};"
_HEADER = "#pragma once\n#include <initializer_list>\nnamespace n {{\n{0}\n}}\n"


def _write(root: Path, classes: list[str], source: str = "") -> tuple[Path, Path]:
    root.mkdir()
    uses = [f"int use_{name}(const {name} &s);" for name in _ADDED]
    (root / "api.h").write_text(_HEADER.format("\n".join(classes + uses)))
    bodies = [f"int use_{name}(const {name} &s) {{ return s.a; }}" for name in _ADDED]
    (root / "api.cpp").write_text(
        '#include "api.h"\nnamespace n {\n' + "\n".join(bodies) + source + "\n}\n"
    )
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-w", "-o", "liba.so", "api.cpp"],
        cwd=root,
        check=True,
    )
    return root / "liba.so", root / "api.h"


def _compiles(root: Path, name: str, initializer: str) -> bool:
    code = f'#include "api.h"\nvoid f() {{ n::{name} s{initializer}; (void)s; }}\n'
    done = subprocess.run(
        ["g++", "-std=c++17", "-w", "-fsyntax-only", "-I", str(root), "-xc++", "-"],
        input=code.encode(),
        capture_output=True,
    )
    return done.returncode == 0


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_the_finding_follows_the_compiler(tmp_path: Path, backend: str) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    old = _write(tmp_path / "old", [_OLD.format(name) for name in _ADDED])
    new = _write(
        tmp_path / "new",
        [
            f"struct {name} {{ {members.format(name)} int a; int b; }};"
            for name, members in _ADDED.items()
        ],
    )
    result = compare(
        *(
            dump(
                so, headers=[h], public_headers=[h], version="1", header_backend=backend
            )
            for so, h in (old, new)
        )
    )
    assert result.verdict is not Verdict.NO_CHANGE
    reported = {
        name
        for name in _ADDED
        for change in result.changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol.startswith(f"n::{name}::{{")
    }
    forms = (" = {1}", " = {1, 2}")
    for name in _ADDED:
        assert all(_compiles(tmp_path / "old", name, form) for form in forms)
    root = tmp_path / "new"
    rejected = {
        name
        for name in _ADDED
        if _compiles(root, name, "")
        and not all(_compiles(root, name, form) for form in forms)
    }
    assert {"Default", "OneDefaulted", "Private"} <= rejected
    assert reported == rejected


#: case -> (class before, class after). ``{0}`` is the class's name.
_INLINE = {
    "Body": ("struct {0} {{ int a; int b; }};", "{0}() {{}}"),
    "BodyValues": ("struct {0} {{ int a; int b; }};", "{0}() : a(1), b(2) {{}}"),
    "Constexpr": (
        "struct {0} {{ int a; int b; }};",
        "constexpr {0}() : a(0), b(0) {{}}",
    ),
    "Defaulted": ("struct {0} {{ int a; int b; }};", "{0}() = default;"),
    "ConstexprDefaulted": (
        "struct {0} {{ int a = 0; int b = 0; }};",
        "constexpr {0}() noexcept = default;",
    ),
    "ExplicitDefaulted": (
        "struct {0} {{ int a; int b; }};",
        "explicit {0}() = default;",
    ),
    "DefaultedToBody": (
        "struct {0} {{ {0}() = default; int a; int b; }};",
        "{0}() {{}}",
    ),
    "BodyToDefaulted": (
        "struct {0} {{ {0}() {{}} int a; int b; }};",
        "{0}() = default;",
    ),
    "CopyDefaulted": (
        "struct {0} {{ int a; int b; }};",
        "{0}() = default; {0}(const {0} &) = default;",
    ),
    "CopyBody": (
        "struct {0} {{ int a; int b; }};",
        "{0}() = default; {0}(const {0} &o) : a(o.a), b(o.b) {{}}",
    ),
    "Inherited": ("struct {0} : Base {{ int a; int b; }};", "using Base::Base;"),
    "Union": ("union {0} {{ int a; int b; }};", "{0}() {{}}"),
    "Class": ("class {0} {{ public: int a; int b; }};", "{0}() {{}}"),
}


def _inline_header(side: int) -> str:
    out = ["#pragma once", "namespace n {", "struct Base { int x; };"]
    for name, (before, added) in _INLINE.items():
        text = before.format(name)
        if side:
            text = text.replace(f"{name}() = default;", "").replace(
                f"{name}() {{}}", ""
            )
            brace = (
                text.index("public:") + 7 if "public:" in text else text.index("{") + 1
            )
            text = f"{text[:brace]} {added.format(name)}{text[brace:]}"
        out += [text, f"int use_{name}(const {name} &s);"]
    return "\n".join([*out, "}", ""])


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("standard", ["c++14", "c++17", "c++20"])
def test_an_inline_constructor_is_judged_by_who_writes_it(
    tmp_path: Path, backend: str, standard: str
) -> None:
    """``S() {}`` ends the aggregate and ``S() = default`` does not.

    Oracle: g++ in the standard the headers are read as."""
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    flags = ["g++", f"-std={standard}", "-w"]
    sides, accepted = [], []
    for side in (0, 1):
        root = tmp_path / str(side)
        root.mkdir()
        header = root / "api.h"
        header.write_text(_inline_header(side))
        bodies = [f"int n::use_{c}(const {c} &s) {{ return s.a; }}" for c in _INLINE]
        (root / "api.cpp").write_text('#include "api.h"\n' + "\n".join(bodies))
        library = [*flags, "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        ok = set()
        for name in _INLINE:
            values = {"Inherited": "{1}, 2, 3", "Union": "1"}.get(name, "1, 2")
            code = f'#include "api.h"\nn::{name} s = {{{values}}};\n'
            command = [*flags, "-fsyntax-only", "-I", str(root), "-xc++", "-"]
            done = subprocess.run(command, input=code.encode(), capture_output=True)
            if done.returncode == 0:
                ok.add(name)
        accepted.append(ok)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=str(side),
                header_backend=backend,
                gcc_options=f"-std={standard}",
            )
        )
    lost = accepted[0] - accepted[1]
    assert {"Body", "Constexpr", "Union", "Class"} <= lost
    assert ("Inherited" in lost) is (standard != "c++14")
    assert ("Defaulted" in lost) is (standard == "c++20")
    reported = {
        name
        for name in _INLINE
        for change in compare(*sides).changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol.startswith(f"n::{name}::{{")
    }
    assert reported == lost


#: case -> (class template before, after). ``{0}`` is its name.
_TEMPLATES = {
    "Body": ("T a; T b;", "{0}() {{}} T a; T b;"),
    "Full": ("T a; T b;", "{0}(T a = T(), T b = T()) : a(a), b(b) {{}} T a; T b;"),
    "Overloads": (
        "T a; int b;",
        "{0}() {{}} {0}(const T &a) : a(a) {{}}"
        " {0}(const T &a, int b) : a(a), b(b) {{}} T a; int b;",
    ),
    "PackBesidePrivate": (
        "private: T a; T b;",
        "template <class... A> {0}(A...) {{}} private: T a; T b;",
    ),
    "ValuesOnly": ("T a; T b;", "{0}(T a, T b) : a(a), b(b) {{}} T a; T b;"),
    "Defaulted": ("T a; T b;", "{0}() = default; T a; T b;"),
    "Method": ("T a; T b;", "T sum() const {{ return a + b; }} T a; T b;"),
    "Unrelated": ("private: T a; T b;", "{0}(int) {{}} private: T a; T b;"),
    "Virtual": (
        "virtual ~{0}() {{}} T a; T b;",
        "{0}(T) {{}} virtual ~{0}() {{}} T a; T b;",
    ),
}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("standard", ["c++17", "c++20"])
@pytest.mark.parametrize("instance", ["", "extern template struct {0}<int>;"])
def test_a_class_template_stops_being_an_aggregate(
    tmp_path: Path, backend: str, standard: str, instance: str
) -> None:
    """Oracle: g++ on each way a client initializes an instance."""
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    flags = ["g++", f"-std={standard}", "-w"]
    sides, accepted = [], []
    for side in (0, 1):
        root = tmp_path / str(side)
        root.mkdir()
        header = root / "api.h"
        text = [
            f"template <class T> struct {c} {{ {states[side].format(c)} }};"
            f" {instance.format(c)}"
            for c, states in _TEMPLATES.items()
        ]
        header.write_text("\n".join(["#pragma once", *text, "int f();"]))
        bodies = [i.format(c)[7:] for c in _TEMPLATES if (i := instance)]
        source = '#include "api.h"\nint f() { return 0; }\n' + "\n".join(bodies)
        (root / "api.cpp").write_text(source)
        library = [*flags, "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        ok = set()
        for name in _TEMPLATES:
            for values in ("", "1", "1, 2"):
                code = f'#include "api.h"\n{name}<int> s = {{{values}}};\n'
                command = [*flags, "-fsyntax-only", "-I", str(root), "-xc++", "-"]
                done = subprocess.run(command, input=code.encode(), capture_output=True)
                if done.returncode == 0:
                    ok.add((name, values))
        accepted.append(ok)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=str(side),
                header_backend=backend,
                gcc_options=f"-std={standard}",
            )
        )
    lost = {name for name, values in accepted[0] - accepted[1]}
    assert {"Body", "ValuesOnly", "Unrelated", "Virtual"} <= lost
    assert not {"Full", "Overloads", "Method"} & lost
    changes = compare(*sides).changes
    reported = {
        name
        for name in _TEMPLATES
        for change in changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol.split("::")[0].partition("<")[0] == name
    }
    assert reported == lost


#: case -> (other declarations, the class without its constructor, the added
#: constructors, their definitions, the values a client gives, the result read
#: back). ``{0}`` is where the constructors go.
_VALUES = {
    "in_order": (
        "struct S {{ {0} int a; int b; }};",
        "S(int a = 0, int b = 0);",
        "S::S(int a, int b) : a(a), b(b) {}",
        "2, 7",
        "s.a * 10 + s.b",
    ),
    "zero_defaults": (
        "struct S {{ {0} int a; double b; bool c; }};",
        "S(int a = 0, double b = 0.0, bool c = false);",
        "S::S(int a, double b, bool c) : a(a), b(b), c(c) {}",
        "2",
        "s.a * 10 + (int)s.b + s.c",
    ),
    "swapped_names": (
        "struct S {{ {0} int a; int b; }};",
        "S(int b = 0, int a = 0);",
        "S::S(int b, int a) : a(a), b(b) {}",
        "2, 7",
        "s.a * 10 + s.b",
    ),
    "swapped_types": (
        "struct S {{ {0} const char *a; int b; }};",
        "S(int b = 0, const char *a = 0);",
        "S::S(int b, const char *a) : a(a), b(b) {}",
        '"q", 7',
        "s.a[0] + s.b",
    ),
    "wider": (
        "struct S {{ {0} int a; char b; }};",
        "S(long long a = 0, int b = 0);",
        "S::S(long long a, int b) : a((int)a), b((char)b) {}",
        "n, c",
        "s.a * 10 + s.b",
    ),
    "narrower": (
        "struct S {{ {0} long long a; int b; }};",
        "S(int a = 0, int b = 0);",
        "S::S(int a, int b) : a(a), b(b) {}",
        "w, 7",
        "s.a * 10 + s.b",
    ),
    "other_default": (
        "struct S {{ {0} int a; int b; }};",
        "S(int a = 0, int b = 9);",
        "S::S(int a, int b) : a(a), b(b) {}",
        "2",
        "s.a * 10 + s.b",
    ),
    "other_value_for_none": (
        "struct S {{ {0} const char *a; int b; }};",
        'S(const char *a = "", int b = 0);',
        "S::S(const char *a, int b) : a(a), b(b) {}",
        "",
        "s.a == 0",
    ),
    "list_of_another_type": (
        "struct S {{ {0} const char *a; const char *b; }};",
        "S(); S(std::initializer_list<int>);",
        "S::S() : a(0), b(0) {} S::S(std::initializer_list<int>) : a(0), b(0) {}",
        '"q", "r"',
        "s.a[0]",
    ),
    "reference": (
        "struct S {{ {0} int a; int b; }};",
        "S(); S(int &a); S(int &a, int &b);",
        "S::S() : a(0), b(0) {} S::S(int &a) : a(a), b(0) {}"
        " S::S(int &a, int &b) : a(a), b(b) {}",
        "2, 7",
        "s.a * 10 + s.b",
    ),
    "const_reference": (
        "struct S {{ {0} int a; const char *b; }};",
        "S(const int &a = 0, const char *const &b = 0);",
        "S::S(const int &a, const char *const &b) : a(a), b(b) {}",
        '2, "q"',
        "s.a * 10 + s.b[0]",
    ),
    "const_moved_to_the_pointer": (
        "struct S {{ {0} const char *a; int b; }};",
        "S(char *const a = nullptr, int b = 0);",
        "S::S(char *const a, int b) : a(a), b(b) {}",
        "(const char *)&c, 7",
        "s.a[0] + s.b",
    ),
    "list_and_a_required_argument": (
        "struct S {{ {0} int a; int b; }};",
        "S(); S(std::initializer_list<int>, int n);",
        "S::S() : a(0), b(0) {} S::S(std::initializer_list<int>, int n)"
        " : a(n), b(n) {}",
        "2, 7",
        "s.a * 10 + s.b",
    ),
    "union": (
        "union S {{ {0} int a; float b; }};",
        "S();",
        "S::S() : a(0) {}",
        "2",
        "s.a",
    ),
    "union_value": (
        "union S {{ {0} int a; float b; }};",
        "S(int a = 0);",
        "S::S(int a) : a(a) {}",
        "2",
        "s.a",
    ),
    "union_other_member": (
        "union S {{ {0} int a; float b; }};",
        "S(float b = 0);",
        "S::S(float b) : b(b) {}",
        "2",
        "s.a",
    ),
    "base": (
        "struct B {{ int x; }}; struct S : B {{ {0} int b; }};",
        "S();",
        "S::S() : B{0}, b(0) {}",
        "{2}, 7",
        "s.x * 10 + s.b",
    ),
    "base_value": (
        "struct B {{ int x; B(int x = 0) : x(x) {{}} }}; struct S : B {{ {0} int b; }};",
        "S(const B &base = B(), int b = 0);",
        "S::S(const B &base, int b) : B(base), b(b) {}",
        "B(2), 7",
        "s.x * 10 + s.b",
    ),
    # The braces of an inner aggregate may be left out, but not of an argument.
    "elided_base": (
        "struct B {{ int x; }}; struct S : B {{ {0} int b; }};",
        "S(const B &base = B(), int b = 0);",
        "S::S(const B &base, int b) : B(base), b(b) {}",
        "2, 7",
        "s.x * 10 + s.b",
    ),
    "elided_member": (
        "struct P {{ int x; int y; }}; struct S {{ {0} P p; int b; }};",
        "S(P p = P(), int b = 0);",
        "S::S(P p, int b) : p(p), b(b) {}",
        "1, 2, 7",
        "s.p.x * 10 + s.p.y + s.b",
    ),
    "class_member": (
        "struct P {{ int x; P(int x = 0) : x(x) {{}} }}; struct S {{ {0} P p; P q; }};",
        "S(P p = P(), P q = {});",
        "S::S(P p, P q) : p(p), q(q) {}",
        "P(2)",
        "s.p.x * 10 + s.q.x",
    ),
    "default_from_a_call": (
        "inline int next() {{ return 9; }} struct S {{ {0} int a; int b; }};",
        "S(int a = 0, int b = next());",
        "S::S(int a, int b) : a(a), b(b) {}",
        "2",
        "s.a * 10 + s.b",
    ),
    "swapped_behind_a_prefix": (
        "struct S {{ {0} int m_a; int m_b; }};",
        "S(int b = 0, int a = 0);",
        "S::S(int b, int a) : m_a(a), m_b(b) {}",
        "2, 7",
        "s.m_a * 10 + s.m_b",
    ),
    "swapped_in_another_case": (
        "struct S {{ {0} int width; int height; }};",
        "S(int Height = 0, int Width = 0);",
        "S::S(int Height, int Width) : width(Width), height(Height) {}",
        "2, 7",
        "s.width * 10 + s.height",
    ),
    "names_behind_a_prefix": (
        "struct S {{ {0} int pos_x; int pos_y; }};",
        "S(int x = 0, int y_ = 0);",
        "S::S(int x, int y_) : pos_x(x), pos_y(y_) {}",
        "2, 7",
        "s.pos_x * 10 + s.pos_y",
    ),
}
_SAFE = {
    "zero_defaults",
    "const_reference",
    "in_order",
    "wider",
    "union_value",
    "base_value",
    "class_member",
    "names_behind_a_prefix",
}
#: Clang records no value for a default argument ``B()``: the loss is reported.
_UNPROVEN = {("base_value", "clang"), ("class_member", "clang")}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", sorted(_VALUES))
def test_the_values_keep_their_places(tmp_path: Path, case: str, backend: str) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    record, added, defined, values, read = _VALUES[case]
    client = (
        '#include "api.h"\nint main() { int n = 2; char c = 7; long long w = 2;'
        f" (void)n; (void)c; (void)w; S s = {{{values}}}; return ({read}) & 127; }}\n"
    )
    sides, results = [], []
    for side, members, body in (("old", "", ""), ("new", added, defined)):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(
            f"#pragma once\n#include <initializer_list>\n{record.format(members)}\n"
            "int use(const S &s);\n"
        )
        (root / "api.cpp").write_text(
            f'#include "api.h"\n{body}\nint use(const S &) {{ return 0; }}\n'
        )
        (root / "app.cpp").write_text(client)
        flags = ["g++", "-std=c++17", "-Werror=narrowing"]
        library = [*flags, "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        program = [*flags, "-o", "app", "app.cpp", "./liba.so"]
        built = subprocess.run(program, cwd=root, capture_output=True)
        results.append(
            None
            if built.returncode
            else subprocess.run([str(root / "app")], cwd=root).returncode
        )
        header = root / "api.h"
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=side,
                header_backend=backend,
            )
        )
    assert results[0] is not None
    same = results[0] == results[1]
    assert same is (case in _SAFE)
    reported = {
        change.symbol
        for change in compare(*sides).changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol.startswith("S::{")
    }
    assert bool(reported) is (not same or (case, backend) in _UNPROVEN)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("standard", ["c++17", "c++20"])
@pytest.mark.parametrize(
    ("constructor", "client"),
    [
        ("S(int a = 0, int b = 0);", "S s = {.a = 2, .b = 7};"),
        ("S() = default;", "S s = {2, 7};"),
        ("template <class... A> S(A...);", "S s = {.a = 2};"),
        ("int sum() const;", "S s = {.a = 2, .b = 7};"),
    ],
)
def test_every_declared_constructor_ends_a_cxx20_aggregate(
    tmp_path: Path, constructor: str, client: str, standard: str, backend: str
) -> None:
    """Oracle: g++ in the standard the headers are read as."""
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    flag = f"-std={standard}"
    sides, accepted = [], []
    for side, members in (("old", ""), ("new", constructor)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f"struct S {{ {members} int a; int b; }};\nint f(S *s);\n")
        (root / "api.cpp").write_text('#include "api.h"\nint f(S *) { return 0; }\n')
        library = ["g++", flag, "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        (root / "app.cpp").write_text(f'#include "api.h"\nvoid g() {{ {client} }}\n')
        checked = ["g++", flag, "-pedantic-errors", "-fsyntax-only", "app.cpp"]
        built = subprocess.run(checked, cwd=root, capture_output=True)
        accepted.append(built.returncode == 0)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=side,
                header_backend=backend,
                gcc_options=flag,
            )
        )
    changes = compare(*sides).changes
    assert any(c.symbol.startswith("S::{") for c in changes) is (
        accepted == [True, False]
    )


@pytest.mark.parametrize(
    ("bases", "access", "standard", "reported"),
    [
        (["B"], "public", None, True),
        (["B"], "public", "c++17", True),
        (["B"], "public", "gnu++14", False),
        (["B"], "protected", None, False),
        (["Unseen"], "public", None, False),
        (["Dynamic"], "public", None, False),
        (["OnDynamic"], "public", None, False),
    ],
)
def test_only_a_class_that_was_an_aggregate_lost_it(
    bases: list[str], access: str, standard: str | None, reported: bool
) -> None:
    def record(name: str, bases: list[str], vtable: list[str]) -> RecordType:
        return RecordType(
            name=name,
            kind="struct",
            bases=bases,
            virtual_bases=[],
            vtable=vtable,
            base_access_fact=Fact.present({base: access for base in bases}),
            fields=[TypeField("n", "int")],
            origin=ScopeOrigin.PUBLIC_HEADER,
        )

    def side(*functions: Function) -> AbiSnapshot:
        return AbiSnapshot(
            library="l",
            version="1",
            from_headers=True,
            functions=list(functions),
            types=[
                record("B", [], []),
                record("Dynamic", [], ["f"]),
                record("OnDynamic", ["Dynamic"], []),
                record("S", bases, []),
            ],
            ast_resolved_standard=standard,
        )

    added = Function(name="S", mangled="_ZN1SC1Ev", return_type="void")
    found = [c.symbol for c in lost_aggregate_initialization(side(), side(added))]
    assert bool(found) is reported


#: What a private member keeps the class from being: only ``C x;`` is at stake.
_CONSTRUCTOR_TEMPLATES = (
    "template <class... A> {0}(A...) {{}}",
    "template <class U, class... A> {0}(U, A...) {{}}",
    "template <class U = int> {0}(U = U()) {{}}",
    "template <class U> {0}(U) {{}}",
)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_constructor_template_can_serve_a_caller_without_values(
    tmp_path: Path, backend: str
) -> None:
    """Oracle: g++ on ``C x;`` for a class, a class template and an instance."""
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    shapes = (
        "struct {0} {{ {1} private: int a; }};",
        "template <class T> struct {0} {{ {1} private: T a; }};",
        "template <class T> struct {0} {{ {1} private: T a; }};"
        " extern template struct {0}<int>;",
    )
    cases = [
        (f"C{i}{j}", shape, constructor, "<int>" if i else "")
        for i, shape in enumerate(shapes)
        for j, constructor in enumerate(_CONSTRUCTOR_TEMPLATES)
    ]
    sides, accepted = [], []
    for side in (0, 1):
        root = tmp_path / str(side)
        root.mkdir()
        header = root / "api.h"
        text = [
            shape.format(name, constructor.format(name) if side else "")
            for name, shape, constructor, _ in cases
        ]
        header.write_text("\n".join(["#pragma once", *text, "int f();"]))
        (root / "api.cpp").write_text('#include "api.h"\nint f() { return 0; }\n')
        library = ["g++", "-std=c++17", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
        subprocess.run(library, cwd=root, check=True)
        ok = set()
        for name, _, _, arguments in cases:
            code = f'#include "api.h"\n{name}{arguments} x;\n'
            command = ["g++", "-std=c++17", "-fsyntax-only", "-I", str(root)]
            done = subprocess.run(
                [*command, "-xc++", "-"], input=code.encode(), capture_output=True
            )
            if done.returncode == 0:
                ok.add(name)
        accepted.append(ok)
        sides.append(
            dump(
                root / "liba.so",
                headers=[header],
                public_headers=[header],
                version=str(side),
                header_backend=backend,
                gcc_options="-std=c++17",
            )
        )
    lost = accepted[0] - accepted[1]
    assert lost == {f"C{i}{j}" for i in range(3) for j in (1, 3)}
    changes = compare(*sides).changes
    reported = {
        name
        for name, *_ in cases
        for change in changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED and name in change.symbol
    }
    assert reported == lost
