# SPDX-License-Identifier: Apache-2.0
"""Native CastXML source facts survive a snapshot and reach comparison."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.callback_graph import augment_graph_with_callback_invocations
from abicheck.buildsource.source_extractors.castxml_evidence import source_edges
from abicheck.buildsource.source_graph_build_source_abi import fold_source_edges
from abicheck.checker import compare
from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
from abicheck.dumper import dump
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.probe import castxml_source_options
from abicheck.extract.headers.castxml.source_contracts import (
    SOURCE_CONTRACTS,
    mark_source_contracts,
)
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.graph_facts import GraphNode
from abicheck.model.source_graph import SourceGraphSummary
from abicheck.serialization import load_snapshot
from abicheck.storage.castxml_xml import parse_castxml_text
from abicheck.storage.snapshot_codec import save_snapshot


def test_saved_native_facts_are_used_and_missing_is_unknown(tmp_path: Path) -> None:
    shared = {
        "constraint castxml:written-constraints": "1",
        "explicit Factory<T>::Factory(T)": "explicit(sizeof(T) > 1)",
        "receiver Object::access(int)": "",
        "specialization value<int>": '["value", 2]',
        "selected pattern value<int*>": "value",
        "module member facade::Widget": "exported",
    }
    modified = {
        **shared,
        "explicit Factory<T>::Factory(T)": "explicit(sizeof(T) > 2)",
        "receiver Object::access(int)": "const Object &",
        "specialization value<int>": '["value", 3]',
        "selected pattern value<int*>": "value<T*>",
        "module member facade::Widget": "module-local",
    }
    snapshots = []
    for tag, table in (("before", shared), ("after", modified), ("legacy", None)):
        path = tmp_path / f"{tag}.json"
        save_snapshot(
            AbiSnapshot(
                library="libapi.so",
                version=tag,
                from_headers=True,
                castxml_source_contracts=table,
            ),
            path,
        )
        restored = load_snapshot(path)
        assert restored.castxml_source_contracts == table
        snapshots.append(restored)
    before, after, legacy = snapshots
    changes = diff_castxml_source_contracts(before, after)
    assert {change.kind for change in changes} == {
        ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.CONSTANT_CHANGED,
        ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED,
        ChangeKind.MODULE_DECLARATION_VISIBILITY_CHANGED,
    }
    assert diff_castxml_source_contracts(legacy, after) == []
    assert diff_castxml_source_contracts(after, legacy) == []


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="uses an ELF fixture")
def test_native_compare_public_specializations_and_template_explicit(
    tmp_path: Path,
) -> None:
    castxml, clang = shutil.which("castxml"), shutil.which("clang++")
    if (
        not castxml
        or not clang
        or SOURCE_CONTRACTS not in castxml_source_options(castxml)
    ):
        pytest.skip("requires CastXML source contract support and Clang")
    header = tmp_path / "public.hpp"
    source = tmp_path / "library.cpp"
    library = tmp_path / "libapi.so"
    source.write_text('extern "C" int entry() { return 0; }\n')
    subprocess.run(
        [clang, "-shared", "-fPIC", "-g", str(source), "-o", str(library)], check=True
    )

    def capture(width: int, condition: int, pattern: str) -> AbiSnapshot:
        header.write_text(
            f"""template<class T> constexpr int width = 12;
