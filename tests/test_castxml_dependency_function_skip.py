"""The castxml parse skips functions dependency scoping drops, and only those.

Each dump runs twice through the real CLI: as shipped, and with the skip
forced off. The written snapshots must agree on everything but the header
graph's own record of dependency functions, and the skip must have fired.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.buildsource.graph_public_headers import public_decls
from abicheck.cli import main
from abicheck.extract.headers.castxml import dependency_skip
from abicheck.model.graph_facts import GraphEdge, GraphNode
from abicheck.model.source_graph import SourceGraphSummary
from abicheck.serialization import load_snapshot
from abicheck.tu_fragment import merged_skipped_functions

_API = """\
#include <map>
#include <stdlib.h>
#include <string>
#include <vector>
namespace mylib {
struct Item { int v; std::string tag; bool operator==(const Item&) const; };
struct Failure : std::exception { const char* what() const noexcept override; };
int count(const std::vector<Item>& xs);
inline bool empty(const std::vector<Item>& xs) { return xs.empty(); }
std::map<int, Item> index(const std::vector<Item>& xs);
}
extern "C" int mylib_plain(int);
"""
_SOURCE = """\
#include "api.hpp"
template class std::vector<int>;
namespace mylib {
bool Item::operator==(const Item& o) const { return v == o.v; }
const char* Failure::what() const noexcept { return "x"; }
int count(const std::vector<Item>& xs) { return (int)xs.size(); }
std::map<int, Item> index(const std::vector<Item>& xs) { return {}; }
}
extern "C" int mylib_plain(int x) { return x; }
"""


def _toolchain() -> None:
    if sys.platform != "linux":
        pytest.skip("ELF/libstdc++ fixture")
    for tool in ("castxml", "g++"):
        if shutil.which(tool) is None:
            pytest.skip(f"needs {tool}")


def _build(tmp_path: Path, *flags: str) -> tuple[Path, Path]:
    header = tmp_path / "api.hpp"
    header.write_text(_API, encoding="utf-8")
    (tmp_path / "lib.cpp").write_text(_SOURCE, encoding="utf-8")
    so = tmp_path / "libmylib.so"
    cmd = ["g++", "-std=c++17", "-shared", "-fPIC", *flags, "-o", str(so)]
    subprocess.run([*cmd, str(tmp_path / "lib.cpp")], check=True)
    return so, header


def _dump(tmp_path: Path, name: str, args: list[str], monkeypatch, *, skip: bool):
    out = tmp_path / f"{name}.json"
    fired: list[int] = []
    real = dependency_skip.active_dependency_predicate

    def predicate():
        found = real() if skip else None
        if found is not None:
            fired.append(1)
        return found

    with monkeypatch.context() as m:
        m.setenv("ABICHECK_PERSISTENT_CACHE", "0")
        m.setattr(dependency_skip, "active_dependency_predicate", predicate)
        result = CliRunner().invoke(main, ["dump", *args, "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert bool(fired) is (skip and "--include-system-declarations" not in args)
    text = re.sub(r'"created_at": "[^"]*"', '"created_at": ""', out.read_text())
    return out, json.loads(text)["sections"]


@pytest.mark.integration
@pytest.mark.parametrize("shape", ["binary", "debug", "header-only"])
def test_only_the_graph_forgets_dependency_functions(tmp_path, monkeypatch, shape):
    _toolchain()
    so, header = _build(tmp_path, *(["-g"] if shape == "debug" else []))
    args = ["-H", str(header)]
    if shape != "header-only":
        args = [str(so), *args]
    new_path, new = _dump(tmp_path, "new", args, monkeypatch, skip=True)
    old_path, old = _dump(tmp_path, "old", args, monkeypatch, skip=False)

    assert new.keys() == old.keys()
    differing = {k for k in new if new[k] != old[k]}
    if shape == "header-only":
        assert not differing
        return
    assert differing == {"graph"}, differing

    def graph(path: Path):
        snap = load_snapshot(path)
        own = {f.mangled for f in snap.declarations.functions}
        g = snap.surface_graph
        nodes = {n.id: n for n in g.nodes}
        return own, nodes, {(e.src, e.dst, e.kind) for e in g.edges}

    own, new_nodes, new_edges = graph(new_path)
    _, old_nodes, old_edges = graph(old_path)
    gone = old_nodes.keys() - new_nodes.keys()
    assert gone and new_nodes.keys() <= old_nodes.keys()
    assert {old_nodes[i].kind for i in gone} == {"source_decl"}
    assert not {i.removeprefix("decl://") for i in gone} & own
    # A dependency function the library calls keeps its name and its header.
    # Castxml gives some members no linker name, and the full parse drops some
    # implicit ones: an edge's own spelling stands in on that side only.
    labels = [(i, {new_nodes[i].label, old_nodes[i].label}) for i in new_nodes]
    odd = [(i, two) for i, two in labels if len(two) == 2]
    assert not [i for i, two in odd if i.removeprefix("decl://") not in two]
    empty = [n for i, n in new_nodes.items() if re.search(r"vector.*5emptyEv$", i)]
    assert "empty" in {n.label for n in empty}
    called = {d for _, d, kind in new_edges if kind == "DECL_CALLS_DECL"}
    assert called & {d for s, d, _ in new_edges if "/c++/" in s}
    assert new_edges <= old_edges
    lost = old_edges - new_edges
    assert {kind for _, _, kind in lost} == {"SOURCE_DECLARES"}
    assert all(re.search(r"/(usr|castxml)/", src) for src, _, _ in lost)


@pytest.mark.integration
def test_a_snapshot_from_before_the_skip_compares_clean(tmp_path, monkeypatch):
    _toolchain()
    so, header = _build(tmp_path)
    args = [str(so), "-H", str(header)]
    new_path, _ = _dump(tmp_path, "new", args, monkeypatch, skip=True)
    old_path, _ = _dump(tmp_path, "old", args, monkeypatch, skip=False)

    def kinds(old: Path, new: Path) -> list[str]:
        out = tmp_path / "report.json"
        result = CliRunner().invoke(
            main, ["compare", str(old), str(new), "-o", f"json={out}"]
        )
        assert result.exit_code == 0, result.output
        report = json.loads(out.read_text(encoding="utf-8"))
        return sorted(f"{c['kind']} {c['symbol']}" for c in report["changes"])

    clean = kinds(old_path, old_path)
    assert kinds(old_path, new_path) == clean
    assert kinds(new_path, old_path) == clean


@pytest.mark.integration
def test_a_full_dump_builds_every_dependency_function(tmp_path, monkeypatch):
    _toolchain()
    so, header = _build(tmp_path)
    args = [str(so), "-H", str(header), "--include-system-declarations"]
    path, _ = _dump(tmp_path, "full", args, monkeypatch, skip=True)
    functions = load_snapshot(path).declarations.functions
    assert any("/c++/" in (f.source_header or "") for f in functions)


def test_translation_units_pool_what_they_skipped():
    a = {"/usr/include/a.h": {"_Z1fv": "f", "_Z1gv": "g"}}
    b = {"/usr/include/a.h": {"_Z1gv": "g", "_Z1hv": "h"}, "/usr/include/b.h": {}}
    assert merged_skipped_functions([a, None, b]) == {
        "/usr/include/a.h": {"_Z1fv": "f", "_Z1gv": "g", "_Z1hv": "h"},
        "/usr/include/b.h": {},
    }
    assert merged_skipped_functions([None, {}]) is None


@pytest.mark.parametrize("origin", ["public_header", "private_header", "system_header"])
def test_a_toolchain_header_makes_no_declaration_public(origin):
    graph = SourceGraphSummary()
    header = GraphNode(id="header://h", kind="header", attrs={"visibility": origin})
    graph.add_node(header)
    graph.add_node(GraphNode(id="decl://f", kind="source_decl"))
    graph.add_edge(GraphEdge(src="header://h", dst="decl://f", kind="SOURCE_DECLARES"))
    assert public_decls(graph) == (set() if origin == "system_header" else {"decl://f"})
