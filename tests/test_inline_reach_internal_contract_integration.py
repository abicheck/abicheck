"""Exports reached from public inline and template bodies are in the public
contract (ADR-049's 2026-12-12 amendment).

Bug class: an export that a body written in a public header calls, takes the
address of or reads is referenced by every consumer that uses the body, so
retyping or removing it breaks those consumers, whatever namespace it lives
in and whether or not a public declaration names it.

Oracle: a consumer program compiled against v1 and run against v2 (it must
fail with ``undefined symbol``), never abicheck's own contract code. Each
sibling shape reaches the internal export through a different AST form
(``CXXDependentScopeMemberExpr``, ``UnresolvedLookupExpr``,
``DependentScopeDeclRefExpr``, ``UnresolvedMemberExpr``, a ``DeclRefExpr`` of a
concrete declaration, a transitive internal inline body). The clang frontend
and CastXML's Clang join must report each as an ABI break (exit 4) on live
and stored operands. Without a Clang join the evidence remains uncollected.
Controls: the same internal export not referenced from public inline code, or
not exported at all, gains no ABI finding.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.errors import SnapshotError
from abicheck.extract.headers.clang.inline_reach import collect_inline_reach
from abicheck.policy.inline_reach_exports import inline_reached_exports
from abicheck.policy.public_surface_closure import resolve_public_surface
from abicheck.serialization import load_snapshot

pytestmark = [pytest.mark.integration]

_PRELUDE = '#pragma once\n#define LIB_EXPORT __attribute__((visibility("default")))\n'

#: name -> (header, implementation, consumer). ``PARAM`` is ``int`` in v1 and
#: ``long`` in v2.
_SHAPES: dict[str, tuple[str, str, str]] = {
    "internal_member_through_dependent_alias": (
        """
namespace lib { namespace detail {
template<class T> struct LIB_EXPORT Helper { static int value(T, PARAM); };
}
template<class T> struct Widget {
    using Base = detail::Helper<T>;
    int get(T value) const { return Base::value(value, 1); }
};
}
""",
        """
namespace lib { namespace detail {
template<class T> int Helper<T>::value(T value, PARAM delta) { return value + delta; }
template struct Helper<int>;
} }
""",
        "int main() { return lib::Widget<int>{}.get(2) == 3 ? 0 : 1; }",
    ),
    # detail::ops<T>::apply named through a dependent qualifier in a member
    # of a public class template (CXXDependentScopeMemberExpr).
    "dependent_member_of_internal_template": (
        """
namespace lib { namespace detail {
template <class T> struct LIB_EXPORT ops { static int apply(T, PARAM); };
}
template <class T> struct box { T v; int run() const { return detail::ops<T>::apply(v, 1); } };
}
""",
        """
namespace lib { namespace detail {
template <class T> int ops<T>::apply(T x, PARAM) { return (int)x; }
template struct ops<int>;
} }
""",
        "int main() { lib::box<int> b{3}; return b.run() == 3 ? 0 : 1; }",
    ),
    # An internal function template called from a dependent context
    # (UnresolvedLookupExpr with candidate IDs).
    "internal_function_template_instantiation": (
        """
namespace lib { namespace detail { template <class T> LIB_EXPORT int twice(T, PARAM); }
template <class T> struct box { T v; int run() const { return detail::twice<T>(v, 2); } };
}
""",
        """
namespace lib { namespace detail {
template <class T> int twice(T x, PARAM y) { return x * (int)y; }
template LIB_EXPORT int twice<int>(int, PARAM);
} }
""",
        "int main() { lib::box<int> b{3}; return b.run() == 6 ? 0 : 1; }",
    ),
    # A free function template calls an internal template's member through a
    # qualified dependent name (DependentScopeDeclRefExpr).
    "free_template_calls_internal_member": (
        """
namespace lib { namespace detail {
template <class T> struct LIB_EXPORT codec { static int encode(T, PARAM); };
}
template <class T> int encode(T v) { return detail::codec<T>::encode(v, 5); }
}
""",
        """
