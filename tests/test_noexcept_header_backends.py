# SPDX-License-Identifier: Apache-2.0
"""``noexcept`` and C++20 constraint edits through the header backends.

CastXML can supply written constraints in its XML. Older CastXML versions
use the Clang AST join for constraints. Without either observation the
comparison reports partial assurance for the missing facts.

Oracle: the C++ compiler, not abicheck. Each shape carries a consumer
translation unit written against the *old* header (an overrider of every
virtual with the old signature, a call with the argument type the old
template accepted). Whether it still compiles against the *new* header
decides whether the edit is a source break; abicheck's verdict must reach
``API_BREAK`` exactly when it does not.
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

from abicheck.checker import compare
from abicheck.cli import main
from abicheck.dumper import dump
from abicheck.errors import SnapshotError
from abicheck.model import FactStatus
from abicheck.policy.analysis_assurance._concepts import CONCEPT_GAP_DIMENSION
from abicheck.policy.analysis_assurance._noexcept import NOEXCEPT_GAP_DIMENSION
from abicheck.serialization import load_snapshot, save_snapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not all(shutil.which(t) for t in ("g++", "castxml", "clang++")),
        reason="needs g++, castxml and clang++",
    ),
]

_STD = "-std=c++20"


@dataclass(frozen=True)
class Shape:
    name: str
    old: str
    new: str
    source: str  # the library's out-of-line definitions (old and new alike)
    consumer: str  # written against the old header
    kinds: frozenset[str]  # kinds both backends must report


_SHAPE_VIRTUAL = (
    "struct Shape { virtual ~Shape(); virtual int area() const{q}; int w; };"
)
_SHAPES = (
    Shape(
        "virtual_method_noexcept_added",
        _SHAPE_VIRTUAL.replace("{q}", ""),
        _SHAPE_VIRTUAL.replace("{q}", " noexcept"),
        "Shape::~Shape() {} int Shape::area() const {q} { return w; }",
        "struct Sq : Shape { int area() const override { return 1; } };",
        frozenset({"FUNC_NOEXCEPT_ADDED", "FUNC_VIRTUAL_NOEXCEPT_ADDED"}),
    ),
    Shape(
        # A macro spelling: the join reads the expanded specification.
        "virtual_method_noexcept_macro",
        "#define API_NOTHROW\n" + _SHAPE_VIRTUAL.replace("{q}", " API_NOTHROW"),
        "#define API_NOTHROW noexcept\n"
        + _SHAPE_VIRTUAL.replace("{q}", " API_NOTHROW"),
        "Shape::~Shape() {} int Shape::area() const {q} { return w; }",
        "struct Sq : Shape { int area() const override { return 1; } };",
        frozenset({"FUNC_NOEXCEPT_ADDED", "FUNC_VIRTUAL_NOEXCEPT_ADDED"}),
    ),
    Shape(
        "virtual_method_noexcept_removed",
        _SHAPE_VIRTUAL.replace("{q}", " noexcept"),
        _SHAPE_VIRTUAL.replace("{q}", ""),
        "Shape::~Shape() {} int Shape::area() const {q} { return w; }",
        "struct Sq : Shape { int area() const noexcept override { return 1; } };",
        frozenset({"FUNC_NOEXCEPT_REMOVED"}),
    ),
    Shape(
        "free_function_noexcept_added",
        "int count(int x);",
        "int count(int x) noexcept;",
        "int count(int x) {q} { return x; }",
        "int use() { return count(1); }",
        frozenset({"FUNC_NOEXCEPT_ADDED"}),
    ),
    Shape(
        "method_noexcept_added",
        "struct Box { int get() const; int v; };",
        "struct Box { int get() const noexcept; int v; };",
        "int Box::get() const {q} { return v; }",
        "int use(const Box& b) { return b.get(); }",
        frozenset({"FUNC_NOEXCEPT_ADDED"}),
    ),
    Shape(
        "constructor_noexcept_added",
        "struct Res { Res(int n); int n; };",
        "struct Res { Res(int n) noexcept; int n; };",
        "Res::Res(int v) {q} : n(v) {}",
        "Res make() { return Res(3); }",
        frozenset({"FUNC_NOEXCEPT_ADDED"}),
    ),
    Shape(
        # noexcept(false) is a throwing specification: nothing changed.
        "noexcept_false_is_not_noexcept",
        "int count(int x);",
        "int count(int x) noexcept(false);",
        "int count(int x) { return x; }",
        "int use() { return count(1); }",
        frozenset(),
    ),
    Shape(
        "requires_clause_added",
        "template <typename T> T clampv(T v) { return v < 0 ? T(0) : v; }\nint api(int);",
        "template <typename T> requires (sizeof(T) >= 4) T clampv(T v) "
        "{ return v < 0 ? T(0) : v; }\nint api(int);",
        "int api(int x) { return x; }",
        "short use() { return clampv((short)-3); }",
        frozenset({"CONCEPT_TIGHTENED"}),
    ),
    Shape(
        "concept_on_class_template",
        "#include <concepts>\ntemplate <typename T> struct Cell { T v; };\nint api(int);",
        "#include <concepts>\ntemplate <std::integral T> struct Cell { T v; };\nint api(int);",
        "int api(int x) { return x; }",
        "Cell<double> c{1.5};",
        frozenset({"CONCEPT_TIGHTENED"}),
    ),
    Shape(
        "abbreviated_template_constrained",
        "#include <concepts>\ninline int twice(auto v) { return int(v) * 2; }\nint api(int);",
        "#include <concepts>\ninline int twice(std::integral auto v) "
        "{ return int(v) * 2; }\nint api(int);",
        "int api(int x) { return x; }",
        "int use() { return twice(1.5); }",
        frozenset({"CONCEPT_TIGHTENED"}),
    ),
    Shape(
        # Unchanged constrained template: no finding, nothing unobserved.
        "unchanged_constraint",
        "#include <concepts>\ntemplate <std::integral T> T id(T v) { return v; }\nint api(int);",
        "#include <concepts>\ntemplate <std::integral T> T id(T v) { return v; }\nint api(int);",
        "int api(int x) { return x; }",
        "int use() { return id(1); }",
        frozenset(),
    ),
)


# Mach-O records the output path as the install name, so the old/ and new/
# builds would differ in it (SONAME_CHANGED); give both the same one.
_INSTALL_NAME = (
    ["-Wl,-install_name,@rpath/libapi.so"] if sys.platform == "darwin" else []
)


def _write(d: Path, side: str, header: str, source: str) -> tuple[Path, Path]:
    d.mkdir(parents=True, exist_ok=True)
    h = d / "api.h"
    h.write_text(header + "\n")
    src = d / "api.cpp"
    spec = (
        " noexcept" if "noexcept;" in header or "API_NOTHROW noexcept" in header else ""
    )
    src.write_text(f'#include "api.h"\n{source.replace("{q}", spec)}\n')
    so = d / "libapi.so"
    proc = subprocess.run(
        [
            "g++",
            _STD,
            "-shared",
            "-fPIC",
            "-g",
            *_INSTALL_NAME,
            "-o",
            str(so),
            str(src),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"{side} library did not build:\n{proc.stderr}"
    return so, h


def _consumer_compiles(header: Path, consumer: str, out: Path) -> bool:
    tu = out / "consumer.cpp"
    tu.write_text(f'#include "{header}"\n{consumer}\n')
    proc = subprocess.run(
        ["g++", _STD, "-fsyntax-only", str(tu)], capture_output=True, text=True
    )
    return proc.returncode == 0


def _compare(tmp_path: Path, shape: Shape, backend: str) -> tuple[object, Path, Path]:
    old_so, old_h = _write(tmp_path / "old", "old", shape.old, shape.source)
    new_so, new_h = _write(tmp_path / "new", "new", shape.new, shape.source)
    snaps = [
        dump(
            so,
            [h],
            version=v,
            compiler="c++",
            lang="c++",
            header_backend=backend,
            gcc_options=_STD,
        )
        for v, so, h in (("1", old_so, old_h), ("2", new_so, new_h))
    ]
    return compare(snaps[0], snaps[1]), old_h, new_h


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("shape", _SHAPES, ids=lambda s: s.name)
def test_verdict_matches_the_compiler_oracle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: Shape, backend: str
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    result, old_h, new_h = _compare(tmp_path, shape, backend)
    assert _consumer_compiles(old_h, shape.consumer, tmp_path / "old")
    source_break = not _consumer_compiles(new_h, shape.consumer, tmp_path / "new")
    kinds = {c.kind.name for c in result.changes}  # type: ignore[attr-defined]
    verdict = result.verdict.name  # type: ignore[attr-defined]
    assert shape.kinds <= kinds, (backend, verdict, sorted(kinds))
    assert (verdict in ("API_BREAK", "BREAKING")) is source_break, (
        backend,
        verdict,
        sorted(kinds),
        source_break,
    )
    if not shape.kinds:
        assert verdict == "NO_CHANGE", (backend, sorted(kinds))
    notes = result.analysis_assurance.notes  # type: ignore[attr-defined]
    assert not [
        n
        for n in notes
        if n.startswith((NOEXCEPT_GAP_DIMENSION, CONCEPT_GAP_DIMENSION))
    ]


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("spec", "nonthrowing"),
    [
        ("noexcept", True),
        ("noexcept((false))", False),
        ("noexcept(((0)))", False),
        ("noexcept(((true)))", True),
        ("noexcept(noexcept(static_cast<const volatile Box &&>(*this)))", True),
        ("noexcept(!noexcept(throw(0)))", True),
    ],
)
def test_exception_expression_boundaries(
    tmp_path: Path, backend: str, spec: str, nonthrowing: bool
) -> None:
    header = f"struct Box {{ void read() & {spec} {{}} }};\nint anchor();"
    so, api = _write(tmp_path, "header", header, "int anchor() { return 1; }")
    expected_spec = " noexcept" if nonthrowing else ""
    client = (
        "#include <type_traits>\n"
        f"using Expected = void (Box::*)() &{expected_spec};\n"
        "static_assert(std::is_same_v<decltype(&Box::read), Expected>);"
    )
    assert _consumer_compiles(api, client, tmp_path)
    snapshot = dump(
        so, [api], version="1", lang="c++", header_backend=backend, gcc_options=_STD
    )
    (read,) = [
        function
        for function in snapshot.declarations.functions
        if function.name == "read"
    ]
    assert read.is_noexcept is nonthrowing
    assert read.ref_qualifier == "&"
    assert not read.is_const and not read.is_volatile
    assert not read.exception_spec


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_clang_evaluates_conditional_exception_specifications(
    tmp_path: Path, backend: str
) -> None:
    header = """
