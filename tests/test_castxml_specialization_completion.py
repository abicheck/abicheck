"""A specialization the headers only name keeps its layout in every frontend.

``int f(Box<int> *)`` does not instantiate ``Box<int>``, so CastXML used to
report it incomplete, clang recorded nothing, and a moved field compared as no
change. The oracle is
the compiler's own ``sizeof``/``offsetof`` over both headers.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from abicheck.errors import SnapshotError
from abicheck.extract.headers.castxml.specialization_completion import (
    complete_named_specializations,
    incomplete_specializations,
)
from abicheck.extract.headers.specialization_nesting import CompletedNames
from tests.test_source_names_integration import build, compare

_LAYOUT_KINDS = {
    "type_size_changed",
    "type_field_offset_changed",
    "type_field_added",
    "type_field_removed",
    "type_field_type_changed",
    "type_base_changed",
}

_ONE = "template <class T> struct Box { T value; };\n"
_TWO = "template <class T> struct Box { long head; T value; };\n"

CASES = {
    "pointer_parameter": (_ONE, _TWO, "int f(Box<int> *);", "Box<int>"),
    "reference_parameter": (_ONE, _TWO, "int f(const Box<int> &);", "Box<int>"),
    "return_pointer": (_ONE, _TWO, "Box<int> *f();", "Box<int>"),
    "function_pointer": (_ONE, _TWO, "void f(void (*)(Box<int> *));", "Box<int>"),
    "pointer_member": (
        _ONE,
        _TWO,
        "struct Owner { Box<int> *box; }; int f(Owner *);",
        "Box<int>",
    ),
    "member_class": (
        "template <class T> struct Out { struct Node { T value; }; };\n",
        "template <class T> struct Out { struct Node { long head; T value; }; };\n",
        "int f(Out<int>::Node *);",
        "Out<int>::Node",
    ),
    "partial_specialization_added": (
        _ONE,
        _ONE + "template <class T> struct Box<T *> { long head; T *value; };\n",
        "int f(Box<int *> *);",
        "Box<int *>",
    ),
    "explicit_specialization_added": (
        _ONE,
        _ONE + "template <> struct Box<int> { long head; int value; };\n",
        "int f(Box<int> *);",
        "Box<int>",
    ),
    "implicitly_instantiated_member": (
        _ONE,
        _TWO,
        "struct Owner { Box<int> box; }; int f(Owner *);",
        "Box<int>",
    ),
    "non_type_argument": (
        "template <class T, int N> struct Arr { T head[N]; T value; };\n",
        "template <class T, int N> struct Arr { T head[N + 1]; T value; };\n",
        "int f(Arr<char, 4> *);",
        "Arr<char, 4>",
    ),
    # The parenthesis is the argument's, not that of an unnamed entity.
    "function_pointer_argument": (
        _ONE,
        _TWO,
        "int f(Box<int (*)(int)> *);",
        "Box<int (*)(int)>",
    ),
    "member_function_pointer_argument": (
        _ONE,
        _TWO,
        "struct Has { int get(int) const; }; int f(Box<int (Has::*)(int) const> *);",
        "Box<int (Has::*)(int) const>",
    ),
    # The compiler warns about the literal it printed; that is no rejection.
    "literal_the_compiler_warns_about": (
        "template <class T, unsigned long N> struct Buf { T value; };\n",
        "template <class T, unsigned long N> struct Buf { long head; T value; };\n",
        "int f(Buf<int, 18446744073709551615ul> *);",
        "Buf<int, 18446744073709551615ul>",
    ),
    "nullptr_argument": (
        _ONE,
        _TWO,
        "int f(Box<decltype(nullptr)> *);",
        "Box<decltype(nullptr)>",
    ),
    "function_type_argument": (
        "template <class T> struct Slot { T *value; };\n",
        "template <class T> struct Slot { long head; T *value; };\n",
        "int f(Slot<void (int, char)> *);",
        "Slot<void (int, char)>",
    ),
    "reached_through_another": (
        _ONE + "template <class T> struct Hold { Box<T> *box; };\n",
        _TWO + "template <class T> struct Hold { Box<T> *box; };\n",
        "int f(Hold<int> *);",
        "Box<int>",
    ),
}


def _offset(directory: Path, spelling: str) -> str:
    probe = directory / "probe.cpp"
    probe.write_text(
        '#include "api.h"\n#include <cstddef>\n#include <cstdio>\n'
        f"using X = {spelling};\n"
        'int main() { std::printf("%zu %zu", sizeof(X), offsetof(X, value)); }\n'
    )
    exe = directory / "probe"
    subprocess.run(["g++", str(probe), "-o", str(exe)], check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True).stdout


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang", "hybrid"])
@pytest.mark.parametrize("name", CASES)
def test_named_specialization_layout_is_compared(
    tmp_path: Path, name: str, frontend: str
) -> None:
    old, new, use, spelling = CASES[name]
    # Rejected probes (declared only, private, ill-formed) must not stop it.
    noise = (
        "template <class T> struct Fwd; Fwd<int> *n1();\n"
        "class Pr { template <class T> struct Z { T z; }; public: Z<int> *n2(); };\n"
        "template <class T> struct Bad { typename T::nope x; }; Bad<int> *n3();\n"
    )
    for side, header in (("old", old), ("new", new), ("same", old)):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(
            f"#pragma once\n{noise}{header}{use}\nint anchor();\n"
        )
        build(tmp_path / side, "int anchor() { return 1; }")
    assert _offset(tmp_path / "old", spelling) != _offset(tmp_path / "new", spelling)

    found = compare(tmp_path, frontend=frontend).keys()
    assert _LAYOUT_KINDS & found
    if name == "literal_the_compiler_warns_about":
        # The template's own new field is found without its specialization.
        assert "type_field_offset_changed" in found

    shutil.rmtree(tmp_path / "new")
    (tmp_path / "same").rename(tmp_path / "new")
    assert not _LAYOUT_KINDS & compare(tmp_path, frontend=frontend).keys()


_TEMPLATE_ARGUMENT = (
    "template <class T> struct D {};\n"
    "template <template <class> class C> struct Q { %sint value; C<int> *c; };\n"
)


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_template_argument_specialization_is_not_laid_out_by_clang(
    tmp_path: Path, frontend: str
) -> None:
    """Clang's JSON leaves a template template argument unnamed, so ``Q<D>`` has
    no spelling to assert; the pattern's new field is still reported."""
    for side, head in (("old", ""), ("new", "long head; ")):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(
            f"#pragma once\n{_TEMPLATE_ARGUMENT % head}int f(Q<D> *);\nint anchor();\n"
        )
        build(tmp_path / side, "int anchor() { return 1; }")
    assert _offset(tmp_path / "old", "Q<D>") != _offset(tmp_path / "new", "Q<D>")

    found = compare(tmp_path, frontend=frontend)

    assert {"type_field_added", "type_field_added_compatible"} & found.keys()
    assert ("type_field_offset_changed" in found) is (frontend == "castxml")


