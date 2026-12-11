# SPDX-License-Identifier: Apache-2.0
"""Read CastXML-only evidence without a supplemental Clang parse."""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

from abicheck.checker import compare
from abicheck.extract.declaration_provenance import apply_provenance
from abicheck.extract.header_ast_fields import read_header_ast
from abicheck.extract.headers.castxml.clang_semantics import SEMANTICS_ATTR
from abicheck.extract.headers.castxml.context import PACK_CALLBACK_RETURNS_ATTR
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.source_contracts import (
    SOURCE_CONTRACTS,
    mark_source_contracts,
)
from abicheck.model import AbiSnapshot, ScopeOrigin
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.serialization import load_snapshot
from abicheck.storage.castxml_xml import parse_castxml_text
from abicheck.storage.snapshot_codec import save_snapshot


def _enum_using_root(header: Path) -> Element:
    return parse_castxml_text(f"""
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
        <Struct id="derived" name="Derived" members="field local" context="global" file="f" line="3">
          <Base type="base" access="public" virtual="0" offset="0"/>
        </Struct>
        <Field id="field" name="field" context="derived" file="f" line="3"/>
        <Enumeration id="local" name="Local" context="derived" file="f" line="3">
          <EnumValue name="local_value" init="0"/>
        </Enumeration>
        <Struct id="unresolved" name="Unresolved" members="" context="global" file="f" line="4">
          <Base type="missing" access="public" virtual="0" offset="0"/>
        </Struct>
      </CastXML>""")


def test_using_enum_reads_inherited_candidates_without_clang(tmp_path: Path) -> None:
    header = tmp_path / "public.hpp"
    root = _enum_using_root(header)
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert fields.enum_using_bindings == {
        "Base": {
            "": "record",
            "active": "public:Mode::active",
            "idle": "public:Mode::idle",
        },
        "Derived": {
            "": "record",
            "active": "",
            "idle": "",
            "field": "",
            "Local": "",
            "local_value": "",
        },
    }
    root.set("format", "1.4.1")
    legacy = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert legacy.enum_using_bindings is None


@pytest.mark.parametrize(
    ("element", "attribute", "value"),
    [
        ("CastXML", "format", "1.invalid.0"),
        ("CastXML", "format", "2.5.0"),
        ("base", "incomplete", "1"),
        ("base", "members", "missing"),
        ("base", "usings", "active missing"),
        ("field", "name", ""),
        ("using", "type", "missing"),
        ("using", "access", ""),
        ("mode", "name", ""),
    ],
)
def test_incomplete_using_enum_scope_retains_clang_evidence(
    tmp_path: Path, element: str, attribute: str, value: str
) -> None:
    header = tmp_path / "public.hpp"
    root = _enum_using_root(header)
    target = root if element == "CastXML" else root.find(f"./*[@id='{element}']")
    assert target is not None
    target.set(attribute, value)
    owner = "Derived" if element == "field" else "Base"
    root.set(
        SEMANTICS_ATTR,
        json.dumps(
            {
                "enum_using_rows": {
                    owner: [
                        ["", "record", str(header)],
                        ["sidecar", "public:Old::sidecar", str(header)],
                    ],
                }
            }
        ),
    )
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert fields.enum_using_bindings is not None
    assert fields.enum_using_bindings[owner] == {
        "": "record",
        "sidecar": "public:Old::sidecar",
    }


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


