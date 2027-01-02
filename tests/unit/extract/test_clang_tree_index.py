# SPDX-License-Identifier: Apache-2.0
"""The shared index of a clang AST answers what a plain recursive walk would."""

from __future__ import annotations

import gc
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from weakref import ref

import pytest
from hypothesis import given, strategies as st

from abicheck.buildsource.header_graph_ast_projection import project_header_graph_ast
from abicheck.buildsource.header_graph_ast_stream import project_header_graph_ast_file
from abicheck.dump_manifest import TranslationUnit
from abicheck.dumper_clang import _ClangAstParser
from abicheck.extract.headers.castxml.clang_semantics_join import clang_noexcept_map
from abicheck.extract.headers.clang.ast_inner import MalformedClangAstError
from abicheck.extract.headers.clang.concept_constraints import (
    concept_constraint_entries,
)
from abicheck.extract.headers.clang.deduction_guides import deduction_guide_entries
from abicheck.extract.headers.clang.friend_template_grants import (
    record_friend_template_grants,
)
from abicheck.extract.headers.clang.source_names import source_name_entries
from abicheck.extract.headers.clang.template_decl_walk import class_template_decls
from abicheck.extract.headers.clang.tree_index import (
    TreeIndex,
    shared_tree_index,
    tree_index_scope,
)
from abicheck.extract.headers.clang.var_alignment import clang_variable_alignment_map
from abicheck.extract.headers.manifest import run_tu_fragment
from abicheck.extract.headers.using_enum import enum_using_rows
from abicheck.model.execution_cache import REFERENCE_MODE_ENV_VAR

KINDS = ("A", "B", "C", "D")


def _read(node: dict[str, Any], current: str) -> str:
    return node.get("file") or current


_leaves = st.fixed_dictionaries(
    {"kind": st.sampled_from(KINDS)},
    optional={"file": st.sampled_from(["", "x.h", "y.h"]), "inner": st.none()},
)
_trees = st.recursive(
    _leaves,
    lambda below: st.fixed_dictionaries(
        {
            "kind": st.sampled_from(KINDS),
            "inner": st.lists(below | st.sampled_from([None, 3, "text"]), max_size=5),
        },
        optional={"file": st.sampled_from(["", "x.h", "y.h"])},
    ),
    max_leaves=40,
)


def _walk(
    node: dict[str, Any], above: tuple[dict[str, Any], ...], state: list[str]
) -> Iterator[tuple[dict[str, Any], tuple[dict[str, Any], ...], str]]:
    """``(node, ancestors, file in effect)`` by the definition: recursion that
    carries the last file stated."""
    state[0] = node.get("file") or state[0]
    yield node, above, state[0]
    for child in node.get("inner") or ():
        if isinstance(child, dict):
            yield from _walk(child, (*above, node), state)


@given(_trees, st.frozensets(st.sampled_from(KINDS)), st.sampled_from(["", "before.h"]))
def test_index_answers_as_a_recursive_walk(
    root: dict[str, Any], kinds: frozenset[str], before: str
) -> None:
    index = TreeIndex(root, {_read: before})
    state = [before]
    walked = list(_walk(root, (), state))

    assert [id(n) for n in index.nodes] == [id(n) for n, _, _ in walked]
    assert index.positions(kinds) == [
        i for i, (n, _, _) in enumerate(walked) if n["kind"] in kinds
    ]
    for position, (_, above, _) in enumerate(walked):
        assert [id(n) for n in index.ancestors(position)] == [id(n) for n in above]
    # Asked in any order: an answer already given must not change a later one.
    for position in [*range(0, len(walked), 2), *reversed(range(len(walked)))]:
        assert index.file_at(position, _read) == walked[position][2]
    assert index.files_after([_read]) == {_read: state[0]}

    wanted = {
        id(n)
        for node, above, _ in walked
        if node["kind"] in kinds
        for n in (*above, node)
    }
    paths = index.paths(kinds)
    for position, node in enumerate(index.nodes):
        assert [id(index.nodes[c]) for c in paths.children(position)] == [
            id(c)
            for c in node.get("inner") or ()
            if isinstance(c, dict) and id(c) in wanted
        ]


@pytest.mark.parametrize("inner", ["text", {}, 7])
def test_malformed_children_are_refused(inner: object) -> None:
    with pytest.raises(MalformedClangAstError):
        TreeIndex({"kind": "A", "inner": [{"kind": "B", "inner": inner}]})


def test_one_index_per_tree_only_inside_a_scope() -> None:
    root = {"kind": "A"}
    assert shared_tree_index(root) is not shared_tree_index(root)
    with tree_index_scope():
        outer = shared_tree_index(root)
        with tree_index_scope():
            assert shared_tree_index(root) is outer
        with tree_index_scope(own=True):
            assert shared_tree_index(root) is not outer
        assert shared_tree_index(root) is outer