namespace lib { namespace detail {
template <class T> int codec<T>::encode(T x, PARAM y) { return (int)x + (int)y; }
template struct codec<int>;
} }
""",
        "int main() { return lib::encode(2) == 7 ? 0 : 1; }",
    ),
    # A public function template applies an internal operator template to a
    # template-dependent operand: Clang records a dependent ``BinaryOperator``
    # the operator is found for by argument-dependent lookup at instantiation.
    # v2 passes the first operand by reference (``PARAM`` is 8 bytes).
    "internal_operator_template_instantiation": (
        """
#include <type_traits>
namespace lib { namespace detail {
struct num { long v; };
template <class T>
LIB_EXPORT num operator+(std::conditional_t<sizeof(PARAM) == 8, const num&, num>, T);
}
template <class T> long bump(detail::num n, T x) { return (n + x).v; }
}
""",
        """
namespace lib { namespace detail {
template <class T>
num operator+(std::conditional_t<sizeof(PARAM) == 8, const num&, num> n, T x) {
  return num{n.v + (long)x};
}
template LIB_EXPORT num operator+<int>(
    std::conditional_t<sizeof(PARAM) == 8, const num&, num>, int);
} }
""",
        "int main() { lib::detail::num n{1}; return lib::bump(n, 2) == 3 ? 0 : 1; }",
    ),
    # A concrete internal function reached through an internal inline body
    # that the public inline function calls (transitive reach).
    "transitive_internal_inline_body": (
        """
namespace lib { namespace detail {
LIB_EXPORT int impl(PARAM);
inline int bridge(int x) { return impl(x) + 1; }
}
inline int api(int x) { return detail::bridge(x); }
}
""",
        "namespace lib { namespace detail { int impl(PARAM x) { return (int)x; } } }",
        "int main() { return lib::api(1) == 2 ? 0 : 1; }",
    ),
    # A static data member of an internal template read by inline code.
    # A static data member of an internal template read by inline code; v2
    # renames it (``id_int`` -> ``id_long``), so the v1 name disappears.
    "internal_static_data_member": (
        """
namespace lib { namespace detail { template <class T> struct LIB_EXPORT traits { static const int id_PARAM; }; }
template <class T> struct box { int id() const { return detail::traits<T>::id_PARAM; } };
}
""",
        """
namespace lib { namespace detail {
template <class T> const int traits<T>::id_PARAM = 4;
template struct traits<int>;
} }
""",
        "int main() { return lib::box<int>{}.id() == 4 ? 0 : 1; }",
    ),
    # A dependent call whose ordinary lookup finds a public candidate while
    # argument-dependent lookup selects the internal one (``usesADL`` with a
    # non-empty candidate set).
    "adl_beside_an_ordinary_candidate": (
        """
namespace lib { namespace detail { struct Tag {}; template <class T> LIB_EXPORT int dispatch(Tag, T); }
LIB_EXPORT int dispatch(int, int);
template <class T> struct box { T v; int run() const { return dispatch(detail::Tag{}, v); } };
}
""",
        """
namespace lib {
namespace detail {
template <class T> int dispatch(Tag, T x) { return (int)x; }
template LIB_EXPORT int dispatch<PARAM>(Tag, PARAM);
}
int dispatch(int a, int b) { return a + b; }
}
""",
        "int main() { lib::box<int> b{3}; return b.run() == 3 ? 0 : 1; }",
    ),
    # The called overload of an overloaded internal function changes.
    "called_internal_overload": (
        """
namespace lib { namespace detail { LIB_EXPORT int f(PARAM); LIB_EXPORT int f(const char*); }
inline int use() { return detail::f(1); }
}
""",
        """
namespace lib { namespace detail {
int f(PARAM x) { return (int)x; }
int f(const char*) { return 0; }
} }
""",
        "int main() { return lib::use() == 1 ? 0 : 1; }",
    ),
}

#: Controls: the internal export changes exactly as above, but no public
#: inline body reaches it (``unreferenced``) or it is not exported
#: (``not_exported``). Neither may gain an ABI finding.
_CONTROLS: dict[str, tuple[str, str]] = {
    "unreferenced": (
        """