@pytest.mark.parametrize(
    ("returns", "argument", "noexcept", "fallback", "expected"),
    [
        ("qualified", "int", "1", None, "long (*)(int) noexcept"),
        ("qualified", "int", "dependent", None, None),
        ("qualified", "int", "dependent", "long (*)(int)", "long (*)(int)"),
        ("int", "qualified", None, None, "int (*)(long)"),
        ("qualified", "arg_ptr", None, None, "long (*)(int*)"),
        ("qualified", "record", None, None, None),
    ],
)
def test_callback_result_reads_native_pack_indices_and_noexcept(
    tmp_path: Path,
    returns: str,
    argument: str,
    noexcept: str | None,
    fallback: str | None,
    expected: str | None,
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <FundamentalType id="long" name="long int" size="64" align="64"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <PointerType id="arg_ptr" type="int" size="64" align="64"/>
        <Struct id="record" name="Record" context="global" file="f" line="1"/>
        <PackIndexingType id="selected" type="long"/>
        <Typedef id="alias" name="Selected" type="selected" context="global" file="f" line="1"/>
        <ElaboratedType id="qualified" type="alias"/>
        <FunctionType id="callback" returns="{returns}" calling_convention="cdecl">
          <Argument type="{argument}"/>
        </FunctionType>
        <PointerType id="ptr" type="callback" size="64" align="64"/>
        <Function id="fn" name="factory" returns="ptr" language_linkage="C" context="global" file="f" line="2"/>
      </CastXML>""")
    if noexcept is not None:
        callback = root.find("./FunctionType")
        assert callback is not None
        callback.set("noexcept", noexcept)
    if fallback is not None:
        root.set(PACK_CALLBACK_RETURNS_ATTR, json.dumps({"factory": fallback}))
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    (fn,) = parser.parse_functions()
    assert fn.resolved_pack_index_return == expected


@pytest.mark.parametrize(
    ("ref", "noexcept", "suffix"),
    [("lvalue", "", " const &"), ("rvalue", 'noexcept="1"', " const && noexcept")],
)
def test_pack_selection_preserves_member_callback_signature(
    tmp_path: Path, ref: str, noexcept: str, suffix: str
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <Struct id="owner" name="Owner" context="global" file="f" line="1"/>
        <FundamentalType id="ret" name="long int" size="64" align="64"/>
        <FundamentalType id="arg" name="short int" size="16" align="16"/>
        <MethodType id="method" basetype="owner" returns="ret" const="1"
          calling_convention="cdecl" ref_qualifier="{ref}" {noexcept}>
          <Argument type="arg"/>
        </MethodType>
        <PointerType id="member_ptr" type="method" size="128" align="64"/>
        <PackIndexingType id="pick" type="member_ptr"/>
        <Typedef id="selected" name="Selected" type="pick" context="global" file="f" line="2"/>
        <Function id="fn" name="select_member" returns="selected" language_linkage="C"
          context="global" file="f" line="3"/>
      </CastXML>""")
    parser = _CastxmlParser(root, set(), set(), [str(header)], no_binary_evidence=True)
    (fn,) = parser.parse_functions()
    assert fn.resolved_pack_index_return == f"long (Owner::*)(short){suffix}"


