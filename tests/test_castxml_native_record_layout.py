# SPDX-License-Identifier: Apache-2.0
"""Native CastXML layout is used by the public snapshot comparison workflow."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.extract.headers.castxml.context import CastxmlParserContext
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.return_by_value import parameter_call_trait
from abicheck.model import AbiSnapshot, FactStatus, RecordType
from abicheck.serialization import load_snapshot
from abicheck.storage.castxml_xml import parse_castxml_text
from abicheck.storage.native_record_layout import NATIVE_RECORD_LAYOUT
from abicheck.storage.snapshot_codec import save_snapshot


def _snapshot(
    path: Path,
    *,
    abi: str = "itanium",
    virtual: int | None = 16,
    thunk: int = 8,
    second: str = "copy",
    primary: int = 0,
    passing: str = "cannot-pass-in-registers",
    native: bool = True,
    valid: bool = True,
    xml_edit: tuple[str, str] = ("", ""),
) -> AbiSnapshot:
    virtual_node = (
        f'<VirtualBase type="base" offset="{virtual}"/>' if virtual is not None else ""
    )
    virtual_flag = int(virtual is not None)
    extension = (
        f"""
      {virtual_node}
      <VTable abi="{abi}" index="0" address_point="2">
        <AddressPoint type="record" offset="{primary}"/>
        <VTableSlot index="-2" kind="offset-to-top" value="0"/>
        <VTableSlot index="0" kind="function" target="clone"/>
      </VTable>
      <VTable abi="{abi}" index="1" address_point="2">
        <AddressPoint type="base" offset="8"/>
        <VTableSlot index="-2" kind="offset-to-top" value="-8"/>
        <VTableSlot index="0" kind="function" target="{second}" return_adjustment="{thunk}"/>
      </VTable>"""
        if native
        else ""
    )
    traits = (
        f'dsize="{48 if valid else 512}" trivially_copyable="0" arg_passing="{passing}"'
        if native
        else ""
    )
    xml = f"""
      <CastXML>
        <File id="f" name="{path.with_suffix(".hpp")}"/>
        <Namespace id="global" name="::"/>
        <FundamentalType id="scalar" name="int" size="32" align="32"/>
        <Struct id="base" name="Base" context="global" file="f" line="2" size="32" align="32"/>
        <Struct id="record" name="Owner" context="global" file="f" line="3"
          size="64" align="32" members="clone copy" {traits}>
          <Base type="base" access="public" virtual="{virtual_flag}"/>
          {extension}
        </Struct>
        <Method id="clone" name="clone" context="record" access="public" virtual="1"
          mangled="_ZN5Owner5cloneEv" returns="scalar" file="f" line="4"/>
        <Method id="copy" name="copy" context="record" access="public" virtual="1"
          mangled="_ZN5Owner4copyEv" returns="scalar" file="f" line="5"/>
        <Typedef id="alias" name="Alias" type="record" context="global" file="f" line="6"/>
        <PointerType id="ptr" type="alias" size="64" align="64"/>
        <Function id="fn" name="consume" language_linkage="C" returns="scalar"
          context="global" file="f" line="7">
          <Argument type="alias"/><Argument type="ptr"/>
        </Function>
      </CastXML>"""
    old_xml, new_xml = xml_edit
    root = parse_castxml_text(xml.replace(old_xml, new_xml))
    parser = _CastxmlParser(
        root, set(), set(), [str(path.with_suffix(".hpp"))], no_binary_evidence=True
    )
    snap = AbiSnapshot(
        library="sample",
        version=path.stem,
        from_headers=True,
        ast_producer="castxml",
        types=parser.parse_types(),
        functions=parser.parse_functions(),
    )
    save_snapshot(snap, path)
    return load_snapshot(path)


def _owner(snapshot: AbiSnapshot) -> RecordType:
    return next(
        record for record in snapshot.declarations.types if record.name == "Owner"
    )


def test_native_data_size_feeds_layout_comparison_when_no_virtual_base(
    tmp_path: Path,
) -> None:
    native = _owner(_snapshot(tmp_path / "native.json", virtual=None))
    legacy = _owner(_snapshot(tmp_path / "legacy.json", virtual=None, native=False))
    assert native.data_size_bits == 48
    assert legacy.data_size_bits is None


@pytest.mark.parametrize(("deleted", "expected"), [("1", None), ("0", 40)])
def test_deleted_copy_keeps_compiler_specific_data_size_out_of_tail_padding(
    tmp_path: Path,
    deleted: str,
    expected: int | None,
) -> None:
    header = tmp_path / "public.hpp"
    root = parse_castxml_text(f"""
      <CastXML>
        <File id="f" name="{header}"/>
        <Namespace id="global" name="::"/>
        <Struct id="record" name="DeletedCopy" context="global" members="copy a b"
          file="f" line="1" size="64" align="32" dsize="40"/>
        <Constructor id="copy" name="DeletedCopy" context="record" deleted="{deleted}"
          access="public" file="f" line="1"/>
        <Field id="a" name="a" context="record" access="public" type="int" offset="0"/>
        <Field id="b" name="b" context="record" access="public" type="char" offset="32"/>
        <FundamentalType id="int" name="int" size="32" align="32"/>
        <FundamentalType id="char" name="char" size="8" align="8"/>
      </CastXML>""")
    (record,) = _CastxmlParser(root, set(), set(), [str(header)]).parse_types()
    assert record.native_record_layout is not None
    assert record.native_record_layout.data_size_bits == 40
    assert record.data_size_bits == expected


def test_multiple_primary_address_offsets_do_not_assert_a_unique_vptr(
    tmp_path: Path,
) -> None:
    point = '<AddressPoint type="record" offset="0"/>'
    secondary = '<AddressPoint type="base" offset="8"/>'
    record = _owner(
        _snapshot(tmp_path / "ambiguous.json", xml_edit=(point, point + secondary))
    )
    assert record.native_record_layout is not None
    assert record.native_record_layout.vtable_groups[0].points == (
        ("Owner", 0),
        ("Base", 8),
    )
    assert record.vptr_offset_bits_fact.status is FactStatus.PARTIAL


def test_cyclic_alias_does_not_get_a_by_value_record_trait() -> None:
    root = parse_castxml_text("""
      <CastXML>
        <Typedef id="a" name="A" type="b"/>
        <ElaboratedType id="b" type="a"/>
        <Struct id="record" name="Record" arg_passing="can-pass-in-registers"/>
      </CastXML>""")
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    assert parameter_call_trait(ctx, "a", ("Record",)) is None
    trait = parameter_call_trait(ctx, "record", ("Record",))
    assert trait is not None and trait.value is True


@pytest.mark.parametrize("abi", ["itanium", "microsoft"])
@pytest.mark.parametrize(
    "passing,eligible",
    [
        ("can-pass-in-registers", True),
        ("cannot-pass-in-registers", False),
        ("never-pass-in-registers", False),
    ],
)
def test_native_layout_roundtrips_offsets_slots_and_argument_traits(
    tmp_path: Path,
    abi: str,
    passing: str,
    eligible: bool,
) -> None:
    snap = _snapshot(tmp_path / "native.json", abi=abi, passing=passing)
    owner = _owner(snap)
    assert (
        owner.data_size_bits is None
    )  # The complete-object size includes a virtual base.
    assert owner.is_trivially_copyable is False
    assert owner.trivial_for_calls is eligible
    assert owner.vptr_offset_bits_fact.value == 0
    assert owner.vptr_offset_bits_fact.is_present
    layout = owner.native_record_layout
    assert layout is not None
    assert layout.argument_passing == passing
    assert layout.data_size_bits == 48
    assert layout.virtual_base_offsets_bits == (("Base", 128),)
    first, second = layout.vtable_groups
    assert (first.abi, first.table_index, first.address_point) == (abi, 0, 2)
    assert second.points == (("Base", 8),)
    assert second.slots[0].values == (("value", -8),)
    assert second.slots[1].target == "_ZN5Owner4copyEv"
    assert second.slots[1].values == (("return_adjustment", 8),)
    by_value, pointer = snap.function_map["consume"].params
    assert by_value.trivial_for_calls_fact is not None
    assert by_value.trivial_for_calls_fact.value is eligible
    assert pointer.trivial_for_calls_fact is None


@pytest.mark.parametrize(
    ("abi", "changed", "expected"),
    [
        ("itanium", {"virtual": 24}, {"virtual_base_offset_changed"}),
        ("itanium", {"thunk": 24}, {"secondary_vtable_group_changed"}),
        ("microsoft", {"second": "clone"}, {"secondary_vtable_group_changed"}),
        ("itanium", {"primary": 8}, {"type_vtable_changed"}),
        ("microsoft", {}, set()),
    ],
)
def test_compare_native_layout_only_when_both_snapshots_supply_it(
    tmp_path: Path,
    abi: str,
    changed: dict[str, int | str],
    expected: set[str],
) -> None:
    old = _snapshot(tmp_path / "old.json", abi=abi)
    new = _snapshot(tmp_path / "new.json", abi=abi, **changed)
    legacy = _snapshot(tmp_path / "legacy.json", native=False)
    kinds = {
        "virtual_base_offset_changed",
        "secondary_vtable_group_changed",
        "type_vtable_changed",
    }

    def findings(before: AbiSnapshot, after: AbiSnapshot) -> set[str]:
        return {
            c.kind.value
            for c in compare(before, after).changes
            if c.kind.value in kinds
        }

    assert findings(old, new) == expected
    assert findings(legacy, new) == set()
    assert findings(new, legacy) == set()


def test_invalid_native_layout_leaves_legacy_facts_available(tmp_path: Path) -> None:
    snap = _snapshot(
        tmp_path / "invalid.json", second="missing", passing="invalid", valid=False
    )
    owner = _owner(snap)
    assert owner.data_size_bits is None
    assert owner.trivial_for_calls is None
    assert owner.vptr_offset_bits_fact.status is FactStatus.PARTIAL
    assert owner.native_record_layout is not None
    assert owner.native_record_layout.virtual_base_offsets_bits == (("Base", 128),)
    assert owner.native_record_layout.vtable_groups == ()


@pytest.mark.parametrize(
    ("old_xml", "new_xml", "kept"),
    [
        ('index="1" address_point', 'index="0" address_point', (True, False)),
        ('mangled="_ZN5Owner4copyEv"', 'mangled=""', (True, False)),
        ('<VirtualBase type="base"', '<VirtualBase type="missing"', (False, True)),
        (
            '<VirtualBase type="base" offset="16"',
            '<VirtualBase type="base" offset="-1"',
            (False, True),
        ),
    ],
)
def test_malformed_native_subinventory_preserves_other_facts(
    tmp_path: Path,
    old_xml: str,
    new_xml: str,
    kept: tuple[bool, bool],
) -> None:
    record = _owner(_snapshot(tmp_path / "mixed.json", xml_edit=(old_xml, new_xml)))
    layout = record.native_record_layout
    assert layout is not None
    assert (bool(layout.virtual_base_offsets_bits), bool(layout.vtable_groups)) == kept
    assert layout.argument_passing == "cannot-pass-in-registers"


def test_incomplete_record_has_no_native_layout(tmp_path: Path) -> None:
    record = _owner(
        _snapshot(
            tmp_path / "incomplete.json",
            xml_edit=('members="clone copy"', 'members="clone copy" incomplete="1"'),
        )
    )
    assert (
        record.native_record_layout,
        record.data_size_bits,
        record.trivial_for_calls,
    ) == (None, None, None)


def test_unlike_vtable_abis_and_unknown_virtual_offsets_do_not_report_layout_drift(
    tmp_path: Path,
) -> None:
    old = _snapshot(tmp_path / "old.json")
    new = _snapshot(tmp_path / "new.json", abi="microsoft", virtual=None, thunk=16)
    kinds = {c.kind.value for c in compare(old, new).changes}
    assert "type_base_changed" in kinds or "type_base_virtual_changed" in kinds
    assert kinds.isdisjoint(
        {"secondary_vtable_group_changed", "virtual_base_offset_changed"}
    )


@pytest.mark.parametrize(
    "value",
    [
        [],
        {"Owner": ["invalid", [], [], 48]},
        {"Owner": [None, None, [], 48]},
        {"Owner": [None, [["Base", "128"]], [], 48]},
        {"Owner": [None, [], [["itanium", True, 2, [], []]], 48]},
        {
            "Owner": [
                None,
                [],
                [["itanium", 0, 2, [], [["invalid", "function", "f", []]]]],
                48,
            ]
        },
        {
            "Owner": [
                None,
                [],
                [["microsoft", 0, 1, [], [[0, "function", "f", [["unknown", 2]]]]]],
                48,
            ]
        },
    ],
)
def test_malformed_snapshot_layout_is_rejected(value: object) -> None:
    with pytest.raises(TypeError, match="native"):
        NATIVE_RECORD_LAYOUT.decode(value)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("triple", "abi"),
    [
        ("x86_64-unknown-linux-gnu", "itanium"),
        ("x86_64-pc-windows-msvc", "microsoft"),
    ],
)
def test_real_castxml_reports_secondary_covariant_thunk(
    tmp_path: Path,
    triple: str,
    abi: str,
) -> None:
    castxml = shutil.which("castxml")
    if castxml is None:
        pytest.skip("needs CastXML")
    help_text = subprocess.check_output(
        [castxml, "--help"], text=True, stderr=subprocess.STDOUT
    )
    if "--castxml-interface=1" not in help_text:
        pytest.skip("requires CastXML native interface output")
    header = tmp_path / "sample.hpp"
    header.write_text("""
      struct Left { virtual Left* clone(); };
      struct Right { virtual Right* copy(); };
      struct Owner : Left, Right {
        Owner* clone() override;
        Owner* copy() override;
      };
    """)
    xml = subprocess.check_output(
        [
            castxml,
            "--castxml-output=1",
            "--castxml-interface=1",
            f"--target={triple}",
            "-std=c++17",
            "-x",
            "c++",
            str(header),
            "-o",
            "-",
        ],
        text=True,
    )
    root = parse_castxml_text(xml)
    if not root.findall(".//VTable"):
        pytest.skip("requires CastXML built against Clang 19 or newer")
    parser = _CastxmlParser(root, set(), set(), [str(header)])
    owner = next(record for record in parser.parse_types() if record.name == "Owner")
    layout = owner.native_record_layout
    assert layout is not None
    primary, secondary = layout.vtable_groups
    assert primary.abi == secondary.abi == abi
    assert {offset for _, offset in secondary.points} == {8}
    assert any(("return_adjustment", 8) in slot.values for slot in secondary.slots)