namespace lib { namespace detail {
template <class T> struct LIB_EXPORT ops { static int apply(T, PARAM); };
}
template <class T> struct box { T v; int run() const { return (int)v; } };
}
""",
        """
namespace lib { namespace detail {
template <class T> int ops<T>::apply(T x, PARAM) { return (int)x; }
template struct ops<int>;
} }
""",
    ),
    "not_exported": (
        """
namespace lib { namespace detail {
template <class T> struct ops { static int apply(T, PARAM); };
}
template <class T> struct box { T v; int run() const { return detail::ops<T>::apply(v, 1); } };
}
""",
        """
namespace lib { namespace detail {
template <class T> int ops<T>::apply(T x, PARAM) { return (int)x; }
template struct ops<int>;
} }
""",
    ),
}

#: Controls whose changed export is a sibling of what a public body reaches,
#: among template instantiations no public declaration places in the
#: contract: an uncalled overload of the called function template, and a
#: member operator of a dependent operator's right-hand operand (never a
#: candidate). Each carries a consumer of the public body, the v1 linkage
#: name the body does call, and the sibling's, which must stay out.
_SIBLING_CONTROLS: dict[str, tuple[str, str, str, str, str]] = {
    "uncalled_internal_overload": (
        """
namespace lib { namespace detail {
template <class T> LIB_EXPORT int f(T);
template <class T> LIB_EXPORT int f(T, PARAM);
}
inline int use() { return detail::f(1); }
}
""",
        """
namespace lib { namespace detail {
template <class T> int f(T x) { return x; }
template <class T> int f(T, PARAM) { return 0; }
template LIB_EXPORT int f<int>(int);
template LIB_EXPORT int f<int>(int, PARAM);
} }
""",
        "int main() { return lib::use() == 1 ? 0 : 1; }",
        "_ZN3lib6detail1fIiEEiT_",
        "_ZN3lib6detail1fIiEEiT_i",
    ),
    "right_operand_member_operator": (
        """
namespace lib { namespace detail {
template <class U> struct LIB_EXPORT X { int operator+(PARAM) const; };
template <class U> LIB_EXPORT int operator+(int, X<U>);
}
template <class T> int add(T v) { return v + detail::X<int>{}; }
}
""",
        """