def test_concrete_aggregate_keeps_group_shape_and_absolute_offsets(
    tmp_path: Path,
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <FundamentalType id="char" name="char" size="8" align="8"/>
        <ClassTemplate id="grant" name="Grant" context="global" file="f" line="1"/>
        <Struct id="owner" name="Owner" members="outer tail" size="96" align="32"
          context="global" file="f" line="2" friend_templates="grant"/>
        <Field id="outer" name="" type="union" context="owner" offset="32"/>
        <Field id="tail" name="tail" type="char" context="owner" offset="64"/>
        <Union id="union" members="inner twin" context="owner" size="32" align="32"/>
        <Field id="inner" name="" type="struct" context="union" offset="0"/>
        <Field id="twin" name="twin" type="char" context="union" offset="0"/>
        <Struct id="struct" members="payload" context="union" size="32" align="32"/>
        <Field id="payload" name="payload" type="int" context="struct" offset="0" bits="7"/>
      </CastXML>""")
    parser = _CastxmlParser(root, set(), set(), [str(header)])
    (record,) = parser.parse_types()
    assert record.cxx_friend_templates == ("Grant",)
    assert [(f.name, f.offset_bits) for f in record.fields] == [
        ("payload", 32),
        ("twin", 32),
        ("tail", 64),
    ]
    groups = record.anonymous_aggregates or {}
    assert {name: group.kind for name, group in groups.items()} == {
        "payload": "union",
        "payload/payload": "struct",
    }
    assert groups["payload/payload"].members[0].bitfield_bits == 7


@pytest.mark.parametrize(
    ("condition", "argument", "argument_key"),
    [
        (
            "C<T>",
            "typename ::std::enable_if<C<T>, void>::type",
            "std::enable_if_t<C<type-param-0>>",
        ),
        (
            "D<T>",
            "std::enable_if_t<D<T>, int>",
            "std::enable_if_t<D<type-param-0>, int>",
        ),
    ],
)
def test_template_pattern_keeps_written_definition_and_scope(
    tmp_path: Path, condition: str, argument: str, argument_key: str
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML template_definitions="1">
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <Namespace id="api" name="api" context="global"/>
        <Concept id="concept" name="Acceptable" context="api"/>
        <ClassTemplate id="primary" name="Owner" context="api" file="f" line="1">
          <Definition kind="class" friend_templates="missing"/>
        </ClassTemplate>
        <ClassTemplatePartialSpecialization id="partial" template="primary" context="api" file="f" line="2">
          <TemplateParameter kind="type" name="T" concept="concept" declaration="Acceptable T"/>
          <TemplateArgument spelling="{argument.replace("<", "&lt;")}"/>
          <Constraint expression="{condition.replace("<", "&lt;")}"/>
          <Definition kind="struct" friend_templates="primary">
            <PatternBase type_spelling="Plain&lt;T&gt;" access="public"/>
            <PatternBase type_spelling="Virtual&lt;T&gt;" access="public" virtual="1"/>
            <PatternField name="bits" type_spelling="unsigned int" bit_width="7" access="public"/>
            <PatternField name="dependent" type_spelling="T" bit_width="sizeof(T)" access="private"/>
            <PatternField name="named" type_spelling="Named" access="public">
              <Definition kind="struct">
                <PatternField name="payload" type_spelling="T" access="public"/>
              </Definition>
            </PatternField>
            <PatternField type_spelling="" access="public">
              <Definition kind="union">
                <PatternField type_spelling="" access="public">
                  <Definition kind="struct">
                    <PatternField name="inner" type_spelling="T" access="public"/>
                  </Definition>
                </PatternField>
                <PatternField name="other" type_spelling="int" access="public"/>
              </Definition>
            </PatternField>
            <PatternField type_spelling="" access="public"><Definition kind="union"/></PatternField>
          </Definition>
        </ClassTemplatePartialSpecialization>
      </CastXML>""")
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    primary, pattern = fields.types
    expected_name = f"api::Owner<{argument_key}> requires (api::Acceptable: Acceptable type-param-0 && {condition.replace('T', 'type-param-0')})"
    assert pattern.qualified_name == expected_name
    assert primary.cxx_friend_templates is None
    assert pattern.cxx_friend_templates == ("api::Owner",)
    assert pattern.bases == ["Plain<type-param-0>"]
    assert pattern.virtual_bases == ["Virtual<type-param-0>"]
    assert [
        (f.name, f.type, f.is_bitfield, f.bitfield_bits) for f in pattern.fields
    ] == [
        ("bits", "unsigned int", True, 7),
        ("dependent", "type-param-0", True, None),
        ("named", "Named", False, None),
        ("inner", "type-param-0", False, None),
        ("other", "int", False, None),
    ]
    assert {
        name: group.kind for name, group in (pattern.anonymous_aggregates or {}).items()
    } == {
        "inner": "union",
        "inner/inner": "struct",
    }
    assert [m.type for m in (pattern.embedded_aggregates or {})["named"].members] == [
        "type-param-0"
    ]
    snapshot = AbiSnapshot(
        library="example",
        version="1",
        from_headers=True,
        types=list(fields.types),
        castxml_source_contracts=fields.castxml_source_contracts,
    )
    apply_provenance(snapshot)
    assert {record.origin for record in snapshot.declarations.types} == {
        ScopeOrigin.PUBLIC_HEADER
    }
    apply_provenance(snapshot, [tmp_path / "another" / "consumer.hpp"])
    assert {record.origin for record in snapshot.declarations.types} == {
        ScopeOrigin.PRIVATE_HEADER
    }


