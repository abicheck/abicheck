# SPDX-License-Identifier: Apache-2.0
"""Native CastXML contracts are optional, versioned observations."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.source_extractors.castxml import CastxmlSourceExtractor
from abicheck.buildsource.source_graph_build_source_abi import fold_source_edges
from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
from abicheck.compare.concept_constraints import diff_concept_constraint_tables
from abicheck.extract.header_ast_fields import read_header_ast
from abicheck.extract.headers.castxml.backend import castxml_dump
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.source_contracts import (
    HEADER_GRAPH,
    SOURCE_CONTRACTS,
    evaluated_literal,
    mark_source_contracts,
)
from abicheck.extract.headers.castxml.variable_template_join import (
    attach_native_variable_templates,
)
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.concept_constraint import NATIVE_TEXT_CONSTRAINTS
from abicheck.model.graph_facts import GraphNode
from abicheck.model.source_graph import SourceGraphSummary
from abicheck.storage.castxml_xml import parse_castxml_text


def test_literal_encodings_preserve_signed_zero_bytes_and_wide_precision() -> None:
    assert evaluated_literal(Element("Variable", {"initialized_value": "-19"})) == -19
    assert (
        evaluated_literal(
            Element(
                "Variable", {"initialized_value": "1", "initialized_value_kind": "bool"}
            )
        )
        == 1
    )
    assert (
        evaluated_literal(
            Element(
                "Variable",
                {"initialized_value": "-1", "initialized_value_kind": "enum"},
            )
        )
        == -1
    )
    assert (
        evaluated_literal(
            Element(
                "Variable", {"initialized_value": "2", "initialized_value_kind": "bool"}
            )
        )
        is None
    )
    assert (
        evaluated_literal(
            Element(
                "Variable",
                {"initialized_value": "1", "initialized_value_kind": "unknown"},
            )
        )
        is None
    )
    assert evaluated_literal(
        Element("Variable", {"initialized_bytes": "41004200"})
    ) == [65, 0, 66, 0]
    assert (
        evaluated_literal(
            Element(
                "Variable",
                {
                    "initialized_float_format": "ieee-binary64",
                    "initialized_float_bits": "8000000000000000",
                },
            )
        )
        == "-0.0"
    )
    assert (
        evaluated_literal(
            Element(
                "Variable",
                {
                    "initialized_float_format": "ieee-binary128",
                    "initialized_float_bits": "3fff0000000000000000000000000001",
                },
            )
        )
        == "bits:ieee-binary128:0x3fff0000000000000000000000000001"
    )


@pytest.mark.parametrize(
    "attributes",
    [
        {"initialized_value": "one"},
        {"initialized_bytes": "xyz"},
        {"initialized_float_format": "ieee-binary32", "initialized_float_bits": "00"},
        {"initialized_float_format": "ieee-binary128", "initialized_float_bits": "00"},
    ],
)
def test_incomplete_native_literals_do_not_fabricate_a_value(
    attributes: dict[str, str],
) -> None:
    assert evaluated_literal(Element("Variable", attributes)) is None


def test_native_macros_and_body_edges_reach_replayed_source_abi(tmp_path: Path) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text("""
      <CastXML header_graph="1">
        <Namespace id="_0" name="::"/>
        <File id="api" name="api.hpp"/>
        <File id="builtins" name="&lt;built-in&gt;"/>
        <Macro name="IGNORED" file="builtins"/>
        <Macro name="FORWARD" file="api" kind="function" variadic="c99">
          <Parameter name="x"/><Token spelling="x"/>
        </Macro>
        <Macro name="GNU_CALL" file="api" kind="function" variadic="gnu">
          <Parameter name="args"/><Token spelling="args"/>
        </Macro>
        <Struct id="token" name="Token" context="_0" file="api" line="2"/>
        <PointerType id="pointer" type="token"/>
        <Variable id="global" name="global" context="_0" file="api" line="3"/>
        <Variable id="slot" name="slot" context="_0" file="api" line="4"/>
        <Function id="caller" name="caller" context="_0" file="api" line="5"/>
        <Function id="handler" name="handler" context="_0" file="api" line="6"/>
        <FunctionBody function="caller" file="api" line="5">
          <TypeUse type="pointer"/>
          <Reference target="global"/>
          <Call kind="virtual" target="handler"/>
          <Call kind="indirect"/>
          <CallbackBinding slot="slot" function="handler"/>
        </FunctionBody>
      </CastXML>
    """)
    unit = CompileUnit(
        id="cu://api.hpp",
        source=str(header),
        language="CXX",
        argv=["clang++", "-c", str(header)],
        directory=str(tmp_path),
    )
    tu = CastxmlSourceExtractor(castxml_bin="castxml")._parse_root(
        root,
        unit,
        [str(header)],
        "target://api",
        options=(HEADER_GRAPH, SOURCE_CONTRACTS),
    )
    assert {macro.qualified_name: macro.value for macro in tu.macros} == {
        "FORWARD": "(x,...) x",
        "GNU_CALL": "(args...) args",
    }
    assert tu.coverage["macros"] == "complete"
    assert tu.coverage["source_edges"] == "partial"
    edges = {(edge["edge"], edge["dst"]): edge for edge in tu.source_edges}
    assert edges["DECL_HAS_TYPE", "Token"]["attrs"]["role"] == "local"
    assert ("DECL_REFERENCES_DECL", "global") in edges
    assert edges["DECL_CALLS_DECL", "handler"]["attrs"]["resolution"] == "overapprox"
    assert ("DECL_TAKES_ADDRESS_OF", "slot") in edges
    assert edges["WRITTEN_FUNCTION_BODY", "caller"]["attrs"]["unresolved_calls"] == {
        "indirect": 1
    }


def test_native_and_joined_variable_templates_share_one_constant(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_0" name="::"/>
        <Namespace id="api" name="api" context="_0"/>
        <File id="f" name="{header}"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <CvQualifiedType id="const_int" type="int" const="1"/>
        <Class id="owner" name="Owner" context="api" file="f" line="1"/>
        <VarTemplate name="existing" context="api" file="f" line="2"
          type="const_int" init="1 + 2" initialized_value="3"/>
        <Variable id="_v1" name="existing" type="const_int" context="api"
          file="f" line="2" init="1 + 2"/>
        <VarTemplate name="fresh" context="api" file="f" line="3"
          canonical_type="const int" init="4" initialized_value="4"/>
        <VarTemplate name="dependent" context="api" file="f" line="4"
          canonical_type="const int" init="sizeof(T)"/>
        <VarTemplate name="member" context="owner" file="f" line="5"
          canonical_type="const int" init="5" initialized_value="5"/>
        <VarTemplate name="writable" context="api" file="f" line="6"
          canonical_type="int" init="6" initialized_value="6"/>
      </CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    attach_native_variable_templates(root)
    facts = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert facts.constants == {"api::existing": "1 + 2", "api::fresh": "4"}
    assert facts.resolved_literal_constants == {"api::existing": 3, "api::fresh": 4}
    assert facts.castxml_source_contracts is not None
    assert "primary template api::dependent" in facts.castxml_source_contracts
    assert "primary template api::existing" not in facts.castxml_source_contracts


def test_written_constraints_do_not_compare_with_structural_fallback(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"

    def read(rule: str, native: bool = True) -> dict[str, str] | None:
        root = parse_castxml_text(f"""
          <CastXML>
            <Namespace id="_1" name="::"/>
            <File id="f1" name="{header}"/>
            <ClassTemplate name="Box" context="_1" file="f1" line="1">
              <TemplateParameter kind="type" name="T"/>
              {rule}
            </ClassTemplate>
          </CastXML>""")
        if native:
            mark_source_contracts(root, (SOURCE_CONTRACTS,))
        return _CastxmlParser(root, set(), set(), [str(header)]).printed_constraints()

    before = read('<Constraint expression="sizeof(T) &gt; 1"/>')
    after = read("")
    assert before is not None and after is not None
    assert NATIVE_TEXT_CONSTRAINTS in before
    assert read("", native=False) is None
    assert diff_concept_constraint_tables({"template Box": "conj:a"}, after) == []
    assert [
        change.kind.value for change in diff_concept_constraint_tables(before, after)
    ] == ["concept_constraint_changed"]
    assert [
        change.kind.value for change in diff_concept_constraint_tables(after, before)
    ] == ["concept_tightened"]
    replacement = read('<Constraint expression="sizeof(T) &gt; 8"/>')
    assert [
        change.kind.value
        for change in diff_concept_constraint_tables(before, replacement)
    ] == ["concept_constraint_changed"]
    assert diff_concept_constraint_tables(before, before) == []


@pytest.mark.parametrize("value", ["[", "{}", "[null]", '[["trailing",""]]'])
def test_invalid_written_constraint_cannot_establish_tightening(value: str) -> None:
    old = {NATIVE_TEXT_CONSTRAINTS: "1", "template Box": "[]"}
    new = {**old, "template Box": value}
    assert [
        change.kind.value for change in diff_concept_constraint_tables(old, new)
    ] == ["concept_constraint_changed"]


def test_adjusted_parameter_uses_abi_type_and_preserves_spelling(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_1" name="::"/>
        <File id="f1" name="{header}"/>
        <FundamentalType id="_2" name="int" size="32" align="32"/>
        <FundamentalType id="_3" name="long int" size="64" align="64"/>
        <Function id="_4" context="_1" name="api" returns="_2" file="f1" line="1">
          <Argument name="value" type="_2" adjusted_type="_3"/>
          <Argument name="fallback" type="_2" adjusted_type="_unknown"/>
        </Function>
      </CastXML>""")
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    (function,) = parser.parse_functions()
    assert [param.type for param in function.params] == ["int", "int"]
    first, second = [param.type_abi_fact.value for param in function.params]
    assert first is not None and second is not None
    assert first != second