namespace lib { namespace detail {
template <class U> int X<U>::operator+(PARAM) const { return 1; }
template <class U> int operator+(int a, X<U>) { return a; }
template struct X<int>;
template LIB_EXPORT int operator+<int>(int, X<int>);
} }
""",
        "int main() { return lib::add(2) == 2 ? 0 : 1; }",
        "_ZN3lib6detailplIiEEiiNS0_1XIT_EE",
        "_ZNK3lib6detail1XIiEplEi",
    ),
}

_PARAMS = {"v1": "int", "v2": "long"}

#: The oneDAL ``init_impl`` shape, read from the field-shapes corpus rather
#: than copied (tests/CLAUDE.md): a public constructor template calls a
#: private member template whose exported instantiation takes an internal
#: argument type.
_CORPUS_SHAPE = "inline_reach_internal_member_template"
_CORPUS_CONSUMER = (
    "int main() { float d[2]; api::table t(d, 2); return t.count() == 2 ? 0 : 1; }"
)


def _need(*tools: str) -> None:
    if sys.platform != "linux":
        pytest.skip("ELF fixtures need Linux")
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        pytest.skip(f"needs {', '.join(missing)}")


def _compile_library(out: Path) -> None:
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-shared",
            "-fPIC",
            "-fvisibility=hidden",
            "-o",
            str(out / "liblib.so"),
            str(out / "lib.cpp"),
            f"-I{out}",
        ],
        check=True,
        capture_output=True,
    )


def _build(root: Path, header: str, impl: str) -> dict[str, Path]:
    sides = {}
    for side, param in _PARAMS.items():
        out = root / side
        out.mkdir(parents=True)
        (out / "lib.hpp").write_text(_PRELUDE + header.replace("PARAM", param))
        (out / "lib.cpp").write_text(
            '#include "lib.hpp"\n' + impl.replace("PARAM", param)
        )
        _compile_library(out)
        sides[side] = out
    return sides


def _build_corpus(root: Path) -> dict[str, Path]:
    """Both sides of the corpus shape, as ``lib.hpp``/``lib.cpp``."""
    from tests._field_shapes import replace_once, shape_sources

    sides = {}
    for side in _PARAMS:
        sources = shape_sources(_CORPUS_SHAPE, side)
        out = root / side
        out.mkdir(parents=True)
        (out / "lib.hpp").write_text(sources["api.h"])
        (out / "lib.cpp").write_text(
            replace_once(sources["api.cpp"], '#include "api.h"', '#include "lib.hpp"')
        )
        _compile_library(out)
        sides[side] = out
    return sides


#: Every shape: name -> (builder, consumer).
def _shape(name: str, root: Path) -> tuple[dict[str, Path], str]:
    if name == _CORPUS_SHAPE:
        return _build_corpus(root), _CORPUS_CONSUMER
    header, impl, consumer = _SHAPES[name]
    return _build(root, header, impl), consumer


_ALL_SHAPES = sorted([*_SHAPES, _CORPUS_SHAPE])


def _assert_consumer_breaks(sides: dict[str, Path], consumer: str) -> None:
    old, new = sides["v1"], sides["v2"]
    (old / "app.cpp").write_text('#include "lib.hpp"\n' + consumer + "\n")
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-o",
            str(old / "app"),
            str(old / "app.cpp"),
            f"-I{old}",
            f"-L{old}",
            "-llib",
        ],
        check=True,
        capture_output=True,
    )
    before = subprocess.run(
        [str(old / "app")],
        env={"LD_LIBRARY_PATH": str(old)},
        capture_output=True,
        text=True,
    )
    assert before.returncode == 0, before.stderr
    after = subprocess.run(
        [str(old / "app")],
        env={"LD_LIBRARY_PATH": str(new)},
        capture_output=True,
        text=True,
    )
    assert after.returncode != 0
    assert "undefined symbol" in after.stderr, after.stderr


def _frontend(frontend: str) -> list[str]:
    return ["--set", f"compile.frontend={frontend}", "--set", "compile.std=c++17"]


def _compare_live(
    sides: dict[str, Path], frontend: str, report: Path, *, contract: str | None = None
) -> int:
    old, new = sides["v1"], sides["v2"]
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(old / "liblib.so"),
            str(new / "liblib.so"),
            "--header",
            f"old={old / 'lib.hpp'}",
            "--header",
            f"new={new / 'lib.hpp'}",
            *_frontend(frontend),
            *(("--contract", contract) if contract else ()),
            "-o",
            f"json={report}",
        ],
    )
    assert result.exit_code in (0, 1, 2, 4), result.output[-2000:]
    return result.exit_code


def _dump(side: Path, frontend: str) -> Path:
    snapshot = side / f"{frontend}.json"
    result = CliRunner().invoke(
        main,
        [
            "dump",
            str(side / "liblib.so"),
            "-H",
            str(side / "lib.hpp"),
            *_frontend(frontend),
            "-o",
            str(snapshot),
        ],
    )
    assert result.exit_code == 0, result.output[-2000:]
    return snapshot


def _compare_stored(
    sides: dict[str, Path], frontend: str, *, contract: str | None = None
) -> int:
    old, new = (_dump(sides[s], frontend) for s in ("v1", "v2"))
    args = ["compare", str(old), str(new)]
    if contract:
        args += ["--contract", contract]
    return CliRunner().invoke(main, args).exit_code


@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_exported_destructors_bound_by_the_consumer_are_public(
    tmp_path: Path, backend: str
) -> None:
    _need("g++", "clang++", "nm", *(("castxml",) if backend == "castxml" else ()))
    sides = {}
    for revision, body in [("v1", ";"), ("v2", " {}")]:
        out = tmp_path / revision
        out.mkdir()
        (out / "lib.hpp").write_text(
            _PRELUDE
            + f"""
