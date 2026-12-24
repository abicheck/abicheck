# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""When a second definition of a symbol, or an unkept manifest promise, is a finding.

The libraries are compiled, and every case goes through ``abicheck compare``:
over two directories, or over one with ``--no-baseline``. The rule each table
checks: only what a consumer could really bind to twice is a duplicate, a
comparison reports only what the release adds, and nothing the old release
lacked is called removed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from tests._real_builds import Tree, require

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
]

DUPLICATE = "bundle_duplicate_provider"
UNSATISFIED = "bundle_manifest_entry_unsatisfied"
REMOVED = "bundle_manifest_instantiation_removed"

_OWN = "int {0}_own(void) {{ return 1; }}\n"
_G = "int g(void) { return 1; }\n"
_WEAK_G = "__attribute__((weak)) " + _G
_HIDDEN_G = '__attribute__((visibility("hidden"))) ' + _G


def _tree(
    a: str,
    b: str,
    *,
    soname_b: str | None = "libb.so.1",
    name_b: str = "libb.so",
    map_a: str = "",
    map_b: str = "",
    lang: str = "c",
) -> Tree:
    """``liba.so`` and a second library, each with one export of its own."""

    def build(name: str, out: str, soname: str | None, version: str) -> str:
        flags = f" -Wl,-soname,{soname}" if soname else ""
        flags += f" -Wl,--version-script=src/{name}.map" if version else ""
        compiler = "gcc" if lang == "c" else "g++"
        return f"{compiler} -g -shared -fPIC{flags} src/{name}.{lang} -o {out}"

    return Tree(
        {
            f"src/a.{lang}": _OWN.format("a") + a,
            f"src/b.{lang}": _OWN.format("b") + b,
            "src/a.map": map_a,
            "src/b.map": map_b,
        },
        (
            build("a", "liba.so", "liba.so.1", map_a),
            build("b", name_b, soname_b, map_b),
            "rm -r src",
        ),
    )


def _invoke(args: list[str]) -> tuple[int, dict[str, Any]]:
    result = CliRunner().invoke(main, ["compare", *args, "-o", "json=-"])
    assert result.stdout, result.output
    return result.exit_code, json.loads(result.stdout)


def _compare(old: Tree, new: Tree, tmp: Path, *args: str) -> list[dict[str, Any]]:
    for name, tree in (("old", old), ("new", new)):
        (tmp / name).mkdir()
        tree.build(tmp / name)
    _, report = _invoke([str(tmp / "old"), str(tmp / "new"), *args])
    return list(report["bundle_findings"])


def _audit(tree: Tree, tmp: Path, *args: str) -> tuple[int, dict[str, Any]]:
    root = tmp / "release"
    root.mkdir()
    tree.build(root)
    return _invoke(["--no-baseline", str(root), *args])


def _pick(rows: list[dict[str, Any]], kind: str) -> list[str]:
    return [row["symbol"] for row in rows if row["kind"] == kind]


_ONE = _tree(_G, "")
_VERSIONED = "{0} {{ global: g; {0}_own; local: *; }};\n"
_INLINE = (
    "struct S { virtual ~S() {} int get() { static int n; return ++n; } };\n"
    "inline int twice(int x) { return 2 * x; }\n"
    "template <class T> T same(T x) { return x; }\n"
    'extern "C" int use_{0}(S *s) { return s->get() + twice(1) + same(2); }\n'
)

#: Sets in which no consumer can bind to two definitions.
UNAMBIGUOUS = {
    "weak copy": _tree(_G, _WEAK_G),
    "both weak": _tree(_WEAK_G, _WEAK_G),
    "hidden copy": _tree(_G, _HIDDEN_G),
    "static copy": _tree(_G, "static " + _G + "int k(void) { return g(); }\n"),
    "inline C++ code": _tree(
        _INLINE.replace("{0}", "a"), _INLINE.replace("{0}", "b"), lang="cpp"
    ),
    "different version nodes": _tree(
        _G, _G, map_a=_VERSIONED.format("a"), map_b=_VERSIONED.format("b")
    ),
    "old version alias": _tree(
        _G,
        '__asm__(".symver g_old, g@b_0");\nint g_old(void) { return 0; }\n',
        map_b="b_0 { global: g; b_own; local: *; };\n",
    ),
    "same library, second name": _tree(
        _G, _G, soname_b="liba.so.1", name_b="libcopy.so"
    ),
    "same library, next major": _tree(
        _G, _G, soname_b="liba.so.2", name_b="libanext.so"
    ),
    "dlopen module": _tree(_G, _G, soname_b=None, name_b="plugin.so"),
    "replaced allocator": _tree(
        "void *malloc(unsigned long n) { return (void *)n; }\n",
        "void *malloc(unsigned long n) { return (void *)n; }\n",
    ),
}

#: Sets in which a consumer can.
AMBIGUOUS = {
    "function": _tree(_G, _G),
    "variable": _tree("int g = 1;\n", "int g = 2;\n"),
    "one side unversioned": _tree(_G, _G, map_b=_VERSIONED.format("b")),
    "same version node": _tree(
        _G,
        _G,
        map_a="V { global: g; a_own; local: *; };\n",
        map_b="V { global: g; b_own; local: *; };\n",
    ),
}


@pytest.mark.parametrize("name", UNAMBIGUOUS)
def test_no_duplicate_without_a_choice(name: str, tmp_path: Path) -> None:
    require("gcc", "g++")
    tree = UNAMBIGUOUS[name]
    assert not _pick(_compare(_ONE, tree, tmp_path), DUPLICATE)
    _, report = _audit(tree, tmp_path)
    assert report["set_findings"] == []


