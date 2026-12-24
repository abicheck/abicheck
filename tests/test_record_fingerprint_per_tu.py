"""One class definition hashes alike in every translation unit that includes it.

clang completes a class lazily: a unit that constructs, copies or defines a
class carries implicit members, synthesized bodies, computed exception
specifications and nested instantiations that a unit only including the header
does not. Those made ``type_hash`` differ for identical definitions, and
``odr_type_variant`` (API_BREAK) followed.

The oracle is the header text, not the hash code: one text compiled into two
units is one definition; a macro that changes the text of one record in one
unit is an ODR conflict for exactly that record.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck._compiler_options import SOURCE_AST_PARSE_FLAGS
from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.source_extractors.clang import source_abi_from_clang_ast
from abicheck.buildsource.source_extractors.clang_fingerprint_norm import (
    authored_record,
)
from abicheck.buildsource.source_link import link_source_abi

_HEADER = """
struct Text {
  Text(); Text(const char*); Text(const Text&); Text(Text&&) noexcept; ~Text();
  Text& operator=(const Text&); Text& operator=(Text&&) noexcept;
};
struct Ctor { Ctor(int); int v; };
struct Dtor { ~Dtor(); int v; };
struct Defaulted {
  Defaulted() = default;
  Defaulted(const Defaulted&) = default;
  Defaulted& operator=(const Defaulted&) = default;
  ~Defaulted() = default;
  int v = 3;
  Text s;
};
struct Virtual { virtual ~Virtual(); virtual int f(); int v; };
struct Derived : Virtual { Derived(int); int f() override; Text s; };
struct MemberTemplates {
  template <class T> T get(T t) const { return t; }
  template <class T> struct In { T t; };
  template <class T> static constexpr T one = T(1);
  template <class T> static constexpr T one<T*> = 2;
  int v;
};
struct Nested { struct N { N(int); Text q; }; N n; N m = 3; };
struct Union { union { int v; float f; }; Union(); };
struct Lambda { int v = [] { return 4; }(); Text s{"x"}; };
struct Inherits : Ctor { using Ctor::Ctor; };
struct Plain { int a; double b; };
#if __cplusplus >= 202002L
#include <compare>
struct Compared { int x; auto operator<=>(const Compared&) const = default; };
#endif
"""

_USES = """
#include "api.hpp"
template <class T> void use(T a) { T b(a); T c(static_cast<T&&>(a)); b = c; b = static_cast<T&&>(c); }
void all(Ctor& a, Dtor& b, Defaulted& c, Derived& d, MemberTemplates& e, Nested& f,
         Union& g, Lambda& h, Inherits& i, Plain& j) {
  use(a); use(b); use(c); use(d); use(e); use(f); use(g); use(h); use(i); use(j);
  Defaulted x; Lambda y; Inherits z(4); MemberTemplates::In<int> in; in.t = 1;
  e.get(1); e.get(2.0);
  (void)MemberTemplates::one<int>; (void)MemberTemplates::one<int*>;
}
Ctor::Ctor(int x) : v(x) {}
Dtor::~Dtor() {}
Virtual::~Virtual() {}
int Virtual::f() { return 1; }
Derived::Derived(int) {}
int Derived::f() { return 2; }
Nested::N::N(int) {}
Union::Union() {}
#if __cplusplus >= 202002L
bool compare(const Compared& a) { return a < a && a == a && a != a; }
#endif
"""

#: (record, its text, the text one unit sees instead).
_VARIANTS = (
    ("Ctor", "Ctor(int); int v; };", "Ctor(int); long v; };"),
    ("Dtor", "~Dtor(); int v;", "~Dtor(); char v;"),
    ("Defaulted", "  Defaulted() = default;", "  Defaulted() {}"),
    ("Derived", "Derived(int);", "Derived(int); Derived(const Derived&) = delete;"),
    ("MemberTemplates", "T get(T t) const { return t; }", "T get(T t) { return t; }"),
    ("MemberTemplates", "one<T*> = 2", "one<T*> = 5"),
    ("Union", "int v; float f; };", "int v; double f; };"),
    ("Plain", "int a; double b;", "double b; int a;"),
)

_NEEDS_CLANG = pytest.mark.skipif(
    shutil.which("clang++") is None, reason="clang++ not installed"
)


def _conflicts(tmp_path: Path, std: str, *units: tuple[str, str]) -> list[str]:
    """Names in the linked surface's ODR conflicts for (header, source) *units*."""
    tus = []
    for index, (header, source) in enumerate(units):
        # Same relative header path in both, as two units of one checkout see it.
        work = tmp_path / f"tu{index}"
        work.mkdir()
        (work / "api.hpp").write_text(header, encoding="utf-8")
        (work / "unit.cpp").write_text(source, encoding="utf-8")
        run = subprocess.run(
            ["clang++", f"-std={std}", *SOURCE_AST_PARSE_FLAGS, "-fsyntax-only"]
            + ["-Xclang", "-ast-dump=json", "unit.cpp"],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert run.returncode == 0, run.stderr
        unit = CompileUnit(id=f"cu://{index}", source="unit.cpp", language="CXX")
        tus.append(
            source_abi_from_clang_ast(json.loads(run.stdout), unit, ["api.hpp"], "")
        )
    records = {e.qualified_name for tu in tus for e in tu.types}
    assert {"Ctor", "Plain", "MemberTemplates"} <= records, "surface was not read"
    surface = link_source_abi(tus)
    return sorted({str(c["qualified_name"]) for c in surface.odr_conflicts})


@pytest.mark.integration
@_NEEDS_CLANG
@pytest.mark.parametrize("std", ["c++17", "c++20"])
def test_using_a_class_does_not_change_its_definition(tmp_path: Path, std: str) -> None:
    including_only = '#include "api.hpp"\n'
    assert _conflicts(tmp_path, std, (_HEADER, including_only), (_HEADER, _USES)) == []


@pytest.mark.integration
@_NEEDS_CLANG
@pytest.mark.parametrize(
    ("record", "text", "other"), _VARIANTS, ids=[f"{v[0]}:{v[2]}" for v in _VARIANTS]
)
def test_a_real_variant_of_one_class_is_still_a_conflict(
    tmp_path: Path, record: str, text: str, other: str
) -> None:
    assert _HEADER.count(text) == 1
    including_only = '#include "api.hpp"\n'
    got = _conflicts(
        tmp_path,
        "c++17",
        (_HEADER, including_only),
        (_HEADER.replace(text, other), including_only),
    )
    assert got == [record]


def test_only_implicit_functions_are_dropped_never_fields() -> None:
    """Captures of a closure are implicit fields and define its layout."""
    record = {
        "kind": "CXXRecordDecl",
        "inner": [
            {"kind": "FieldDecl", "isImplicit": True, "type": {"qualType": "int"}},
            {"kind": "CXXConstructorDecl", "isImplicit": True, "name": "S"},
            {"kind": "CXXMethodDecl", "name": "f", "type": {"qualType": "void ()"}},
        ],
    }
    assert [c["kind"] for c in authored_record(record)["inner"]] == [
        "FieldDecl",
        "CXXMethodDecl",
    ]
    assert len(record["inner"]) == 3, "the caller's tree is not modified"