namespace lib {{
namespace detail {{
  struct LIB_EXPORT Base {{ ~Base(){body} }};
  struct LIB_EXPORT Unused {{ ~Unused(); }};
}}
struct Derived : detail::Base {{}};
struct LIB_EXPORT Value {{ ~Value(){body} }};
struct LIB_EXPORT LibraryOwned : detail::Unused {{ ~LibraryOwned(); }};
}}
"""
        )
        definitions = """
lib::detail::Unused::~Unused() {}
lib::LibraryOwned::~LibraryOwned() {}
"""
        if revision == "v1":
            definitions += "lib::detail::Base::~Base() {}\nlib::Value::~Value() {}\n"
        (out / "lib.cpp").write_text('#include "lib.hpp"\n' + definitions)
        _compile_library(out)
        sides[revision] = out
    base = "_ZN3lib6detail4BaseD2Ev"
    complete = "_ZN3lib5ValueD1Ev"
    unused = "_ZN3lib6detail6UnusedD2Ev"
    consumer = "int main() { lib::Derived derived; lib::Value value; }"
    _assert_consumer_breaks(sides, consumer)
    assert {base, complete} <= _nm(sides["v1"] / "app", "--undefined-only")
    assert unused not in _nm(sides["v1"] / "app", "--undefined-only")
    assert unused in _nm(sides["v2"] / "liblib.so")

    old, new = (_dump(sides[s], backend) for s in ("v1", "v2"))
    snapshot = load_snapshot(old)
    reached = inline_reached_exports(snapshot)
    assert base in reached
    assert "_ZN3lib6detail4BaseD1Ev" not in reached
    surface = resolve_public_surface(snapshot)
    assert {base, complete} <= surface.public_symbols
    assert unused not in surface.public_symbols
    report = tmp_path / "live.json"
    assert _compare_live(sides, backend, report, contract="public") == 4
    stored = tmp_path / "stored.json"
    assert _compare_snapshots(old, new, stored, "--contract", "public") == 4
    gating = _gating(json.loads(stored.read_text()))
    assert gating == _gating(json.loads(report.read_text()))
    assert {base, complete} <= {symbol for _, symbol in gating}


@pytest.mark.parametrize("shape", _ALL_SHAPES)
def test_reached_internal_export_change_is_an_abi_break_on_clang(
    tmp_path: Path, shape: str
) -> None:
    _need("g++", "clang++")
    sides, consumer = _shape(shape, tmp_path)
    _assert_consumer_breaks(sides, consumer)
    assert _compare_live(sides, "clang", tmp_path / "live.json") == 4
    assert _compare_stored(sides, "clang") == 4
    # The exports the consumer binds that v2 lost are what broke it (a
    # variable it reads may be copy-relocated into the consumer, so every
    # dynamic symbol of the consumer counts); each must be admitted through
    # the inline-reach fact, not by another rule.
    old, new = sides["v1"], sides["v2"]
    broken = (_nm(old / "app", "--extern-only") & _nm(old / "liblib.so")) - _nm(
        new / "liblib.so"
    )
    assert broken
    assert broken <= set(inline_reached_exports(load_snapshot(_dump(old, "clang"))))


def _nm(binary: Path, mode: str = "--defined-only") -> set[str]:
    out = subprocess.run(
        ["nm", "-D", mode, "--format=just-symbols", str(binary)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {line.strip() for line in out.splitlines() if line.strip()}


@pytest.mark.parametrize("shape", _ALL_SHAPES)
def test_castxml_joins_inline_reach_and_preserves_it_in_stored_operands(
    tmp_path: Path, shape: str
) -> None:
    _need("g++", "castxml", "clang++")
    sides, consumer = _shape(shape, tmp_path)
    _assert_consumer_breaks(sides, consumer)
    report = tmp_path / "castxml.json"
    assert _compare_live(sides, "castxml", report, contract="public") == 4
    assert _compare_stored(sides, "castxml", contract="public") == 4
    old, new = sides["v1"], sides["v2"]
    broken = (_nm(old / "app", "--extern-only") & _nm(old / "liblib.so")) - _nm(
        new / "liblib.so"
    )
    assert broken
    assert broken <= set(inline_reached_exports(load_snapshot(_dump(old, "castxml"))))


def test_castxml_without_the_clang_join_keeps_inline_reach_uncollected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _need("g++", "castxml")
    import abicheck.extract.headers.castxml.clang_semantics_join as joins

    def unavailable(*args, **kwargs):
        raise SnapshotError("Clang unavailable in this fixture")

    monkeypatch.setattr(joins, "clang_header_dump", unavailable)
    header, impl, _ = _SHAPES["internal_member_through_dependent_alias"]
    sides = _build(
        tmp_path,
        header + "\nLIB_EXPORT int stable();\n",
        impl + "\nint stable() { return 1; }\n",
    )
    snapshot = load_snapshot(_dump(sides["v1"], "castxml"))
    assert snapshot.cxx_inline_reach is None
    report = tmp_path / "missing-body-evidence.json"
    _compare_live(sides, "castxml", report, contract="public")
    data = json.loads(report.read_text())
    assert "inline-reach-not-collected" in data["surface_scope"]["notes"]
    assert data["surface_scope"]["confidence"] == "reduced"


def test_castxml_inline_join_cache_respects_the_public_header_scope(
    tmp_path: Path,
) -> None:
    _need("g++", "castxml", "clang++")
    from abicheck.extract.header_ast_fields import _inline_reach
    from abicheck.extract.headers.backend_protocol import HeaderParseRequest
    from abicheck.extract.headers.castxml.backend import CastxmlBackend

    sides, _ = _shape("internal_member_through_dependent_alias", tmp_path)
    header = sides["v1"] / "lib.hpp"
    other = sides["v1"] / "other.hpp"
    other.write_text("#pragma once\n", encoding="utf-8")
    backend = CastxmlBackend()
    results = []
    for public in (header, other, header):
        request = HeaderParseRequest(
            headers=[header, other],
            extra_includes=[],
            lang="c++",
            public_header_paths=[str(public)],
        )
        results.append(_inline_reach(backend.parse(request), "castxml"))
    assert results[0] == results[2]
    assert results[0] is not None and results[1] is not None
    assert results[0].reached["lib::detail::Helper::value"] == "lib::Widget::get"
    assert "lib::detail::Helper::value" not in results[1].reached


@pytest.mark.parametrize("control", sorted(_CONTROLS))
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_internal_export_outside_inline_reach_gains_no_abi_finding(
    tmp_path: Path, control: str, backend: str
) -> None:
    _need("g++", "clang++", *(("castxml",) if backend == "castxml" else ()))
    header, impl = _CONTROLS[control]
    sides = _build(tmp_path, header, impl)
    report = tmp_path / "control.json"
    assert _compare_live(sides, backend, report, contract="public") != 4
    doc = json.loads(report.read_text())
    gating = [c for c in doc["changes"] if c.get("gate_contribution") == 4]
    assert gating == []
    snapshot = json.loads(_dump(sides["v1"], backend).read_text())
    reach = snapshot["sections"]["declarations"]["extensions"][
        "abicheck.cxx_inline_reach"
    ]
    reached = reach.get("value", reach)["reached"]
    if control == "unreferenced":
        assert "lib::detail::ops::apply" not in reached
    else:
        assert reached["lib::detail::ops::apply"] == "lib::box::run"


@pytest.mark.parametrize("control", sorted(_SIBLING_CONTROLS))
def test_a_sibling_of_a_reached_export_is_not_admitted(
    tmp_path: Path, control: str
) -> None:
    """Only the declaration the compiler selected joins the contract.

    Oracle: the consumer of the public body, built against v1, still runs
    against v2, where the sibling changed, so the sibling is no dependency
    of the body. Both frontends must preserve that control."""
    _need("g++", "clang++")
    header, impl, consumer, called, sibling = _SIBLING_CONTROLS[control]
    sides = _build(tmp_path, header, impl)
    old, new = sides["v1"], sides["v2"]
    (old / "app.cpp").write_text('#include "lib.hpp"\n' + consumer + "\n")
    subprocess.run(
        ["g++", "-std=c++17", "-o", str(old / "app"), str(old / "app.cpp"),
         f"-I{old}", f"-L{old}", "-llib"],
        check=True,
        capture_output=True,
    )  # fmt: skip
    for side in (old, new):
        run = subprocess.run(
            [str(old / "app")],
            env={"LD_LIBRARY_PATH": str(side)},
            capture_output=True,
            text=True,
        )
        assert run.returncode == 0, run.stderr
    admitted = inline_reached_exports(load_snapshot(_dump(old, "clang")))
    assert called in admitted
    assert sibling not in admitted
    assert _compare_live(sides, "clang", tmp_path / "clang.json") == _compare_live(
        sides, "castxml", tmp_path / "castxml.json"
    )


def _gating(report: dict) -> set[tuple[str, str]]:
    return {
        (c["kind"], c.get("symbol") or "")
        for c in report["changes"]
        if c.get("gate_contribution") == 4
    }


def _compare_snapshots(old: Path, new: Path, report: Path, *extra: str) -> int:
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={report}", *extra]
    )
    assert result.exit_code in (0, 1, 2, 4), result.output[-2000:]
    return result.exit_code


#: Ablation mode -> the scope note a run that reads cleaner must state.
_ABLATION_NOTES = {
    "missing": "inline-reach-not-collected",
    "partial": "inline-reach-partial",
}


def _ablate_inline_reach(snapshot: Path, dest: Path, mode: str) -> Path:
    """*snapshot* with its inline-reach fact removed (``missing``) or
    replaced by a partial collection that resolved nothing (``partial``)."""
    doc = json.loads(snapshot.read_text())
    extensions = doc["sections"]["declarations"]["extensions"]
    if mode == "missing":
        extensions.pop("abicheck.cxx_inline_reach")
    else:
        extensions["abicheck.cxx_inline_reach"] = {
            "reached": {},
            "symbols": {},
            "unresolved": ["detail::ops<T>::apply"],
        }
    dest.write_text(json.dumps(doc))
    return dest


@pytest.mark.parametrize("mode", sorted(_ABLATION_NOTES))
@pytest.mark.parametrize("ablated", ["old", "new", "both"])
@pytest.mark.parametrize(
    "shape", ["dependent_member_of_internal_template", _CORPUS_SHAPE]
)
def test_removing_inline_reach_from_a_side_never_adds_a_break(
    tmp_path: Path, shape: str, ablated: str, mode: str
) -> None:
    """F1 on a real pair: with the fact missing or partial on one side (or
    both), every gating finding is one the full-evidence run also gates, and
    a run that reads cleaner than the full one states the evidence gap."""
    _need("g++", "clang++")
    sides, _ = _shape(shape, tmp_path)
    old, new = (_dump(sides[s], "clang") for s in ("v1", "v2"))
    full_report = tmp_path / "full.json"
    full_exit = _compare_snapshots(old, new, full_report)
    assert full_exit == 4
    if ablated in ("old", "both"):
        old = _ablate_inline_reach(old, tmp_path / "old-ablated.json", mode)
    if ablated in ("new", "both"):
        new = _ablate_inline_reach(new, tmp_path / "new-ablated.json", mode)
    report = tmp_path / "ablated.json"
    exit_code = _compare_snapshots(old, new, report)
    full, doc = json.loads(full_report.read_text()), json.loads(report.read_text())
    assert _gating(doc) <= _gating(full)
    if exit_code < full_exit:
        assert _ABLATION_NOTES[mode] in doc["surface_scope"]["notes"]
        assert doc["surface_scope"]["confidence"] == "reduced"


def test_a_broad_namespace_suppression_does_not_hide_a_reached_export_break(
    tmp_path: Path,
) -> None:
    """A reached export is public itself (``direct_public_symbol``): a
    broad ``detail`` namespace rule, which defaults to unreachable-only, must
    not hide its break."""
    _need("g++", "clang++")
    header, impl, _ = _SHAPES["dependent_member_of_internal_template"]
    sides = _build(tmp_path, header, impl)
    old, new = (_dump(sides[s], "clang") for s in ("v1", "v2"))
    rules = tmp_path / "suppress.yaml"
    rules.write_text(
        "version: 1\nsuppressions:\n"
        '  - namespace: "lib::detail::**"\n'
        '    reason: "internal implementation"\n'
    )
    report = tmp_path / "suppressed.json"
    assert _compare_snapshots(old, new, report, "--suppress", str(rules)) == 4
    doc = json.loads(report.read_text())
    reached = [
        c
        for c in doc["changes"]
        if c.get("gate_contribution") == 4 and "detail" in (c.get("symbol") or "")
    ]
    assert reached
    assert all(c.get("reachability_kind") == "direct_public_symbol" for c in reached)


#: Reference forms a public body can bind a library export through, each
#: called from a consumer: a declaration-valued template argument, a
#: resolved overload, a variable-template specialization, argument-dependent
#: lookup beside an ordinary candidate, a dependent operator, a member of an
#: internal class template.
_FORMS_HEADER = """
namespace lib { namespace detail {
int helper();
int f(int); int f(double);
template <class T> extern int var;
struct Tag {};
int dispatch(Tag, int);
struct X { int operator+(int) const; };
int operator+(int, X);
template <class T> struct ops { static int apply(T); };
}
int dispatch(int, int);
template <auto F> inline int call() { return F(); }
inline int a() { return call<&detail::helper>(); }
inline int b() { return detail::f(1); }
inline int c() { return detail::var<int>; }
template <class T> int d(T x) { return dispatch(detail::Tag{}, x); }
template <class T> int e(T v) { return v + detail::X{}; }
template <class T> struct box { T v; int run() const { return detail::ops<T>::apply(v); } };
}
"""
_FORMS_CONSUMER = (
    "int main() { return lib::a() + lib::b() + lib::c() + lib::d(1) + lib::e(1)"
    " + lib::box<int>{1}.run(); }"
)


def test_the_fact_covers_every_internal_export_a_consumer_object_binds(
    tmp_path: Path,
) -> None:
    """Oracle: the undefined symbols of a consumer object compiled against
    the header, which name exactly the exports the public bodies bind. Each
    must be admitted by the fact; the uncalled ``f(double)`` and the
    right-hand operand's member ``X::operator+`` must not be."""
    _need("clang++", "nm")
    from abicheck.policy.inline_reach_exports import _export_family

    header = tmp_path / "lib.hpp"
    header.write_text(_FORMS_HEADER)
    (tmp_path / "app.cpp").write_text('#include "lib.hpp"\n' + _FORMS_CONSUMER)
    obj = tmp_path / "app.o"
    subprocess.run(
        ["clang++", "-std=c++20", "-c", "-o", str(obj), str(tmp_path / "app.cpp")],
        check=True,
        capture_output=True,
    )
    bound = {
        s
        for s in subprocess.run(
            ["nm", "--undefined-only", "--format=just-symbols", str(obj)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
        if s.startswith("_ZN3lib6detail") or s.startswith("_ZNK3lib6detail")
    }
    assert len(bound) == 6, bound
    ast = subprocess.run(
        ["clang++", "-std=c++20", "-fsyntax-only", "-Xclang", "-ast-dump=json",
         "-x", "c++-header", str(header)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout  # fmt: skip
    reach = collect_inline_reach(
        json.loads(ast), lambda f: f == str(header), lambda f: False
    )

    def admitted(symbol: str) -> bool:
        family = _export_family(symbol)
        return symbol in reach.symbols or (
            family is not None and family[0] in reach.reached
        )

    assert {s for s in bound if not admitted(s)} == set()
    assert not admitted("_ZN3lib6detail1fEd")
    assert not admitted("_ZNK3lib6detail1XplEi")