@pytest.mark.parametrize(
    ("condition", "symbol", "expected"),
    [
        (" (true) ", "", True),
        ("0", "", False),
        ("sizeof(T) > 4", "box", False),
        ("sizeof(T) > 4", "", None),
    ],
)
def test_native_conditional_explicit_preserves_unknown_state(
    tmp_path: Path, condition: str, symbol: str, expected: bool | None
) -> None:
    from xml.etree.ElementTree import SubElement

    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_0" name="::"/>
        <File id="api" name="{header}"/>
        <Struct id="box" name="Box" context="_0" file="api" line="1"/>
      </CastXML>
    """)
    ctor = SubElement(
        root,
        "Constructor",
        id="ctor",
        name="Box",
        context="box",
        file="api",
        line="2",
        explicit_condition=condition,
    )
    if symbol:
        ctor.set("symbol", symbol)
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    (function,) = parser.parse_functions()
    assert function.is_explicit_fact.is_present is (expected is not None)
    assert function.is_explicit_fact.value is expected


@pytest.mark.parametrize(
    ("operator", "kind"),
    [
        (
            '<FunctionTemplate id="_3" name="operator()" context="_2">'
            '<TemplateParameter kind="type" name="self:auto"/>'
            '<Argument type_spelling="auto &amp;&amp;" explicit_object="1"/>'
            "</FunctionTemplate>",
            "deduced_explicit_object",
        ),
        (
            '<FunctionTemplate id="_3" name="operator()" context="_2">'
            '<TemplateParameter kind="type" name="Self"/>'
            '<Argument type_spelling="Self const &amp;" explicit_object="1"/>'
            "</FunctionTemplate>",
            "const_lvalue_explicit_object",
        ),
        (
            '<FunctionTemplate id="_3" name="operator()" context="_2">'
            '<TemplateParameter kind="type" name="Self" pack="1"/>'
            '<Argument type_spelling="Self &amp;" explicit_object="1"/>'
            "</FunctionTemplate>",
            None,
        ),
        ('<FunctionTemplate id="_3" name="operator()" context="_2"/>', None),
        ('<Method id="_3" name="operator()" context="_2" static="1"/>', "static"),
        ('<Method id="_3" name="operator()" context="_2"/>', "member"),
    ],
)
def test_native_lambda_aliases_use_linked_call_operator(
    tmp_path: Path, operator: str, kind: str | None
) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_1" name="::"/>
        <File id="f1" name="{header}"/>
        <Class id="_2" call_operator="_3" context="_1" file="f1" line="1"/>
        {operator}
        <Typedef id="_4" name="Lambda" type="_2" context="_1" file="f1" line="1"/>
        <Typedef id="_5" name="Other" type="_2" context="_1" file="f1" line="2"/>
      </CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    parser = _CastxmlParser(root, set(), set(), [str(header)])
    assert parser.native_lambda_aliases() == (
        {} if kind is None else {"Lambda": (str(header), kind)}
    )


def _castxml_tools() -> tuple[str, str]:
    castxml = shutil.which("castxml")
    clang = shutil.which("clang++")
    if not castxml or not clang:
        pytest.skip("requires CastXML and Clang")
    return castxml, clang


@pytest.mark.integration
def test_native_header_and_replay_keep_legacy_constant_projection(
    tmp_path: Path,
) -> None:
    castxml, clang = _castxml_tools()
    detail = tmp_path / "detail.hpp"
    detail.write_text("struct Token {}; inline int helper() { return 12; }\n")
    header = tmp_path / "api.hpp"
    header.write_text(
        '#include "detail.hpp"\n'
        "#define API_F(x, ...) x + __VA_ARGS__\n"
        "#define EMPTY\n"
        "inline int api() { Token token; return helper(); }\n"
        'constexpr char bytes[] = "A\\0B";\n'
        "constexpr double zero = -0.0;\n"
        "template<class T> constexpr int extent = 7;\n"
        "template<> constexpr int extent<long> = 11;\n"
    )
    standard = "-std=c++17"
    root = castxml_dump(
        [header],
        [],
        compiler=clang,
        lang="c++",
        gcc_option_tokens=(standard,),
        castxml_bin=castxml,
    )
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    facts = read_header_ast(parser, "castxml")
    assert facts.constants["extent"] == "7"
    assert [var.value for var in facts.variables if var.mangled == "extent"] == ["7"]
    assert facts.resolved_literal_constants["bytes"] == [65, 0, 66, 0]
    assert facts.resolved_literal_constants["zero"] == "-0.0"
    unit = CompileUnit(
        id="cu://api.hpp",
        source=str(header),
        language="CXX",
        argv=[clang, "-x", "c++", standard, "-c", str(header)],
        directory=str(tmp_path),
        standard="c++17",
    )
    tu = CastxmlSourceExtractor(castxml_bin=castxml, compiler_binary=clang).extract(
        unit,
        public_header_roots=[str(header)],
        target_id="target://api",
    )
    assert facts.resolved_literal_constants["extent"] == 7
    assert {macro.qualified_name: macro.value for macro in tu.macros} == {
        "API_F": "(x,...) x + __VA_ARGS__",
        "EMPTY": "",
    }

    assert tu.coverage["source_edges"] == "partial"
    assert any(
        edge["edge"] == "COMPILE_UNIT_INCLUDES_FILE" and edge["dst"] == str(detail)
        for edge in tu.source_edges
    )
    assert any(
        edge["edge"] == "DECL_CALLS_DECL" and "helper" in edge["dst"]
        for edge in tu.source_edges
    )
    graph = SourceGraphSummary()
    graph.add_node(GraphNode(id=unit.id, kind="compile_unit"))
    fold_source_edges(graph, tu.source_edges)
    assert any(
        edge.kind == "COMPILE_UNIT_INCLUDES_FILE"
        and edge.src == unit.id
        and edge.dst == f"file://{detail}"
        for edge in graph.edges
    )


@pytest.mark.integration
def test_native_primary_module_reexports_and_c_linkage(tmp_path: Path) -> None:
    castxml, clang = _castxml_tools()
    base = tmp_path / "base.cppm"
    base.write_text("export module base;\nexport int entry();\n")
    pcm = tmp_path / "base.pcm"
    result = subprocess.run(
        [clang, "-std=c++20", "--precompile", str(base), "-o", str(pcm)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        pytest.skip(
            f"local Clang cannot precompile a module interface: {result.stderr}"
        )
    facade = tmp_path / "facade.cppm"
    facade.write_text(
        "export module facade;\nexport import base;\n"
        'export extern "C" int public_c();\nextern "C" int private_c();\n'
        "export struct Widget {};\nstruct Hidden {};\n"
    )
    root = castxml_dump(
        [facade],
        [],
        compiler=clang,
        lang="c++",
        gcc_option_tokens=("-std=c++20", f"-fmodule-file=base={pcm}"),
        castxml_bin=castxml,
    )
    facts = read_header_ast(
        _CastxmlParser(
            root,
            set(),
            set(),
            [str(facade)],
            no_binary_evidence=True,
            module_input=facade,
        ),
        "castxml",
    )
    if root.find("ModuleUnit") is None:
        pytest.skip("CastXML linked against Clang without ModuleUnit support")
    assert facts.module_reexports == {"facade": ("base",)}
    assert facts.castxml_source_contracts is not None
    assert facts.castxml_source_contracts["module member facade::Widget"] == "exported"
    assert (
        facts.castxml_source_contracts["module member facade::Hidden"] == "module-local"
    )
    assert {f.name: f.module_export for f in facts.functions if f.is_extern_c} == {
        "public_c": ("facade", True),
        "private_c": ("facade", False),
    }

    facade.write_text(
        facade.read_text().replace("export struct Widget", "struct Widget")
    )
    edited = castxml_dump(
        [facade],
        [],
        compiler=clang,
        lang="c++",
        gcc_option_tokens=("-std=c++20", f"-fmodule-file=base={pcm}"),
        castxml_bin=castxml,
    )
    later = _CastxmlParser(edited, set(), set(), [str(facade)], module_input=facade)
    changes = diff_castxml_source_contracts(
        AbiSnapshot(
            library="facade",
            version="1",
            castxml_source_contracts=facts.castxml_source_contracts,
        ),
        AbiSnapshot(
            library="facade",
            version="1",
            castxml_source_contracts=later.parse_castxml_source_contracts(),
        ),
    )
    assert [(change.kind, change.symbol) for change in changes] == [
        (ChangeKind.MODULE_DECLARATION_VISIBILITY_CHANGED, "facade::Widget"),
    ]


@pytest.mark.integration
def test_template_probe_keeps_public_facts_when_a_neighbor_rejects_int(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from abicheck.extract.headers.castxml.probe import run_castxml

    if not shutil.which("castxml") or not shutil.which("g++"):
        pytest.skip("requires CastXML and g++")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    header = tmp_path / "api.hpp"
    header.write_text("""
        namespace api {
        template<class T> struct Reject { typename T::missing x; };
        template<class T> struct Pair {
            template<class U = long> struct Member { U field; };
            T a, b;
        };
        template<class T> inline thread_local int slot = 1;
        }
    """)
    calls = []

    def record(cmd: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
        calls.append(cmd[-1])
        return run_castxml(cmd, timeout=timeout)

    for scan in range(2):
        root = castxml_dump(
            [header],
            [],
            compiler="g++",
            lang="c++",
            gcc_option_tokens=("-std=c++20",),
            run=record,
        )
        parser = _CastxmlParser(root, set(), set(), [str(header)], is_cxx=True)
        contracts = parser.parse_castxml_source_contracts()
        assert contracts is not None
        assert contracts["aggregate api::Pair<int>"] == "aggregate"
        assert contracts["storage api::slot<int>"] == "thread_local"
        assert "aggregate api::Reject<int>" not in contracts
        defaults = parser.native_template_defaults()
        assert defaults and defaults["class api::Pair<int>::Member"] == ("long",)
        assert root.find("./Struct[@name='Pair<int>']") is None
        assert root.find("./AbicheckTemplateProbeGap[@count='1']") is not None
        if scan == 0:
            cold_calls = len(calls)
    assert len(calls) == cold_calls
