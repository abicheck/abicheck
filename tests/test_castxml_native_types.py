# SPDX-License-Identifier: Apache-2.0
"""Use native type nodes while retaining parity with the legacy spelling join."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from abicheck.extract.header_ast_fields import read_header_ast
from abicheck.extract.headers.castxml.backend import castxml_dump
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.probe import castxml_source_options
from abicheck.extract.headers.castxml.vector_spellings import has_vector_nodes
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.storage.castxml_xml import parse_castxml_text

_TYPES = """
typedef int Vec4 __attribute__((vector_size(16)));
typedef int Ext3 __attribute__((ext_vector_type(3)));
typedef _Complex float Complex;
typedef unsigned _BitInt(19) Bits;
typedef const int CI;
typedef int (*Callback)(CI, int * const, const int *);
"""


def _tools() -> tuple[str, str]:
    castxml, clang = shutil.which("castxml"), shutil.which("clang")
    if not castxml or not clang:
        pytest.skip("requires CastXML and Clang")
    return castxml, clang


def test_native_type_nodes_keep_spelling_separate_from_abi_facts(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <Namespace id="_0" name="::"/>
        <File id="api" name="{header}"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <FundamentalType id="float" name="float" size="32" align="32"/>
        <FundamentalType id="bool" name="bool" size="8" align="8"/>
        <VectorType id="vector" type="int" count="3" size="128" align="128"/>
        <VectorType id="unclassified" type="bool" count="8" size="64" align="64"/>
        <ComplexType id="complex" type="float"/>
        <BitIntType id="wide" precision="19" signed="0"/>
        <BitIntType id="unreadable" precision="bad" signed="1"/>
        <PackIndexingType id="chosen" type="int"/>
        <PackIndexingType id="dependent"/>
        <Typedef id="v" name="Vec" type="vector" context="_0" file="api" line="1"/>
        <Typedef id="mv" name="Mask" type="unclassified" context="_0" file="api" line="2"/>
        <Typedef id="c" name="Complex" type="complex" context="_0" file="api" line="3"/>
        <Typedef id="b" name="Wide" type="wide" context="_0" file="api" line="4"/>
        <Typedef id="b0" name="Unreadable" type="unreadable" context="_0" file="api" line="5"/>
        <Typedef id="p0" name="Dependent" type="dependent" context="_0" file="api" line="6"/>
        <Function name="select" returns="chosen" language_linkage="C" context="_0" file="api" line="7">
          <Argument type="chosen"/>
        </Function>
      </CastXML>""")
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True),
        "castxml",
    )
    assert fields.typedefs_qualified == {
        "Vec": "int __attribute__((vector_size(12)))",
        "Mask": "bool __attribute__((vector_size(8)))",
        "Complex": "_Complex float",
        "Wide": "unsigned _BitInt(19)",
        "Unreadable": "Unimplemented",
        "Dependent": "Unimplemented",
    }
    assert fields.typedef_abi_facts["Vec"].value == AbiFundamental(
        FundamentalEncoding.SIGNED, size=16, align=16, lanes=3
    )
    assert "Mask" not in fields.typedef_abi_facts
    (function,) = fields.functions
    assert function.resolved_pack_index_return == "int"
    assert function.params[0].resolved_pack_index_type == "int"


@pytest.mark.integration
def test_concrete_types_and_adjusted_callback_on_real_castxml(tmp_path: Path) -> None:
    castxml, clang = _tools()
    path = tmp_path / "api.h"
    path.write_text(_TYPES)
    xml = castxml_dump(
        [path],
        [],
        compiler=clang,
        lang="c",
        gcc_option_tokens=("-std=c2x",),
        castxml_bin=castxml,
    )
    fields = read_header_ast(_CastxmlParser(xml, set(), set(), [str(path)]), "castxml")
    for name, expected in {
        "Vec4": "int __attribute__((vector_size(16)))",
        "Ext3": "int __attribute__((vector_size(12)))",
        "Complex": "_Complex float",
        "Bits": "unsigned _BitInt(19)",
        "Callback": "int (*)(int, int*, const int*)",
    }.items():
        assert fields.typedefs_qualified[name] == expected
    if xml.find("VectorType") is not None:
        assert not has_vector_nodes(xml)
        assert fields.typedef_abi_facts["Ext3"].value == AbiFundamental(
            FundamentalEncoding.SIGNED, size=16, align=16, lanes=3
        )


