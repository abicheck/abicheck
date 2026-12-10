# SPDX-License-Identifier: Apache-2.0
"""Read CastXML-only evidence without a supplemental Clang parse."""

from __future__ import annotations

from pathlib import Path

from abicheck.checker import compare
from abicheck.extract.header_ast_fields import read_header_ast
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.source_contracts import (
    SOURCE_CONTRACTS,
    mark_source_contracts,
)
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.serialization import load_snapshot
from abicheck.storage.castxml_xml import parse_castxml_text
from abicheck.storage.snapshot_codec import save_snapshot


def test_using_enum_reads_inherited_candidates_without_clang(tmp_path: Path) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML format="1.5.0">
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <Enumeration id="mode" name="Mode" scoped="1" context="global" file="f" line="1">
          <EnumValue name="active" init="0"/>
          <EnumValue name="idle" init="1"/>
        </Enumeration>
        <Struct id="base" name="Base" members="using active idle" usings="active idle"
          context="global" file="f" line="2"/>
        <UsingEnum id="using" type="mode" context="base" access="public" file="f" line="2"/>
        <Unimplemented id="active" kind="EnumConstant"/>
        <Unimplemented id="idle" kind="EnumConstant"/>
        <Struct id="derived" name="Derived" members="" context="global" file="f" line="3">
          <Base type="base" access="public" virtual="0" offset="0"/>
        </Struct>
        <Struct id="unresolved" name="Unresolved" members="" context="global" file="f" line="4">
          <Base type="missing" access="public" virtual="0" offset="0"/>
        </Struct>
      </CastXML>""")
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert fields.enum_using_bindings == {
        "Base": {
            "": "record",
            "active": "public:Mode::active",
            "idle": "public:Mode::idle",
        },
        "Derived": {"": "record", "active": "", "idle": ""},
    }
    root.set("format", "1.4.1")
    legacy = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert legacy.enum_using_bindings is None


def test_native_template_pattern_roundtrip_and_legacy_scope(tmp_path: Path) -> None:
    header = tmp_path / "public.hpp"

    def snapshot(version: str, *, native: bool, before: bool = False) -> AbiSnapshot:
        root = parse_castxml_text(f"""
          <CastXML format="1.5.0">
            <File id="f" name="{header}"/>
            <Namespace id="global" name="::"/>
            <ClassTemplate id="primary" name="Owner" context="global" file="f" line="1"/>
            <ClassTemplate id="grant" name="Grant" context="global" file="f" line="2"/>
            <ClassTemplatePartialSpecialization id="pattern" template="primary" context="global" file="f" line="3">
              <TemplateParameter kind="type" name="T"/>
              <TemplateArgument spelling="T *"/>
              <Definition kind="struct" friend_templates="{"grant" if before else ""}">
                {'<PatternField name="removed" type_spelling="T" access="public"/>' if before else ""}
              </Definition>
            </ClassTemplatePartialSpecialization>
          </CastXML>""")
        mark_source_contracts(root, (SOURCE_CONTRACTS,))
        if native:
            root.set("template_definitions", "1")
        fields = read_header_ast(
            _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
        )
        path = tmp_path / f"{version}.json"
        save_snapshot(
            AbiSnapshot(
                library="example",
                version=version,
                from_headers=True,
                ast_producer="castxml",
                types=list(fields.types),
                castxml_source_contracts=fields.castxml_source_contracts,
            ),
            path,
        )
        return load_snapshot(path)

    old = snapshot("old", native=True, before=True)
    new = snapshot("new", native=True)
    legacy = snapshot("legacy", native=False)
    (record,) = old.declarations.types
    assert record.is_template_pattern and record.size_bits is None
    assert record.fields[0].type == "type-param-0"
    assert record.cxx_friend_templates == ("Grant",)
    assert {row.kind for row in compare(old, new).changes} == {
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED,
    }
    assert not compare(old, legacy).changes
    assert not compare(legacy, old).changes


def test_callback_result_reads_native_pack_indices_and_noexcept(tmp_path: Path) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <FundamentalType id="long" name="long int" size="64" align="64"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <PackIndexingType id="selected" type="long"/>
        <Typedef id="alias" name="Selected" type="selected" context="global" file="f" line="1"/>
        <ElaboratedType id="qualified" type="alias"/>
        <FunctionType id="callback" returns="qualified" calling_convention="cdecl" noexcept="1">
          <Argument type="int"/>
        </FunctionType>
        <PointerType id="ptr" type="callback" size="64" align="64"/>
        <Function id="fn" name="factory" returns="ptr" language_linkage="C" context="global" file="f" line="2"/>
      </CastXML>""")
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    (fn,) = parser.parse_functions()
    assert fn.resolved_pack_index_return == "long (*)(int) noexcept"
    callback = root.find("./FunctionType")
    assert callback is not None
    callback.set("noexcept", "dependent")
    (dependent,) = parser.parse_functions()
    assert dependent.resolved_pack_index_return is None


def test_hybrid_keeps_one_template_pattern_inventory() -> None:
    from abicheck.model import RecordType
    from abicheck.model.castxml_source_contract import PATTERN_INVENTORY
    from abicheck.workflows.dump.hybrid_merge import merge_snapshots

    native = RecordType("Box<type-param-0 *>", "struct", is_template_pattern=True)
    clang = RecordType("Box<type-parameter-0-0 *>", "struct", is_template_pattern=True)
    xml_snapshot = AbiSnapshot(
        library="example",
        version="1",
        from_headers=True,
        types=[native],
        castxml_source_contracts={PATTERN_INVENTORY: "1", "other": "evidence"},
    )
    clang_snapshot = AbiSnapshot(
        library="example",
        version="1",
        from_headers=True,
        types=[clang],
    )
    merged = merge_snapshots(xml_snapshot, clang_snapshot)
    assert [rec.name for rec in merged.declarations.types] == [clang.name]
    assert merged.castxml_source_contracts == {"other": "evidence"}
    assert xml_snapshot.castxml_source_contracts == {
        PATTERN_INVENTORY: "1",
        "other": "evidence",
    }