def test_the_projection_indexes_a_tree_once(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[int] = []
    build = TreeIndex.__init__

    def counted(self: TreeIndex, root: dict[str, Any], *rest: Any) -> None:
        built.append(id(root))
        build(self, root, *rest)

    monkeypatch.setattr(TreeIndex, "__init__", counted)
    root = _tree({"kind": "CompoundStmt", "inner": []})
    with tree_index_scope(own=True):
        clang_noexcept_map(root)
        concept_constraint_entries(root)
        project_header_graph_ast(root)
    assert built == [id(root)]


class _Body(dict[str, Any]):
    """A node that can be watched."""


_SPECIALIZATION = {
    "kind": "ClassTemplateSpecializationDecl",
    "id": "s",
    "name": "T",
    "completeDefinition": True,
    "tagUsed": "class",
    "inner": [
        {"kind": "TemplateArgument", "type": {"qualType": "int"}},
        {"kind": "FieldDecl", "name": "m", "type": {"qualType": "int"}},
    ],
}


def _tree(body: dict[str, Any]) -> dict[str, Any]:
    function = {
        "kind": "FunctionDecl",
        "id": "f",
        "name": "f",
        "mangledName": "_Z1fv",
        "type": {"qualType": "void ()"},
        "loc": {"file": "a.h", "line": 1},
        "inner": [body],
    }
    record = {
        "kind": "CXXRecordDecl",
        "id": "r",
        "name": "R",
        "completeDefinition": True,
        "inner": [{"kind": "FieldDecl", "name": "m", "type": {"qualType": "int"}}],
    }
    template = {"kind": "ClassTemplateDecl", "id": "t", "name": "T", "inner": [record]}
    space = {"kind": "NamespaceDecl", "id": "n", "name": "n"}
    return {
        "kind": "TranslationUnitDecl",
        "id": "0",
        "inner": [
            {**space, "inner": [function, template, _SPECIALIZATION]},
            {**record, "id": "top", "tagUsed": "class", "inner": [body]},
            {"kind": "TypedefDecl", "id": "d", "name": "D", "inner": [body]},
        ],
    }


def _friend_grants(root: dict[str, Any]) -> object:
    return record_friend_template_grants(root, {"R"})


@pytest.mark.parametrize(
    "read",
    [
        clang_noexcept_map,
        concept_constraint_entries,
        deduction_guide_entries,
        class_template_decls,
        project_header_graph_ast,
        source_name_entries,
        clang_variable_alignment_map,
        enum_using_rows,
        _friend_grants,
    ],
    ids=lambda read: read.__name__,
)
def test_a_reader_leaves_no_cycle_around_the_tree(read: Any) -> None:
    """A tree of several GB must go with its last reference, not at the next
    full collection, which a projection runs with the collector off."""
    body = _Body(kind="CompoundStmt", inner=[])
    watched = ref(body)
    root = _tree(body)
    enabled = gc.isenabled()
    gc.disable()
    try:
        with tree_index_scope(own=True):
            result = read(root)
        del result, root, body
        assert watched() is None
    finally:
        if enabled:
            gc.enable()


@pytest.mark.parametrize("reference_mode", ["0", "1"])
def test_streaming_keeps_the_file_across_declarations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reference_mode: str
) -> None:
    """A declaration without a file is in the one the previous top-level
    declaration named, and the two projections agree on it."""
    monkeypatch.setenv(REFERENCE_MODE_ENV_VAR, reference_mode)
    first = _tree({"kind": "CompoundStmt", "inner": []})["inner"][0]
    second = {
        "kind": "FunctionDecl",
        "id": "g",
        "name": "g",
        "mangledName": "_Z1gv",
        "type": {"qualType": "void ()"},
        "loc": {"line": 9},
        "inner": [{"kind": "CompoundStmt", "inner": []}],
    }
    third = {
        "kind": "CXXRecordDecl",
        "id": "b",
        "name": "B",
        "tagUsed": "struct",
        "completeDefinition": True,
        "inner": [],
    }
    root = {
        "kind": "TranslationUnitDecl",
        "id": "0",
        "inner": [first, second, third],
    }
    stored = tmp_path / "ast.json"
    stored.write_text(json.dumps(root), encoding="utf-8")
    streamed = project_header_graph_ast_file(stored)
    assert streamed == project_header_graph_ast(root)
    assert streamed.type_files["B"] == "a.h"


@pytest.mark.parametrize("constraints_only", [False, True])
def test_the_native_clang_parse_builds_one_index(
    monkeypatch: pytest.MonkeyPatch, constraints_only: bool
) -> None:
    """The parser and every field read from it share the index of their tree."""
    root = _tree({"kind": "CompoundStmt", "inner": []})
    built: list[object] = []
    original = TreeIndex.__init__

    def counted(self: TreeIndex, tree: dict[str, Any], *rest: Any) -> None:
        built.append(tree)
        original(self, tree, *rest)

    monkeypatch.setattr(TreeIndex, "__init__", counted)

    def parser(*_: object, **__: object) -> _ClangAstParser:
        made = _ClangAstParser(root, set(), set())
        made._abicheck_ast_toolchain = {"producer": "clang"}  # type: ignore[attr-defined]
        return made

    fragment = run_tu_fragment(
        TranslationUnit(name="t", forced_includes=()),
        header_ast_parser=parser,
        backend="clang",
        compiler="c++",
        gcc_path=None,
        gcc_prefix=None,
        gcc_options=None,
        gcc_option_tokens=(),
        sysroot=None,
        nostdinc=False,
        lang=None,
        exported_dynamic=set(),
        exported_static=set(),
        public_header_paths=[],
        public_dir_paths=[],
        constraints_only=constraints_only,
    )
    assert fragment.ast_producer == "clang"
    assert len(built) == 1
    assert built[0] is root