@pytest.mark.integration
def test_selected_pack_index_type_is_read_from_native_xml(tmp_path: Path) -> None:
    castxml, _ = _tools()
    clang = shutil.which("clang++")
    if not clang or not castxml_source_options(castxml):
        pytest.skip("requires Clang C++ and native CastXML source contracts")
    path = tmp_path / "api.hpp"
    path.write_text(
        "template<class... T> using Pick = T...[1];\n"
        "using Chosen = Pick<int, long>;\n"
        'extern "C" Chosen choose(Chosen);\n'
    )
    xml = castxml_dump(
        [path],
        [],
        compiler=clang,
        lang="c++",
        gcc_option_tokens=("-std=c++2c",),
        castxml_bin=castxml,
    )
    if xml.find("./PackIndexingType[@type]") is None:
        pytest.skip("CastXML compiled without selected pack index nodes")
    fields = read_header_ast(
        _CastxmlParser(xml, set(), set(), [str(path)], no_binary_evidence=True),
        "castxml",
    )
    assert fields.typedefs_qualified["Chosen"] in {"long", "long int"}
    (function,) = [f for f in fields.functions if f.name == "choose"]
    assert function.resolved_pack_index_return in {"long", "long int"}
    assert function.params[0].resolved_pack_index_type in {"long", "long int"}
    assert not has_vector_nodes(xml)


@pytest.mark.integration
def test_native_noexcept_for_special_members_without_clang_join(tmp_path: Path) -> None:
    castxml, _ = _tools()
    if "--castxml-interface=1" not in castxml_source_options(castxml, interface=True):
        pytest.skip("requires native CastXML interface facts")
    path = tmp_path / "api.hpp"
    path.write_text("struct Box { Box() = default; ~Box() noexcept(false); };\n")
    # The raw parse intentionally bypasses ABIcheck's supplemental Clang AST.
    import subprocess

    output = subprocess.run(
        [
            castxml,
            "--castxml-output=1",
            "--castxml-interface=1",
            "-std=c++20",
            str(path),
            "-o",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    xml = parse_castxml_text(output.stdout)
    fields = read_header_ast(
        _CastxmlParser(xml, set(), set(), [str(path)], no_binary_evidence=True),
        "castxml",
    )
    assert any(
        function.name == "Box" and function.is_noexcept for function in fields.functions
    )
    assert any(
        function.name == "~Box" and not function.is_noexcept
        for function in fields.functions
    )


def test_native_calling_convention_without_spelled_attribute(tmp_path: Path) -> None:
    header = tmp_path / "api.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="_0" name="::"/>
        <FundamentalType id="_1" name="int" size="32" align="32"/>
        <FunctionType id="_2" returns="_1" calling_convention="ms_abi">
          <Argument type="_1"/>
        </FunctionType>
        <PointerType id="_3" type="_2" size="64" align="64"/>
        <Typedef id="_4" name="Callback" type="_3" context="_0" file="f" line="1"/>
        <Function id="_5" name="choose" returns="_1" language_linkage="C"
          calling_convention="ms_abi" context="_0" file="f" line="1">
          <Argument type="_1"/>
        </Function>
      </CastXML>
    """)
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert (
        fields.typedefs_qualified["Callback"] == "int (*)(int) __attribute__((ms_abi))"
    )
    (function,) = fields.functions
    assert function.is_extern_c
    assert "ms_abi" in (function.contract_attributes or [])