template<class T> constexpr int width<{pattern}> = 12;
template<> constexpr int width<long> = {width};
constexpr int selected = width<int*>;
template<class T> constexpr T typed = T({width});
template<class T> struct Box {{ explicit(sizeof(T) > {condition}) Box(T); }};
"""
        )
        snapshot = dump(
            library,
            [header],
            compiler=clang,
            lang="c++",
            header_backend="castxml",
            gcc_option_tokens=("-std=c++20",),
            version=str(width),
        )
        path = tmp_path / f"{width}.json"
        save_snapshot(snapshot, path)
        return load_snapshot(path)

    before, after = capture(7, 2, "T*"), capture(9, 3, "const T*")
    changes = compare(before, after).changes
    assert {(change.kind, change.symbol) for change in changes} >= {
        (ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED, "width<int *>"),
        (ChangeKind.CONSTANT_CHANGED, "width<long>"),
        (ChangeKind.CONSTANT_CHANGED, "typed"),
        (ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED, "Box::Box(type-param-0)"),
    }


def test_header_unit_reexport_is_distinct_from_named_module(tmp_path: Path) -> None:
    module = tmp_path / "facade.cppm"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_0" name="::"/>
        <File id="module" name="{module}"/>
        <Struct id="record" name="Widget" context="_0" file="module" line="1"/>
        <ModuleUnit name="facade" kind="interface"/>
        <ModuleMember target="record" module="facade" exported="1"/>
        <ModuleImport target="facade:part" kind="partition" module="facade" exported="1"/>
        <ModuleImport target="{tmp_path}/detail.hpp" kind="header-unit" module="facade" exported="1"/>
        <ModuleImport target="private_dependency" kind="named" module="facade"/>
      </CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    parser = _CastxmlParser(root, set(), set(), [str(module)], module_input=module)
    table = parser.parse_castxml_source_contracts()
    assert table is not None and table["module member facade::Widget"] == "exported"
    assert parser._abicheck_module_reexports == {
        "facade": ("facade:part", "header-unit:detail.hpp"),
    }
    graph = SourceGraphSummary()
    fold_source_edges(graph, source_edges(root, "cu://facade", str(tmp_path)))
    assert any(
        edge.kind == "CXX_MODULE_IMPORT"
        and edge.dst == "cxx-module://private_dependency"
        and edge.resolved["exported"] is False
        for edge in graph.edges
    )


def test_written_graph_keeps_include_parents_and_connects_callback_slots() -> None:
    root = parse_castxml_text("""
      <CastXML header_graph="1">
        <Namespace id="_0" name="::"/>
        <File id="main" name="main.cpp"/>
        <File id="mid" name="include/mid.hpp"/>
        <File id="leaf" name="include/leaf.hpp"/>
        <Include source="main" target="mid"/>
        <Include source="mid" target="leaf"/>
        <Function id="caller" context="_0" name="caller" file="main" line="1"/>
        <Function id="callee" context="_0" name="invoke" file="mid" line="1"/>
        <Function id="handler" context="_0" name="handle" file="leaf" line="1"/>
        <Variable id="slot" context="_0" name="stored" file="main" line="3"/>
        <CallbackBinding slot="slot" function="handler"/>
        <FunctionBody function="caller" file="main" line="1">
          <Call kind="direct" target="callee"><CallbackArgument index="0" function="handler"/></Call>
          <Call kind="dependent" parameter="1"/>
        </FunctionBody>
        <FunctionBody function="callee" file="mid" line="1">
          <Call kind="indirect" parameter="0"/>
        </FunctionBody>
      </CastXML>""")
    graph = SourceGraphSummary()
    graph.add_node(GraphNode(id="cu://main", kind="compile_unit"))
    rows = source_edges(root, "cu://main", "/workspace/example")
    fold_source_edges(graph, rows)
    augment_graph_with_callback_invocations(graph)
    assert any(
        e.kind == "FILE_INCLUDES_FILE"
        and e.src.endswith("/mid.hpp")
        and e.dst.endswith("/leaf.hpp")
        for e in graph.edges
    )
    assert any(
        e.kind == "CALLBACK_MAY_INVOKE"
        and e.src == "decl://invoke"
        and e.dst == "decl://handle"
        for e in graph.edges
    )
    assert any(
        e.kind == "DECL_TAKES_ADDRESS_OF"
        and e.src == "decl://handle"
        and e.dst == "decl://stored"
        for e in graph.edges
    )
    caller = next(n for n in graph.nodes if n.id == "decl://caller")
    assert caller.resolved["written_body"]["unresolved_parameters"] == {
        "dependent": ["1"]
    }


def test_native_constraint_for_unmatched_overload_is_compared() -> None:
    marker = {"constraint castxml:written-constraints": "1"}
    int_overload = "template probe(int (int))"
    float_overload = "template probe(int (float))"
    old = AbiSnapshot(
        library="libapi.so",
        version="old",
        cxx_concept_constraints={int_overload: "conj:a"},
        castxml_source_contracts={
            **marker,
            f"constraint {int_overload}": "[]",
            f"constraint {float_overload}": '[["trailing","sizeof(float) > 1"]]',
        },
    )
    new = AbiSnapshot(
        library="libapi.so",
        version="new",
        cxx_concept_constraints={int_overload: "conj:a"},
        castxml_source_contracts={
            **(old.castxml_source_contracts or {}),
            f"constraint {float_overload}": '[["trailing","sizeof(float) > 2"]]',
        },
    )
    assert [
        (change.kind, change.symbol)
        for change in diff_castxml_source_contracts(old, new)
    ] == [
        (ChangeKind.CONCEPT_CONSTRAINT_CHANGED, "probe(int (float))"),
    ]


def test_import_free_partition_and_overloaded_written_bodies() -> None:
    root = parse_castxml_text("""
      <CastXML header_graph="1">
        <Namespace id="_0" name="::"/>
        <File id="file" name="part.cppm"/>
        <ModuleUnit name="facade:part" kind="interface-partition"/>
        <FunctionTemplate id="int" name="run" context="_0" canonical_type="void (int)"/>
        <FunctionTemplate id="float" name="run" context="_0" canonical_type="void (float)"/>
        <FunctionBody function="int" file="file" line="1"/>
        <FunctionBody function="float" file="file" line="2"/>
      </CastXML>""")
    graph = SourceGraphSummary()
    graph.add_node(GraphNode(id="cu://part", kind="compile_unit"))
    fold_source_edges(graph, source_edges(root, "cu://part", "/workspace/example"))
    assert any(
        edge.kind == "COMPILE_UNIT_DEFINES_MODULE"
        and edge.dst == "cxx-module://facade:part"
        and edge.resolved["unit_kind"] == "interface-partition"
        for edge in graph.edges
    )
    assert {node.label for node in graph.nodes if "written_body" in node.resolved} == {
        "run(void (int))",
        "run(void (float))",
    }
