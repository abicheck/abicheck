# SPDX-License-Identifier: Apache-2.0
"""F3: distinct specializations can take the same place in a public signature."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.graph_reconcile import reconcile_added_removed
from abicheck.buildsource.graph_reconcile_outcome import (
    OUTCOME_COORDINATES_ONLY,
    OUTCOME_RENAMED,
)
from abicheck.buildsource.source_graph import GraphEdge, GraphNode, SourceGraphSummary
from tests._abicheck_subprocess import abicheck_command, abicheck_env


def _field(name: str) -> tuple[GraphNode, SourceGraphSummary]:
    container = GraphNode(id="type://S", kind="record_type", label="S")
    child = GraphNode(id=f"type://{name}", kind="record_type", label=name)
    graph = SourceGraphSummary()
    graph.add_node(container)
    graph.add_node(child)
    graph.add_edge(
        GraphEdge(src=container.id, dst=child.id, kind="TYPE_HAS_FIELD_TYPE")
    )
    return child, graph.finalize()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Box<int>", "Box<long>"),
        ("a::Box<double>", "a::Box<float>"),
        ("Array<char, 4>", "Array<char, 8>"),
        ('Tag<"lambda:foo.h:1:2">', 'Tag<"lambda:foo.h:9:9">'),
        ("ns::Box<Pair<X, Y>>", "ns::Box<Pair<X, Z> >"),
    ],
)
def test_same_field_cannot_establish_a_specialization_rename(
    before: str, after: str
) -> None:
    for left, right in ((before, after), (after, before)):
        old, g1 = _field(left)
        new, g2 = _field(right)
        result = reconcile_added_removed([old], [new], g1, g2)
        assert result.reconciled == []
        assert result.true_removed == [old]
        assert result.true_added == [new]


def test_primary_template_rename_is_preserved() -> None:
    old, g1 = _field("n::Old<int>")
    new, g2 = _field("n::New<int>")
    result = reconcile_added_removed([old], [new], g1, g2)
    assert [p.outcome for p in result.reconciled] == [OUTCOME_RENAMED]


def test_line_shift_in_a_lambda_argument_preserves_the_specialization() -> None:
    old, g1 = _field("Box<(lambda at api.h:10:7)>")
    new, g2 = _field("Box<(lambda at api.h:12:7)>")
    result = reconcile_added_removed([old], [new], g1, g2)
    assert [p.outcome for p in result.reconciled] == [OUTCOME_COORDINATES_ONLY]


@pytest.mark.integration
@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="ELF stripped libraries"
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_changed_template_arguments_keep_their_binary_breaks(
    tmp_path: Path, backend: str
) -> None:
    if not shutil.which("g++") or not shutil.which(backend):
        pytest.skip(f"needs g++ and {backend}")
    libs = []
    headers = []
    for version, argument, name in (("old", "int", "Old"), ("new", "long", "New")):
        root = tmp_path / version
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(
            "template<class T> struct Data { T x; };\n"
            "template<class T> struct Box { T x; };\n"
            f"template<class T> struct {name} {{ T x; }};\n"
            f'extern "C" int take(Data<{argument}>);\n'
            f"Box<{argument}> get();\n{name}<int> another();\n",
            encoding="utf-8",
        )
        source = (
            '#include "api.hpp"\n'
            f'extern "C" int take(Data<{argument}> d) {{ return d.x; }}\n'
            f"Box<{argument}> get() {{ return {{1}}; }}\n"
            f"{name}<int> another() {{ return {{2}}; }}\n"
        )
        library = root / "libapi.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O2",
                "-g0",
                "-s",
                "-fPIC",
                "-shared",
                "-x",
                "c++",
                "-",
                "-o",
                library,
            ],
            cwd=root,
            input=source,
            text=True,
            check=True,
            timeout=60,
        )
        libs.append(library)
        headers.extend(["-H", f"{version}={header}"])
    report = tmp_path / "compare.json"
    cli = subprocess.run(
        abicheck_command("compare", *libs, *headers, "-o", f"json={report}"),
        env=abicheck_env({"ABICHECK_AST_FRONTEND": backend}),
        capture_output=True,
        text=True,
        timeout=150,
    )
    assert cli.returncode == 4, cli.stderr
    result = json.loads(report.read_text(encoding="utf-8"))
    assert result["verdict"] == "BREAKING"
    changes = {(f["kind"], f["symbol"]) for f in result["changes"]}
    assert ("template_param_type_changed", "take") in changes
    assert ("template_return_type_changed", "_Z3getv") in changes
    assert {s for k, s in changes if k == "declaration_renamed"} == {"New<int>"}