def _document(header: str, *records: str):
    return fromstring(
        '<CastXML><Namespace id="_1" name="::"/>'
        + "".join(records)
        + f'<File id="f1" name="{header}"/><File id="f2" name="/usr/include/v"/>'
        "</CastXML>"
    )


def _record(ident: str, name: str, *, complete: bool = False, extra: str = "") -> str:
    state = "" if complete else 'incomplete="1"'
    return (
        f'<Struct id="{ident}" name="{name}" context="_1" file="f1" {state} {extra}/>'
    )


def test_only_spellable_local_specializations_are_candidates(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("")
    root = _document(
        str(header),
        _record("a", "Box&lt;int&gt;"),
        _record("b", "Box&lt;long&gt;", complete=True),
        _record("c", "Plain"),
        _record("d", "Box&lt;char&gt;", extra='access="private"'),
        '<Struct id="e" name="v&lt;int&gt;" context="_1" file="f2" incomplete="1"/>',
    )
    assert incomplete_specializations(root, [header]) == ("::Box<int>",)


def test_a_rejected_line_is_dropped_and_the_rest_completed(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("")
    out = tmp_path / "out.xml"
    out.write_text("first")
    before = _document(
        str(header), _record("a", "A&lt;int&gt;"), _record("b", "B&lt;int&gt;")
    )
    after = _document(
        str(header),
        _record("a", "A&lt;int&gt;"),
        _record("b", "B&lt;int&gt;", complete=True),
    )
    asked: list[tuple[str, ...]] = []

    def attempt(path: Path, *, completions: tuple[str, ...]):
        asked.append(completions)
        if any("A<int>" in line for line in completions):
            raise SnapshotError(
                "castxml failed: /tmp/abicheck_castxml_x/aggregate.hpp:3:1: error"
            )
        path.write_text("second")
        return after

    assert complete_named_specializations(before, [header], out, attempt) is after
    assert out.read_text() == "second"
    assert [len(lines) for lines in asked] == [2, 1]


def test_an_unlocated_failure_keeps_the_first_parse(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("")
    out = tmp_path / "out.xml"
    out.write_text("first")
    root = _document(str(header), _record("a", "A&lt;int&gt;"))

    def attempt(path: Path, *, completions: tuple[str, ...]):
        raise SnapshotError("castxml timed out")

    assert complete_named_specializations(root, [header], out, attempt) is root
    assert out.read_text() == "first"


_CHAIN = """#pragma once
#define API __attribute__((ms_abi))
template <class T> struct future {
  T *value;
  future<future> then();
};
template <class T> struct Inner { T value; };
template <class T> struct Outer { Inner<T> *inner; };
extern "C" int API anchor(future<int> *, Outer<int> *);
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("clang++"), reason="needs clang++")
def test_an_endless_chain_costs_a_few_runs_and_one_preprocessing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``then`` names one more ``future`` for each one completed."""
    from abicheck.extract.headers.castxml import backend

    header = tmp_path / "api.h"
    header.write_text(_CHAIN)
    given: list[CompletedNames | None] = []
    evidence: list[object] = []
    joined, recorded = (
        backend.join_clang_semantics,
        backend._record_calling_convention_macros,
    )

    def join(*args, **kwargs):
        given.append(kwargs["completed_names"])
        return joined(*args, **kwargs)

    def record(*args):
        evidence.append(args)
        return recorded(*args)

    monkeypatch.setattr(backend, "join_clang_semantics", join)
    monkeypatch.setattr(backend, "_record_calling_convention_macros", record)
    root = backend.castxml_dump([header], [], lang="c++")

    names = {"future<int>", "future<future<int>>", "Outer<int>", "Inner<int>"}
    assert [set(n.added) for n in given if n] == [{f"::{name}" for name in names}]
    assert given[0] is not None and set(given[0].added) <= set(given[0].complete)
    assert len(evidence) == 1
    complete = {
        node.get("name", "").replace(" ", "")
        for node in root
        if node.tag == "Struct" and node.get("incomplete") != "1"
    }
    assert {name.replace(" ", "") for name in names} <= complete


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("clang"), reason="needs clang")
@pytest.mark.parametrize("shared", [True, False])
def test_a_tree_for_named_classes_does_not_answer_a_search(
    tmp_path: Path, shared: bool
) -> None:
    """Whether the request's table or its cache entry kept that tree, the
    search completes the class only clang sees and no more of the chain."""
    from abicheck.extract.headers.clang.backend import clang_header_dump
    from abicheck.extract.headers.clang.named_specializations import (
        named_specializations,
    )
    from abicheck.storage.header_ast_cache import ast_acquisition_scope

    header, untouched = tmp_path / "api.h", tmp_path / "other.h"
    for path in (header, untouched):
        path.write_text(
            _CHAIN + "template <class T> struct ClangOnly { T v; };\n"
            "void only(ClangOnly<int> *);\n"
        )

    def incomplete(path: Path, known: CompletedNames | None) -> set[str]:
        root = clang_header_dump([path], [], lang="c++", completed_names=known)[0]
        return {n.replace(" ", "") for n in named_specializations(root, [path])}

    names = ("::future<int>", "::future<future<int>>", "::Outer<int>", "::Inner<int>")
    with ast_acquisition_scope() if shared else nullcontext():
        named = incomplete(header, CompletedNames(names, names))
        searched = incomplete(header, None)
        fresh = incomplete(untouched, None)
    assert "::ClangOnly<int>" in named
    assert searched == fresh
    assert "::ClangOnly<int>" not in searched
    assert "::future<future<future<int>>>" in searched


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
def test_a_defaulted_move_that_starts_to_throw_is_not_reported(tmp_path: Path) -> None:
    """The member's own move is; clang never evaluated ``Whole``'s."""
    for side, spec in (("old", "noexcept"), ("new", "")):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(
            f"#pragma once\nstruct Part {{ Part(Part &&) {spec}; void *p; }};\n"
            "struct Whole { Whole(Whole &&) = default; Part part; };\n"
            "int anchor();\n"
        )
        build(
            tmp_path / side,
            f"Part::Part(Part &&) {spec} {{}}\nint anchor() {{ return 1; }}",
        )
    found = compare(tmp_path, frontend="castxml")["func_noexcept_removed"]
    assert "Part" in str(found) and "Whole" not in str(found)


def _scripted(
    tmp_path: Path, first: str, answer
) -> tuple[list[tuple[str, ...]], list[str]]:
    """The assertions asked and the names completed, for a scripted CastXML."""
    header = tmp_path / "api.h"
    header.write_text("")
    out = tmp_path / "out.xml"
    out.write_text("first")
    asked: list[tuple[str, ...]] = []
    accepted: list[str] = []

    def attempt(path: Path, *, completions: tuple[str, ...]):
        asked.append(completions)
        rejected, document = answer(completions)
        if rejected:
            raise SnapshotError(
                "".join(
                    f"{tmp_path}/abicheck_castxml_x/aggregate.hpp:{3 + i}:1: error\n"
                    for i in rejected
                )
            )
        path.write_text("rerun")
        return document

    complete_named_specializations(
        _document(str(header), first), [header], out, attempt, accepted
    )
    return asked, accepted


def test_a_declared_only_template_costs_no_rerun(tmp_path: Path) -> None:
    header = str(tmp_path / "api.h")
    names = ("Fwd", "Box", "Own")
    plain = _record("p", "Plain", complete=True)

    def document(*complete: str) -> str:
        return plain + "".join(
            _record(n, f"{n}&lt;int&gt;", complete=n in complete) for n in names
        )

    asked, accepted = _scripted(
        tmp_path,
        document(),
        lambda lines: ((), _document(header, document("Box", "Own"))),
    )

    assert len(asked) == 1
    assert accepted == ["::Box<int>", "::Own<int>"]


@pytest.mark.parametrize("count", [3, 25])
def test_a_compiler_that_cannot_answer_softly_is_asked_by_size(
    tmp_path: Path, count: int
) -> None:
    header = str(tmp_path / "api.h")
    names = [f"T{i:02}" for i in range(count)]

    def document(complete: bool) -> str:
        return _record("p", "Plain", complete=True) + "".join(
            _record(n, f"{n}&lt;int&gt;", complete=complete) for n in names
        )

    def answer(lines: tuple[str, ...]):
        if all("sizeof" in line for line in lines):
            return (), _document(header, document(True))
        return range(count), None

    asked, accepted = _scripted(tmp_path, document(False), answer)

    assert len(asked) == 2
    assert accepted == [f"::{n}<int>" for n in names]


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("castxml"), reason="needs castxml")
@pytest.mark.parametrize("standard", ["c++98", "c++11", "c++20"])
def test_both_questions_complete_the_same_classes(
    tmp_path: Path, standard: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.extract.headers.castxml import backend, specialization_completion

    text = (
        "#pragma once\nstruct Plain { int p; };\n"
        "template <class T> struct Fwd; Fwd<int> *declared();\n"
        "template <class T> struct Full { T a; T *b; }; Full<long> *full();\n"
        "template <class T> struct Base { T b; };\n"
        "template <class T> struct Derived : Base<T> { T d; }; Derived<int> *der();\n"
        "template <class T> union Either { T a; char c; }; Either<int> *either();\n"
        "template <> struct Fwd<char>; Fwd<char> *special();\n"
    )
    found = []
    for name in ("soft", "sized"):
        (tmp_path / name).mkdir()
        header = tmp_path / name / "api.h"
        header.write_text(text)
        runs: list[object] = []
        run = backend._run_castxml_attempt
        monkeypatch.setattr(
            backend,
            "_run_castxml_attempt",
            lambda *a, _run=run, _runs=runs, **k: (_runs.append(1), _run(*a, **k))[1],
        )
        if name == "sized":
            monkeypatch.setattr(
                specialization_completion, "_unrelated_class", lambda _root: None
            )
        root = backend.castxml_dump(
            [header], [], lang="c++", gcc_option_tokens=(f"-std={standard}",)
        )
        monkeypatch.undo()
        records = {
            el.get("name"): (el.get("incomplete"), el.get("size"), el.get("align"))
            for el in root
            if el.tag in {"Struct", "Class", "Union"}
        }
        found.append((records, len(runs)))
    (soft, soft_runs), (sized, sized_runs) = found
    assert soft == sized
    assert soft["Fwd<int>"][0] == "1" and soft["Full<long>"][0] is None
    assert soft_runs < sized_runs


@pytest.mark.integration
@pytest.mark.skipif(not shutil.which("castxml"), reason="needs castxml")
@pytest.mark.parametrize(
    "plain", ["struct stat { int a; }; int stat(int);", "#define U int"]
)
def test_an_unusable_plain_class_costs_no_link_of_a_chain(
    tmp_path: Path, plain: str
) -> None:
    """Six links take all the rounds there are."""
    from abicheck.extract.headers.castxml import backend

    links = "".join(
        f"template <class T> struct L{i} {{ L{i + 1}<T> *p; }};\n"
        for i in range(5, 0, -1)
    )
    header = tmp_path / "api.h"
    header.write_text(
        ("struct U { int a; };\n" if "#define" in plain else "")
        + f"{plain}\ntemplate <class T> struct L6 {{ T v; }};\n{links}"
        "int f(L1<int> *);\n"
    )
    root = backend.castxml_dump([header], [], lang="c++")
    links_found = {
        el.get("name"): el.get("incomplete")
        for el in root.iterfind("Struct")
        if el.get("name", "").endswith("<int>")
    }
    assert links_found == {f"L{i}<int>": None for i in range(1, 7)}