namespace left {
constexpr bool safe = true;
inline void release() noexcept(safe) {}
using observed = decltype(&release);
}
namespace right {
constexpr bool safe = false;
inline void release() noexcept(safe) {}
using observed = decltype(&release);
}
inline void pointer_size() noexcept(sizeof(void*) == 0) {}
class Box { void unpublished() noexcept(sizeof(void*) == 0); };
int anchor();
"""
    so, api = _write(tmp_path, "header", header, "int anchor() { return 1; }")
    client = """
static_assert(noexcept(left::release()));
static_assert(!noexcept(right::release()));
static_assert(!noexcept(pointer_size()));
"""
    assert _consumer_compiles(api, client, tmp_path)
    snapshot = dump(
        so, [api], version="1", lang="c++", header_backend=backend, gcc_options=_STD
    )
    observed = {
        function.mangled: function.is_noexcept_fact
        for function in snapshot.declarations.functions
    }
    for symbol, expected in (
        ("_ZN4left7releaseEv", True),
        ("_ZN5right7releaseEv", False),
        ("_Z12pointer_sizev", False),
    ):
        fact = observed[symbol]
        assert fact is not None and fact.is_present and fact.value is expected


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_unresolved_noexcept_conditions_survive_snapshot_reload(
    tmp_path: Path, backend: str
) -> None:
    header = """
