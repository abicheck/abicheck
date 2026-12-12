# SPDX-License-Identifier: Apache-2.0
"""Native CastXML source facts survive a snapshot and reach comparison."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface
from abicheck.buildsource.source_extractors.castxml_evidence import source_edges
from abicheck.buildsource.source_graph_build_source_abi import (
    _augment_with_source_abi,
    fold_source_edges,
)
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
        "future namespace row": "old producer data",
        "explicit Factory<T>::Factory(T)": "explicit(sizeof(T) > 1)",
        "receiver Object::access(int)": "",
        "specialization value<int>": '["value", 2]',
        "selected pattern value<int*>": "value",
        "module member facade::Widget": "exported",
    }
    modified = {
        **shared,
        "future namespace row": "new producer data",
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


def test_native_template_contracts_preserve_patterns_and_receiver(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_0" name="::"/>
        <File id="api" name="{header}"/>
        <File id="private" name="{tmp_path}/private.hpp"/>
        <FundamentalType id="int" name="int"/>
        <Concept id="scalar" name="Scalar" context="_0" file="api" line="1"/>
        <FunctionTemplate name="probe" canonical_type="int (T)" context="_0" file="api" line="2" requires="sizeof(T) > 1">
          <TemplateParameter kind="type" name="T" concept="scalar" declaration="Scalar T"/>
          <Argument type_spelling="T"/><Ellipsis/>
        </FunctionTemplate>
        <ClassTemplate name="Box" context="_0" file="api" line="3">
          <TemplateParameter kind="type" name="T"/>
          <Method kind="constructor" name="Box" type_spelling="void (T)" explicit_condition="sizeof(T) > 1">
            <Argument type_spelling="T"/>
          </Method>
          <Method name="get" type_spelling="int (Box&amp;)" const="1" refqual="lvalue">
            <Argument explicit_object="1" type_spelling="Box&amp;"/>
            <Argument type="int"/>
          </Method>
          <Method name="hidden" access="private" type_spelling="void ()"/>
        </ClassTemplate>
        <VarTemplate id="value" name="value" context="_0" file="api" line="4" constexpr="1" init="T(2)">
          <TemplateParameter kind="type" name="T"/>
        </VarTemplate>
        <VarTemplate name="runtime" context="_0" file="api" line="5" init="2"/>
        <Variable id="pattern" name="value" context="_0" file="api" line="6" template="value" partial="1" init="sizeof(U)">
          <TemplateParameter kind="type" name="U"/>
          <TemplateArgument spelling="U *"/>
        </Variable>
        <Variable name="value" context="_0" file="api" line="7" template="value"
            canonical_name="value&lt;int *&gt;" selected_partial="pattern" initialized_value="4"/>
        <Variable name="value" context="_0" file="api" line="8" template="value"
            canonical_name="value&lt;long&gt;" instantiation="explicit-specialization" initialized_value="5"/>
        <Variable name="value" context="_0" file="api" line="9" template="value" partial="1"/>
        <VarTemplate name="hidden_template" context="_0" file="private" line="1" constexpr="1" init="1"/>
        <FunctionTemplate name="conflict" context="_0" file="api" line="10" requires="false"/>
        <FunctionTemplate name="conflict" context="_0" file="api" line="11" requires="true"/>
      </CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    parser = _CastxmlParser(root, set(), set(), [str(header)])
    rows = parser.parse_castxml_source_contracts()
    assert rows is not None
    assert (
        rows["explicit Box::Box(type-param-0)"] == "explicit(sizeof(type-param-0) > 1)"
    )
    assert rows["receiver Box::get(int)"] == "Box&"
    assert json.loads(rows["constraint template probe(int (type-param-0))"]) == [
        ["parameter-0:Scalar", "Scalar type-param-0"],
        ["trailing", "sizeof(type-param-0) > 1"],
    ]
    assert json.loads(rows["constraint template probe(type-param-0, ...)"]) == [
        ["trailing", "sizeof(type-param-0) > 1"],
    ]
    assert rows["selected pattern value<int *>"] == "value<U *>"
    assert json.loads(rows["instantiation value<int *>"]) == ["value", 4]
    assert json.loads(rows["specialization value<long>"]) == ["value", 5]
    assert json.loads(rows["primary template value"]) == [
        "expression",
        "type-param-0(2)",
    ]
    assert json.loads(rows["specialization value<U *>"]) == [
        "expression",
        "sizeof(type-param-0)",
    ]
    assert "primary template runtime" not in rows
    assert not [key for key in rows if "hidden" in key]
    assert "constraint template conflict()" not in rows
    assert rows["receiver conflict()"] == ""


@pytest.mark.parametrize(
    ("old_rows", "new_rows", "expected"),
    [
        ({}, {"specialization score<int>": '["value", 2]'}, ChangeKind.CONSTANT_ADDED),
        (
            {"specialization score<int>": '["value", 2]'},
            {},
            ChangeKind.CONSTANT_REMOVED,
        ),
        ({"specialization score<int>": "invalid"}, {}, None),
        ({"specialization score<int>": "[]"}, {}, None),
        (
            {"specialization score<int>": '["expression", "N"]'},
            {"specialization score<int>": '["value", 2]'},
            None,
        ),
        ({"instantiation score<int>": '["value", 2]'}, {}, None),
        (
            {"explicit Box::Box()": "explicit"},
            {"explicit Box::Box()": "implicit"},
            None,
        ),
    ],
)
def test_source_comparison_distinguishes_declarations_and_observations(
    old_rows: dict[str, str], new_rows: dict[str, str], expected: ChangeKind | None
) -> None:
    before = AbiSnapshot(
        library="test", version="old", castxml_source_contracts=old_rows
    )
    after = AbiSnapshot(
        library="test", version="new", castxml_source_contracts=new_rows
    )
    changes = diff_castxml_source_contracts(before, after)
    assert [change.kind for change in changes] == (
        [] if expected is None else [expected]
    )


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
        <Struct id="hidden" name="Hidden" context="_0" file="module" line="2"/>
        <Struct id="nested" name="Nested" context="record" file="module" line="3"/>
        <Function id="c" name="api" returns="unknown" language_linkage="C"
          context="_0" file="module" line="4"/>
        <ModuleUnit name="facade" kind="interface"/>
        <ModuleMember target="record" module="facade" exported="1"/>
        <ModuleMember target="record" module="facade" exported="0"/>
        <ModuleMember target="hidden" module="facade" exported="0"/>
        <ModuleMember target="nested" module="facade" exported="1"/>
        <ModuleMember target="c" module="facade" exported="1"/>
        <ModuleMember target="unknown" module="facade"/>
        <ModuleMember target="ignored" module="facade" fragment="global"/>
        <ModuleImport target="facade:part" kind="partition" module="facade" exported="1"/>
        <ModuleImport target="{tmp_path}/detail.hpp" kind="header-unit" module="facade" exported="1"/>
        <ModuleImport target="private_dependency" kind="named" module="facade"/>
      </CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    parser = _CastxmlParser(root, set(), set(), [str(module)], module_input=module)
    table = parser.parse_castxml_source_contracts()
    assert table is not None and table["module member facade::Widget"] == "exported"
    assert table["module member facade::Hidden"] == "module-local"
    assert "module member facade::Widget::Nested" not in table
    (function,) = parser.parse_functions()
    assert function.module_export == ("facade", True)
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


def test_written_graph_keeps_include_parents_and_connects_callback_slots(
    tmp_path: Path,
) -> None:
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
    rows = source_edges(root, "cu://main", str(tmp_path))
    _augment_with_source_abi(graph, SourceAbiSurface(source_edges=rows))
    include_dir = tmp_path / "include"
    assert any(
        e.kind == "FILE_INCLUDES_FILE"
        and e.src == f"file://{include_dir / 'mid.hpp'}"
        and e.dst == f"file://{include_dir / 'leaf.hpp'}"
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


@pytest.mark.parametrize("written", [False, True])
def test_constraint_already_read_by_the_main_detector_is_not_reported_twice(
    written: bool,
) -> None:
    key = "concept Sized"
    before_row = '[["trailing","sizeof(T) > 1"]]'
    after_row = '[["trailing","sizeof(T) > 2"]]'
    marker = {"castxml:written-constraints": "1"}
    before = AbiSnapshot(
        library="libapi.so",
        version="old",
        cxx_concept_constraints=(
            {**marker, key: before_row} if written else {key: "conj:a"}
        ),
        castxml_source_contracts={"constraint " + key: before_row},
    )
    after = AbiSnapshot(
        library="libapi.so",
        version="new",
        cxx_concept_constraints=(
            {**marker, key: after_row} if written else {key: "conj:a,b"}
        ),
        castxml_source_contracts={"constraint " + key: after_row},
    )
    assert diff_castxml_source_contracts(before, after) == []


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
