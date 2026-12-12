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
must report each as an ABI break (exit 4) on live and stored operands; the
castxml frontend, which sees no bodies, must either report the break or say
that inline-reach evidence was not collected, never a silent clean pass.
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

pytestmark = [pytest.mark.integration]

_PRELUDE = '#pragma once\n#define LIB_EXPORT __attribute__((visibility("default")))\n'

#: name -> (header, implementation, consumer). ``PARAM`` is ``int`` in v1 and
#: ``long`` in v2.
_SHAPES: dict[str, tuple[str, str, str]] = {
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


def _compare_live(sides: dict[str, Path], frontend: str, report: Path) -> int:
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


def _compare_stored(sides: dict[str, Path], frontend: str) -> int:
    old, new = (_dump(sides[s], frontend) for s in ("v1", "v2"))
    return CliRunner().invoke(main, ["compare", str(old), str(new)]).exit_code


@pytest.mark.parametrize("shape", _ALL_SHAPES)
def test_reached_internal_export_change_is_an_abi_break_on_clang(
    tmp_path: Path, shape: str
) -> None:
    _need("g++", "clang++")
    sides, consumer = _shape(shape, tmp_path)
    _assert_consumer_breaks(sides, consumer)
    assert _compare_live(sides, "clang", tmp_path / "live.json") == 4
    assert _compare_stored(sides, "clang") == 4


@pytest.mark.parametrize("shape", _ALL_SHAPES)
def test_castxml_reports_a_break_or_the_missing_inline_reach_evidence(
    tmp_path: Path, shape: str
) -> None:
    _need("g++", "castxml")
    sides, _ = _shape(shape, tmp_path)
    report = tmp_path / "castxml.json"
    code = _compare_live(sides, "castxml", report)
    doc = json.loads(report.read_text())
    if code != 4:
        assert "inline-reach-not-collected" in doc["surface_scope"]["notes"]
        assert doc["surface_scope"]["confidence"] == "reduced"
        assert any("inline-reach-not-collected" in w for w in doc["coverage_warnings"])
    snapshot = json.loads(_dump(sides["v1"], "castxml").read_text())
    assert "abicheck.cxx_inline_reach" not in json.dumps(snapshot["sections"])


@pytest.mark.parametrize("control", sorted(_CONTROLS))
def test_internal_export_outside_inline_reach_gains_no_abi_finding(
    tmp_path: Path, control: str
) -> None:
    _need("g++", "clang++")
    header, impl = _CONTROLS[control]
    sides = _build(tmp_path, header, impl)
    report = tmp_path / "control.json"
    assert _compare_live(sides, "clang", report) != 4
    doc = json.loads(report.read_text())
    gating = [c for c in doc["changes"] if c.get("gate_contribution") == 4]
    assert gating == []
    snapshot = json.loads(_dump(sides["v1"], "clang").read_text())
    reach = snapshot["sections"]["declarations"]["extensions"][
        "abicheck.cxx_inline_reach"
    ]
    reached = reach["value"]["reached"] if "value" in reach else reach["reached"]
    if control == "unreferenced":
        assert "lib::detail::ops::apply" not in reached
    else:
        assert reached["lib::detail::ops::apply"] == "lib::box::run"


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