inline void overloaded(int) noexcept(sizeof(void*) > 0) {}
inline void overloaded(double) noexcept(sizeof(void*) == 0) {}
template<class T> inline void overloaded(T) noexcept(sizeof(T*) == 0) {}
inline void independent() noexcept(sizeof(void*) == 0) {}
int anchor();
"""
    so, api = _write(tmp_path, "header", header, "int anchor() { return 1; }")
    snapshot = dump(
        so,
        [api],
        version="1",
        lang="c++",
        header_backend=backend,
        gcc_options=_STD,
        public_headers=[api],
    )
    saved = tmp_path / "snapshot.json"
    save_snapshot(snapshot, saved)
    loaded = load_snapshot(saved)
    functions = loaded.declarations.functions
    overloaded = [f for f in functions if f.name == "overloaded"]
    assert {f.params[0].type for f in overloaded} >= {"int", "double"}
    assert all(
        f.is_noexcept_fact is not None
        and f.is_noexcept_fact.status is FactStatus.NOT_COLLECTED
        for f in overloaded
    )
    (independent,) = [f for f in functions if f.name == "independent"]
    assert independent.is_noexcept_fact is not None
    assert independent.is_noexcept_fact.is_present and independent.is_noexcept is False
    notes = compare(snapshot, loaded).analysis_assurance.notes
    assert any(note.startswith(NOEXCEPT_GAP_DIMENSION) for note in notes)


def test_compare_evaluated_noexcept_condition_cli(tmp_path: Path) -> None:
    header = (
        "int anchor();\ninline int take() noexcept(sizeof(void*) OP 0) { return 1; }"
    )
    so, old = _write(
        tmp_path / "old",
        "old",
        header.replace("OP", ">"),
        "int anchor() { return 1; }",
    )
    new = tmp_path / "new.hpp"
    new.write_text(header.replace("OP", "=="))
    report = tmp_path / "comparison.json"
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(so),
            str(so),
            "-H",
            f"old={old}",
            "-H",
            f"new={new}",
            "--set",
            "compile.frontend=clang",
            "--output",
            f"json={report}",
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text())
    assert payload["verdict"] == "COMPATIBLE_WITH_RISK"
    assert [change["kind"] for change in payload["changes"]] == [
        "func_noexcept_removed"
    ]


@pytest.mark.parametrize(
    ("condition", "verdict", "kinds"),
    [
        ("false", "COMPATIBLE_WITH_RISK", ["func_noexcept_removed"]),
        ("true", "NO_CHANGE", []),
    ],
)
def test_compare_parenthesized_noexcept_cli(
    tmp_path: Path, condition: str, verdict: str, kinds: list[str]
) -> None:
    header = (
        "int anchor();\n"
        "template <class Value> inline Value take(Value &value) SPEC "
        "{ return static_cast<Value &&>(value); }"
    )
    so, old = _write(
        tmp_path / "old",
        "old",
        header.replace("SPEC", "noexcept"),
        "int anchor() { return 1; }",
    )
    new = tmp_path / "new.hpp"
    new.write_text(header.replace("SPEC", f"noexcept((({condition})))"))
    report = tmp_path / "comparison.json"
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(so),
            str(so),
            "-H",
            f"old={old}",
            "-H",
            f"new={new}",
            "--set",
            "compile.frontend=clang",
            "--output",
            f"json={report}",
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(report.read_text())
    assert payload["verdict"] == verdict
    assert [change["kind"] for change in payload["changes"]] == kinds


def _no_clang(*_a: object, **_k: object) -> object:
    raise SnapshotError("clang not available (simulated)")


@pytest.mark.parametrize(
    "shape",
    [s for s in _SHAPES if s.kinds],
    ids=lambda s: s.name,
)
def test_castxml_without_its_clang_join_reports_available_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: Shape
) -> None:
    """Use the native constraint inventory or report the evidence gap."""
    import abicheck.extract.headers.castxml.clang_semantics_join as join
    from abicheck.extract.headers.castxml.probe import castxml_source_options

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    # Earlier vector or variable-template joins can already have fetched
    # the shared tree. Simulate its absence for all three consumers.
    monkeypatch.setattr(join.SharedClangTree, "acquire", _no_clang)
    result, old_h, new_h = _compare(tmp_path, shape, "castxml")
    assurance = result.analysis_assurance  # type: ignore[attr-defined]
    constrained = "CONCEPT_TIGHTENED" in shape.kinds
    kinds = {c.kind.name for c in result.changes}  # type: ignore[attr-defined]
    if constrained and "--castxml-source-contracts=1" in castxml_source_options(
        shutil.which("castxml") or "castxml"
    ):
        assert _consumer_compiles(old_h, shape.consumer, tmp_path / "old")
        assert not _consumer_compiles(new_h, shape.consumer, tmp_path / "new")
        assert "CONCEPT_TIGHTENED" in kinds
        assert "CONCEPT_CONSTRAINT_CHANGED" not in kinds
        assert result.verdict.name in ("API_BREAK", "BREAKING")  # type: ignore[attr-defined]
        assert not [n for n in assurance.notes if n.startswith(CONCEPT_GAP_DIMENSION)]
        return

    assert assurance.status != "complete"
    dimension = CONCEPT_GAP_DIMENSION if constrained else NOEXCEPT_GAP_DIMENSION
    assert [n for n in assurance.notes if n.startswith(dimension)], assurance.notes
    assert not (kinds & {"FUNC_NOEXCEPT_REMOVED", "FUNC_NOEXCEPT_ADDED"} - shape.kinds)


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_only_a_virtual_gaining_noexcept_reports_the_overrider_break(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    """``func_virtual_noexcept_added`` is the virtual case alone: a plain
    method gaining ``noexcept`` and a virtual losing it never report it."""
    from abicheck.model.change_catalog.kinds import ChangeKind

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    by_name = {s.name: s for s in _SHAPES}
    reported = {}
    for name in (
        "virtual_method_noexcept_added",
        "method_noexcept_added",
        "virtual_method_noexcept_removed",
    ):
        result, _old_h, _new_h = _compare(tmp_path / name, by_name[name], backend)
        reported[name] = {c.kind for c in result.changes}  # type: ignore[attr-defined]
    assert (
        ChangeKind.FUNC_VIRTUAL_NOEXCEPT_ADDED
        in reported["virtual_method_noexcept_added"]
    )
    assert (
        ChangeKind.FUNC_VIRTUAL_NOEXCEPT_ADDED not in reported["method_noexcept_added"]
    )
    assert (
        ChangeKind.FUNC_VIRTUAL_NOEXCEPT_ADDED
        not in reported["virtual_method_noexcept_removed"]
    )


@pytest.mark.parametrize(
    "shape",
    [s for s in _SHAPES if "noexcept" in s.name],
    ids=lambda s: s.name,
)
def test_castxml_join_does_not_depend_on_matching_mangling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: Shape
) -> None:
    """castxml and its clang join can mangle for different targets (clang's
    Windows default is MSVC, castxml emulates g++): the join still reads
    each specification, by qualified name and arity. Seen on the Windows
    integration lane; simulated here by targeting the join at MSVC."""
    import abicheck.extract.headers.castxml.clang_semantics_join as join

    real = join.clang_header_dump

    def msvc_join(
        headers: object, extra: object, compiler: object, **kw: object
    ) -> object:
        tokens = (
            *tuple(kw.pop("gcc_option_tokens", ()) or ()),
            "--target=x86_64-pc-windows-msvc",
        )  # type: ignore[arg-type]
        return real(headers, extra, compiler, gcc_option_tokens=tokens, **kw)  # type: ignore[arg-type]

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(join, "clang_header_dump", msvc_join)
    result, old_h, new_h = _compare(tmp_path, shape, "castxml")
    assert _consumer_compiles(old_h, shape.consumer, tmp_path / "old")
    source_break = not _consumer_compiles(new_h, shape.consumer, tmp_path / "new")
    kinds = {c.kind.name for c in result.changes}  # type: ignore[attr-defined]
    verdict = result.verdict.name  # type: ignore[attr-defined]
    assert shape.kinds <= kinds, (verdict, sorted(kinds))
    assert (verdict in ("API_BREAK", "BREAKING")) is source_break, (
        verdict,
        sorted(kinds),
    )
    assert result.analysis_assurance.status == "complete"  # type: ignore[attr-defined]


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_ctor_noexcept_stays_with_its_specialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    """CastXML emits no constructor mangling. Equal arity does not imply equal owner."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    header = """
        template<class T> struct Box { Box(int, int){q}; int seed; };
        extern template struct Box<int>;
        template<> struct Box<long> { Box(int, int); int seed; };
    """
    source = """
        template<class T> Box<T>::Box(int a, int b){q} : seed(a+b) {}
        template struct Box<int>;
        Box<long>::Box(int a, int b) : seed(a+b+OFFSET) {}
    """
    snaps = []
    for i, spec in enumerate(("", " noexcept", "")):
        home = tmp_path / str(i)
        so, h = _write(
            home, str(i), header.replace("{q}", spec), source.replace("OFFSET", str(i))
        )
        assert _consumer_compiles(
            h,
            f"static_assert(noexcept(Box<int>(1,2)) == {int(bool(spec))});"
            "static_assert(!noexcept(Box<long>(1,2)));",
            home,
        )
        snaps.append(
            dump(
                so,
                [h],
                version=str(i),
                compiler="c++",
                lang="c++",
                header_backend=backend,
                gcc_options=_STD,
            )
        )
    changed = compare(snaps[0], snaps[1])
    assert changed.verdict.name == "COMPATIBLE"
    assert [c.kind.name for c in changed.changes] == ["FUNC_NOEXCEPT_ADDED"]
    assert compare(snaps[0], snaps[2]).verdict.name == "NO_CHANGE"
