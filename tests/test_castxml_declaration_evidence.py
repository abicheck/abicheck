# SPDX-License-Identifier: Apache-2.0
"""Native XML fields are public, unambiguous and comparable on both sides."""

from __future__ import annotations

import pytest

from abicheck.compare.castxml_source_contracts import diff_castxml_source_contracts
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.source_contracts import (
    SOURCE_CONTRACTS,
    mark_source_contracts,
)
from abicheck.extract.headers.castxml.template_evidence import NATIVE_TEMPLATE_EVIDENCE
from abicheck.model import AbiSnapshot
from abicheck.storage.castxml_xml import parse_castxml_text


def _parser(body: str, *exports: str) -> _CastxmlParser:
    root = parse_castxml_text(f"""<CastXML>
      <File id="f" name="/include/api.hpp"/>
      <File id="other" name="/internal/detail.hpp"/>
      <Namespace id="ns" name="api"/>
      <FundamentalType id="i" name="int" size="32" align="32"/>
      {body}</CastXML>""")
    mark_source_contracts(root, (SOURCE_CONTRACTS,))
    root.set(NATIVE_TEMPLATE_EVIDENCE, "1")
    return _CastxmlParser(root, set(exports), set(), ["/include/api.hpp"], is_cxx=True)


def _snapshot(body: str) -> AbiSnapshot:
    return AbiSnapshot(
        library="api",
        version="1",
        from_headers=True,
        castxml_source_contracts=_parser(body).parse_castxml_source_contracts(),
    )


@pytest.mark.parametrize("binding", ["weak", "weak_import"])
def test_weak_declarations_need_two_public_observations(binding: str) -> None:
    fn = '<Function name="call" context="ns" file="f" line="1" language_linkage="C" symbol="call" />'
    weak = fn.replace("/>", f'{binding}="1" />')
    old, new = _snapshot(fn), _snapshot(weak)
    (change,) = diff_castxml_source_contracts(old, new)
    assert (change.kind.value, change.symbol, change.new_value) == (
        "declaration_weak_changed",
        "api::call()",
        binding,
    )
    for unknown in ("", weak.replace('file="f"', 'file="other"'), fn + weak):
        assert not diff_castxml_source_contracts(old, _snapshot(unknown))


@pytest.mark.parametrize(
    "tag,variants",
    [
        ("Constructor", ("_ZN3api1XC1Ev", "_ZN3api1XC2Ev")),
        ("Destructor", ("_ZN3api1XD0Ev", "_ZN3api1XD1Ev", "_ZN3api1XD2Ev")),
    ],
)
def test_special_member_matches_any_variant_as_one_declaration(
    tag: str, variants: tuple[str, ...]
) -> None:
    body = f"""<Struct id="rec" name="X" file="f" line="1" context="ns" members="fn"/>
        <{tag} id="fn" name="X" context="rec" file="f" line="2" access="public"
          symbol_variants="{" ".join(variants)}"/>"""
    for exported in (*variants, "unrelated"):
        parser = _parser(body, exported)
        (member,) = parser.parse_functions()
        assert parser.export_lookups[id(member)].candidates == variants
        assert member.binary_exported_fact.value is (exported in variants)
        assert member.constexpr_function_fact.value is False

    declared = body.replace("symbol_variants=", 'constexpr="1" symbol_variants=')
    (member,) = _parser(declared, variants[0]).parse_functions()
    assert member.constexpr_function_fact.value is True


def test_explicit_assembly_label_is_not_rebound_to_a_different_export() -> None:
    body = """<Function name="call" id="fn" file="f" line="2" returns="i"
          language_linkage="C" asm_label="real" symbol="real" mangled="real"/>
        <Variable name="value" id="var" file="f" line="3" type="i"
          language_linkage="C" asm_label="actual" symbol="actual" mangled="actual"/>"""
    parser = _parser(body, "call", "value")
    (fn,) = parser.parse_functions()
    (var,) = parser.parse_variables()
    assert (fn.mangled, var.mangled) == ("real", "actual")
    assert not fn.binary_exported_fact.value
    assert not var.binary_exported_fact.value
    old = _snapshot(body)
    same = _snapshot(
        body.replace('asm_label="real"', "").replace('asm_label="actual"', "")
    )
    assert not diff_castxml_source_contracts(old, same)


def test_template_type_references_are_resolved_and_parameter_levels_are_distinct() -> (
    None
):
    parser = _parser("""<FunctionTemplate name="f" context="ns" file="f" line="1" type_spelling="T (T)">
       <TemplateParameter kind="type" name="T" default_type="i"/>
       <Argument type_spelling="T" parameter_depth="0" parameter_index="0"/>
       </FunctionTemplate>
       <ClassTemplate name="Outer" context="ns" file="f" line="2">
         <TemplateParameter kind="type" name="X"/>
         <Method name="method" consteval="1">
           <TemplateParameter kind="type" name="Y"/>
           <Argument type_spelling="X" parameter_depth="0" parameter_index="0"/>
           <Argument type_spelling="Y" parameter_depth="1" parameter_index="0"/>
         </Method>
       </ClassTemplate>
       <VarTemplate name="amount" id="v" context="ns" file="f" line="3"/>
       <Variable template="v" name="amount" context="ns" file="f" line="4"
         written_name="amount&lt;int&gt;" instantiation="explicit-specialization" initialized_value="4"/>""")
    defaults = parser.native_template_defaults()
    assert defaults and defaults["function api::f(type-param-0 (type-param-0))"] == (
        "int",
    )
    rows = parser.parse_castxml_source_contracts()
    assert rows is not None
    assert (
        rows["immediate api::Outer::method(type-param-0, type-param-1-0)"]
        == "consteval"
    )
    assert "specialization api::amount<int>" in rows


def test_aggregate_loss_requires_a_known_complete_public_record() -> None:
    record = '<Struct context="ns" name="Pair" file="f" line="1" aggregate="1"/>'
    old = _snapshot(record)
    for replacement in (
        "",
        'incomplete="1" aggregate="0"',
        'access="private" aggregate="0"',
        'aggregate="unknown"',
    ):
        assert not diff_castxml_source_contracts(
            old, _snapshot(record.replace('aggregate="1"', replacement))
        )


def test_member_defaults_respect_access_and_skip_local_templates() -> None:
    parser = _parser("""
      <Class name="A" id="a" context="ns" file="f" line="1"/>
      <Struct name="Hidden" id="b" context="a" access="private" file="f" line="2"/>
      <TypeAliasTemplate name="Public" context="a" access="public" file="f" line="3">
        <TemplateParameter name="T" default="int"/>
      </TypeAliasTemplate>
      <TypeAliasTemplate name="Secret" context="a" access="private" file="f" line="4"/>
      <ClassTemplate name="Nested" context="b" access="public" file="f" line="5"/>
      <Function id="local" name="local" context="ns" file="f" line="6"/>
      <ClassTemplate name="Inside" context="local" file="f" line="7"/>
    """)
    assert parser.native_template_defaults() == {"alias api::A::Public": ("int",)}