@pytest.mark.parametrize("name", AMBIGUOUS)
def test_a_real_choice_is_a_duplicate(name: str, tmp_path: Path) -> None:
    require("gcc")
    tree = AMBIGUOUS[name]
    rows = _compare(_ONE, tree, tmp_path)
    assert _pick(rows, DUPLICATE) == ["g"]
    code, report = _audit(tree, tmp_path)
    assert code == 0
    assert [(r["kind"], r["libraries"]) for r in report["set_findings"]] == [
        (DUPLICATE, ["liba.so", "libb.so"])
    ]


@pytest.mark.parametrize("name", AMBIGUOUS)
def test_a_comparison_does_not_report_a_standing_duplicate(
    name: str, tmp_path: Path
) -> None:
    require("gcc")
    tree = AMBIGUOUS[name]
    assert not _pick(_compare(tree, tree, tmp_path), DUPLICATE)


def test_a_weak_copy_that_becomes_strong_is_a_new_duplicate(tmp_path: Path) -> None:
    require("gcc")
    rows = _compare(_tree(_G, _WEAK_G), _tree(_G, _G), tmp_path)
    assert _pick(rows, DUPLICATE) == ["g"]


def test_a_moved_symbol_is_not_a_duplicate(tmp_path: Path) -> None:
    require("gcc")
    rows = _compare(_ONE, _tree("", _G), tmp_path)
    assert _pick(rows, "bundle_provider_changed") == ["g"]
    assert not _pick(rows, DUPLICATE)


_NOTHING = _tree("", "")
_PINNED = "version: 1\nprovides:\n  - symbol: g\n    library: liba.so\n    optional_provider: false\n"

#: old release, new release, the expected kind for the promise "g is in liba.so".
PROMISES = {
    "never kept": (_NOTHING, _NOTHING, UNSATISFIED),
    "dropped": (_ONE, _NOTHING, REMOVED),
    "moved away": (_ONE, _tree("", _G), REMOVED),
    "always elsewhere": (_tree("", _G), _tree("", _G), UNSATISFIED),
    "was elsewhere, then dropped": (_tree("", _G), _NOTHING, REMOVED),
    "appears elsewhere": (_NOTHING, _tree("", _G), UNSATISFIED),
    "kept": (_ONE, _ONE, None),
    "newly kept": (_NOTHING, _ONE, None),
}


@pytest.mark.parametrize("name", PROMISES)
def test_an_unkept_promise_is_a_removal_only_if_it_was_kept(
    name: str, tmp_path: Path
) -> None:
    require("gcc")
    old, new, kind = PROMISES[name]
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(_PINNED)
    rows = _compare(old, new, tmp_path, "--instantiation-manifest", str(manifest))
    seen = {r["kind"] for r in rows} & {UNSATISFIED, REMOVED}
    assert seen == ({kind} if kind else set())
    _, report = _audit(new, tmp_path, "--instantiation-manifest", str(manifest))
    audited = _pick(report["set_findings"], UNSATISFIED)
    assert audited == (["g"] if kind else [])


def test_the_audit_gate_covers_a_promoted_promise(tmp_path: Path) -> None:
    require("gcc")
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text(_PINNED)
    policy = tmp_path / "policy.yaml"
    policy.write_text(f"base_policy: strict_abi\noverrides:\n  {UNSATISFIED}: break\n")
    code, report = _audit(
        _NOTHING,
        tmp_path,
        *("--instantiation-manifest", str(manifest), "--policy", str(policy)),
        *("--severity-preset", "default"),
    )
    assert report["set_findings"][0]["verdict"] == "BREAKING"
    assert (code, report["exit_axes"]["audit_gate"]) == (3, 3)


def test_an_unselected_library_leaves_the_promise_open(tmp_path: Path) -> None:
    """``libb.so`` was not audited and may export it, so nothing is claimed."""
    require("gcc")
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("version: 1\nprovides:\n  - symbol: g\n")
    _, report = _audit(
        _tree("", _G),
        tmp_path,
        *("--instantiation-manifest", str(manifest), "--select", "liba.so"),
    )
    assert report["set_findings"] == []
    assert any("withheld" in w for w in report["warnings"])


def test_markdown_and_oneline_show_the_set_findings(tmp_path: Path) -> None:
    require("gcc")
    AMBIGUOUS["function"].build(tmp_path)
    run = CliRunner().invoke(main, ["compare", "--no-baseline", str(tmp_path)])
    assert "## Across the libraries" in run.output
    assert f"**{DUPLICATE}**" in run.output
    line = CliRunner().invoke(
        main, ["compare", "--no-baseline", str(tmp_path), "-o", "oneline=-"]
    )
    assert "1 candidate-side finding," in line.output


def test_an_unreadable_manifest_stops_the_audit(tmp_path: Path) -> None:
    require("gcc")
    release = tmp_path / "release"
    release.mkdir()
    _ONE.build(release)
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("provides: 3\n")
    args = ["compare", "--no-baseline", "--instantiation-manifest", str(manifest)]
    for extra in ([], ["--dry-run"]):
        run = CliRunner().invoke(main, [*args, *extra, str(release)])
        assert run.exit_code == 1, run.output
        assert "Failed to load manifest" in run.output
    one = CliRunner().invoke(main, [*args, str(release / "liba.so")])
    assert one.exit_code == 64, one.output