@pytest.mark.parametrize(
    ("primary_id", "access", "argument", "parameter"),
    [
        ("missing", "public", "T *", ""),
        ("primary", "private", "T *", ""),
        ("primary", "public", "", ""),
        (
            "primary",
            "public",
            "T *",
            '<TemplateParameter kind="type" name="T" concept="missing"/>',
        ),
    ],
)
def test_unconfirmed_partial_pattern_does_not_create_a_declaration(
    tmp_path: Path,
    primary_id: str,
    access: str,
    argument: str,
    parameter: str,
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML template_definitions="1">
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <ClassTemplate id="primary" name="Owner" context="global" file="f" line="1">
          <Definition kind="class" friend_templates=""/>
        </ClassTemplate>
        <ClassTemplatePartialSpecialization id="partial" template="{primary_id}"
          access="{access}" context="global" file="f" line="2">
          {parameter}
          <TemplateArgument spelling="{argument}"/>
          <Definition kind="struct" friend_templates=""/>
        </ClassTemplatePartialSpecialization>
      </CastXML>""")
    fields = read_header_ast(
        _CastxmlParser(root, set(), set(), [str(header)]), "castxml"
    )
    assert [(r.name, r.kind, r.cxx_friend_templates) for r in fields.types] == [
        ("Owner", "class", ()),
    ]


@pytest.mark.parametrize("with_ir", [False, True])
def test_hybrid_keeps_one_template_pattern_inventory(with_ir: bool) -> None:
    from abicheck.model import Fact, RecordType
    from abicheck.model.castxml_source_contract import PATTERN_INVENTORY
    from abicheck.model.identity import entity_id_for_type
    from abicheck.model.occurrence import OccurrenceId
    from abicheck.model.semantic_ir import CanonicalEntity, SemanticIR
    from abicheck.workflows.dump.hybrid_merge import merge_snapshots

    def occurrence(name: str) -> OccurrenceId:
        return OccurrenceId(entity_id_for_type((), name))

    native_key = occurrence("Box<type-param-0 *>")
    clang_key = occurrence("Box<type-parameter-0-0 *>")
    native = RecordType(
        native_key.entity_id.leaf_name,
        "struct",
        is_template_pattern=True,
        entity_id=native_key.entity_id,
    )
    clang = RecordType(
        clang_key.entity_id.leaf_name,
        "struct",
        is_template_pattern=True,
        entity_id=clang_key.entity_id,
    )
    concrete_key = occurrence("Concrete")
    concrete = RecordType("Concrete", "struct", entity_id=concrete_key.entity_id)
    xml_snapshot = AbiSnapshot(
        library="example",
        version="1",
        from_headers=True,
        types=[native, concrete],
        castxml_source_contracts={PATTERN_INVENTORY: "1", "other": "evidence"},
        semantic_ir=SemanticIR(
            {
                native_key: CanonicalEntity(
                    canonical_spelling=Fact.present(native.name)
                ),
                concrete_key: CanonicalEntity(
                    canonical_spelling=Fact.present(concrete.name)
                ),
            }
        )
        if with_ir
        else None,
    )
    clang_snapshot = AbiSnapshot(
        library="example",
        version="1",
        from_headers=True,
        types=[clang],
        semantic_ir=SemanticIR(
            {
                clang_key: CanonicalEntity(canonical_spelling=Fact.present(clang.name)),
            }
        )
        if with_ir
        else None,
    )
    merged = merge_snapshots(xml_snapshot, clang_snapshot)
    assert [rec.name for rec in merged.declarations.types] == [
        concrete.name,
        clang.name,
    ]
    assert merged.castxml_source_contracts == {"other": "evidence"}
    assert xml_snapshot.castxml_source_contracts == {
        PATTERN_INVENTORY: "1",
        "other": "evidence",
    }
    if with_ir:
        assert merged.canonical_ir is not None
        assert set(merged.canonical_ir.occurrences) == {concrete_key, clang_key}
