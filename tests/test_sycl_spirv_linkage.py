# SPDX-License-Identifier: Apache-2.0
"""Coverage for reachable SPIR-V linkage and alternate device-image providers."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest
from _abicheck_subprocess import abicheck_command

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.compare.sycl_linkage import compare_sycl_linkage
from abicheck.extract.sycl_spirv_linkage import read_kernel_linkage
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata
from abiforge.run.sycl_global_linkage import module


def _instruction(op: int, *args: int) -> tuple[int, ...]:
    return ((len(args) + 1) << 16 | op, *args)


def _name(value: str) -> tuple[int, ...]:
    data = value.encode("ascii") + b"\0"
    data += b"\0" * (-len(data) % 4)
    return struct.unpack(f"<{len(data) // 4}I", data)


@pytest.mark.integration
def test_standalone_global_linkage_live_and_stored(tmp_path: Path):
    assembler = shutil.which("spirv-as")
    if not assembler:
        pytest.skip("requires spirv-as")
    validator = shutil.which("spirv-val")
    checker = abicheck_command()
    snapshots = []
    modules = []
    for side, bits, untyped in (("old", 32, False), ("new", 64, True)):
        assembly = tmp_path / f"{side}.spvasm"
        device = tmp_path / f"{side}.spv"
        snapshot = tmp_path / f"{side}.json"
        assembly.write_text(module(bits=bits, untyped=untyped))
        subprocess.run([assembler, assembly, "-o", device], check=True)
        if validator:
            subprocess.run([validator, device], check=True)
        subprocess.run([*checker, "dump", device, "-o", snapshot], check=True)
        snapshots.append(snapshot)
        modules.append(device)
    for mode, pair in (("live", modules), ("stored", snapshots)):
        output = tmp_path / f"{mode}.json"
        result = subprocess.run(
            [*checker, "compare", *pair, "-o", f"json={output}"], check=False
        )
        assert result.returncode == 4
        findings = json.loads(output.read_text())["changes"]
        assert [(c["kind"], c["symbol"]) for c in findings] == [
            ("var_type_changed", "runtime_table")
        ]
    legacy = json.loads(snapshots[0].read_text())
    binary = legacy["sections"]["binary"]["extensions"]["abicheck.standalone_spirv"]
    assert binary.pop("global_imports") == {"runtime_table": "i32 storage=5"}
    assert binary.pop("global_exports") == {}
    no_global_evidence = tmp_path / "legacy.json"
    no_global_evidence.write_text(json.dumps(legacy))
    compare = subprocess.run(
        [*checker, "compare", no_global_evidence, snapshots[1]], check=False
    )
    assert compare.returncode == 0


def _spirv(order: str, *, linked: bool) -> bytes:
    instruction = _instruction
    words = (
        0x07230203,
        0x00010000,
        0,
        64,
        0,
        *instruction(14, 2, 2),
        *instruction(15, 6, 10, *_name("calling_kernel")),
        *instruction(15, 6, 11, *_name("other_kernel")),
        *instruction(71, 13, 41, *_name("twice"), 0 if linked else 1),
        *instruction(71, 14, 41, *_name("unused_import"), 1),
        *instruction(54, 1, 10, 0, 2),
        *instruction(248, 20),
        *instruction(57, 1, 30, 12),
        *instruction(56),
        *instruction(54, 1, 11, 0, 2),
        *instruction(248, 21),
        *instruction(56),
        *instruction(54, 1, 12, 0, 2),
        *instruction(248, 22),
        *instruction(57, 1, 31, 13),
        *instruction(56),
        *instruction(54, 1, 13, 0, 2),
        *(instruction(248, 23) if linked else ()),
        *instruction(56),
        *instruction(54, 1, 14, 0, 2),
        *instruction(56),
    )
    return struct.pack(f"{order}{len(words)}I", *words)


@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("linked", [True, False])
def test_spirv_linkage_scopes_transitive_calls_to_the_reaching_kernel(order, linked):
    data = _spirv(order, linked=linked)
    result = read_kernel_linkage(data)
    assert result is not None
    assert result.entries == {"calling_kernel", "other_kernel"}
    assert result.exports == (["twice"] if linked else [])
    assert result.calls == {
        "calling_kernel": {
            "defined": ["twice"] if linked else [],
            "required": [] if linked else ["twice"],
        }
    }
    assert read_kernel_linkage(data[:-4]) is None


def _recursive_provider(
    *,
    bias: int = 0,
    floating: bool = False,
    forward_storage: int | None = 7,
    by_value_cycle: bool = False,
) -> bytes:
    result, value, record, pointer, prototype, function, parameter, label = range(
        bias + 1, bias + 9
    )
    instruction = _instruction
    forward = (
        instruction(39, pointer, forward_storage) if forward_storage is not None else ()
    )
    element = instruction(22, value, 32) if floating else instruction(21, value, 32, 0)
    words = (
        0x07230203,
        0x00010000,
        0,
        bias + 9,
        0,
        *instruction(14, 2, 2),
        *instruction(71, function, 41, *_name("twice"), 0),
        *instruction(21, result, 32, 0),
        *element,
        *forward,
        *instruction(30, record, value, record if by_value_cycle else pointer),
        *instruction(32, pointer, 7, record),
        *instruction(33, prototype, result, pointer),
        *instruction(54, result, function, 0, prototype),
        *instruction(55, pointer, parameter),
        *instruction(248, label),
        *instruction(56),
    )
    return struct.pack(f"<{len(words)}I", *words)


def test_recursive_device_signatures_compare_fields_independently_of_result_ids():
    original = read_kernel_linkage(_recursive_provider())
    renumbered = read_kernel_linkage(_recursive_provider(bias=120))
    replacement = read_kernel_linkage(_recursive_provider(floating=True, bias=200))
    assert original is not None and renumbered is not None and replacement is not None
    assert (
        original.export_signatures
        == renumbered.export_signatures
        == {"twice": "i32 (ptr64[7]<{i32, ref[-2]}>)"}
    )
    assert replacement.export_signatures == {"twice": "i32 (ptr64[7]<{f32, ref[-2]}>)"}


@pytest.mark.parametrize(
    "module",
    [
        _recursive_provider(forward_storage=None),
        _recursive_provider(forward_storage=5),
        _recursive_provider(by_value_cycle=True),
    ],
    ids=["missing_forward_pointer", "different_storage", "by_value_cycle"],
)
def test_invalid_recursive_signature_keeps_the_name_as_evidence(module):
    result = read_kernel_linkage(module)
    assert result is not None
    assert result.exports == ["twice"]
    assert result.export_signatures == {}


def _row(
    target,
    kernels,
    *,
    exports=(),
    declared=(),
    imports=None,
    calls=None,
    registered=None,
):
    return {
        "kernels": kernels,
        "exported_symbols": list(declared),
        "kernel_linkage": {
            "target": target,
            "registered": registered,
            "declared_imports": list(imports) if imports is not None else None,
            "exports": list(exports),
            "kernels": calls or {},
        },
    }


@pytest.mark.parametrize(
    ("companion", "reported"),
    [
        ([], True),
        ([_row("spir64", [], exports=("twice",))], False),
        ([_row("spir64", [], declared=("twice",))], False),
        (
            [
                _row(
                    "spir64",
                    [],
                    exports=("twice",),
                    declared=("twice",),
                    registered=True,
                )
            ],
            False,
        ),
        ([_row("spir64", [], exports=("twice",), registered=True)], True),
        ([_row("spir64", [], declared=("twice",), registered=True)], True),
        ([_row("spir64", [], exports=("twice",), registered=False)], True),
        ([_row("spir64", [], declared=("twice",), registered=False)], True),
        ([_row("spir64_x86_64", [], exports=("twice",))], True),
        ([_row("spir64", ["calling_kernel"])], False),
        ([{"kernel_arguments": {"target": "spir64", "arguments": None}}], False),
        ([{"kernel_arguments": {"target": "spir64_gen", "arguments": None}}], True),
        ([{}], False),
    ],
)
def test_removed_linked_definition_considers_providers_on_the_same_target(
    companion, reported
):
    old = _row(
        "spir64",
        ["calling_kernel", "other_kernel"],
        exports=("twice",),
        calls={"calling_kernel": {"defined": ["twice"], "required": []}},
    )
    new = _row(
        "spir64",
        ["calling_kernel", "other_kernel"],
        calls={"calling_kernel": {"defined": [], "required": ["twice"]}},
    )
    changes = compare_sycl_linkage([old], [new, *companion], set())
    assert [(c.kind, c.symbol, c.field_name) for c in changes] == (
        [(ChangeKind.SYCL_DEVICE_EXPORT_REMOVED, "twice", "calling_kernel on spir64")]
        if reported
        else []
    )
    assert compare_sycl_linkage([old], [new, *companion], {"twice"}) == []


def test_incomplete_image_inventory_leaves_device_linkage_undecided():
    old_row = _row(
        "spir64",
        ["kernel"],
        exports=("twice",),
        calls={"kernel": {"defined": ["twice"], "required": []}},
    )
    new_row = _row(
        "spir64",
        ["kernel"],
        calls={"kernel": {"defined": [], "required": ["twice"]}},
    )
    image = {"target": "spir64", "format": "SPIR-V", "section": "spir64"}
    old = ElfMetadata(sycl_kernel_requirements=[old_row], sycl_images=[image])
    new = ElfMetadata(sycl_kernel_requirements=[new_row], sycl_images=[image])
    assert [change.kind for change in compare_sycl_kernels(old, new)] == [
        ChangeKind.SYCL_DEVICE_EXPORT_REMOVED
    ]
    new.sycl_images = [image, image]
    assert compare_sycl_kernels(old, new) == []


@pytest.mark.parametrize(
    ("registered", "declared_imports", "reported"),
    [(True, ("twice",), True), (None, ("twice",), False), (True, (), False)],
)
def test_registration_loss_requires_a_previously_confirmed_provider(
    registered, declared_imports, reported
):
    caller = _row(
        "spir64",
        ["kernel"],
        imports=declared_imports,
        calls={"kernel": {"defined": [], "required": ["twice"]}},
    )
    previous = _row(
        "spir64", [], exports=("twice",), declared=("twice",), registered=registered
    )
    replacement = _row(
        "spir64", [], exports=("twice",), declared=("twice",), registered=False
    )
    changes = compare_sycl_linkage([caller, previous], [caller, replacement], set())
    assert [
        (change.symbol, change.old_value, change.new_value) for change in changes
    ] == ([("twice", "provided", "required")] if reported else [])


@pytest.mark.parametrize(
    ("imports", "reported"),
    [(None, False), (("twice",), False), ((), True), (("other",), True)],
)
def test_registered_provider_requires_an_import_declaration(imports, reported):
    calls = {"kernel": {"defined": [], "required": ["twice"]}}
    previous = _row("spir64", ["kernel"], imports=("twice",), calls=calls)
    current = _row("spir64", ["kernel"], imports=imports, calls=calls)
    provider = _row(
        "spir64", [], exports=("twice",), declared=("twice",), registered=True
    )
    changes = compare_sycl_linkage([previous, provider], [current, provider], set())
    assert [(c.symbol, c.field_name) for c in changes] == (
        [("twice", "kernel on spir64")] if reported else []
    )


def _provider(signature, *, target="spir64", registered=True):
    row = _row(
        target, [], exports=("twice",), declared=("twice",), registered=registered
    )
    if signature:
        row["kernel_linkage"]["export_signatures"] = {"twice": signature}
    return row


def test_registered_export_signature_change_is_reported_once_for_callers():
    caller = _row(
        "spir64",
        ["kernel"],
        imports=("twice",),
        calls={"kernel": {"defined": [], "required": ["twice"]}},
    )
    caller["kernel_linkage"]["import_signatures"] = {"twice": "i32 (i32)"}
    changes = compare_sycl_linkage(
        [caller, _provider("i32 (i32)")],
        [caller, _provider("f32 (i32)")],
        set(),
    )
    assert [
        (c.kind, c.symbol, c.field_name, c.old_value, c.new_value) for c in changes
    ] == [
        (
            ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
            "twice",
            "spir64",
            "i32 (i32)",
            "f32 (i32)",
        )
    ]


@pytest.mark.parametrize(
    ("old_providers", "new_providers", "reported"),
    [
        (["i32 (i32)"], ["i32 (i32)"], True),
        (["i32 (i32)"], ["i32 (i32)", "i32 (f32)"], False),
        (["i32 (i32)"], ["i32 (i32)", None], False),
        (["i32 (i32)", "i32 (f32)"], ["i32 (i32)"], False),
        (["i32 (i16)"], ["i32 (i16)"], False),
    ],
    ids=[
        "caller-only",
        "matching-new-provider",
        "unknown-new-provider",
        "ambiguous-old-provider",
        "already-incompatible",
    ],
)
def test_kernel_import_signature_changes_against_unchanged_provider(
    old_providers, new_providers, reported
):
    calls = {"kernel": {"defined": [], "required": ["twice"]}}
    old = _row("spir64", ["kernel"], imports=("twice",), calls=calls)
    new = _row("spir64", ["kernel"], imports=("twice",), calls=calls)
    old["kernel_linkage"]["import_signatures"] = {"twice": "i32 (i32)"}
    new["kernel_linkage"]["import_signatures"] = {"twice": "i32 (f32)"}
    changes = compare_sycl_linkage(
        [old, *map(_provider, old_providers)],
        [new, *map(_provider, new_providers)],
        set(),
    )
    assert [
        (c.kind, c.symbol, c.field_name, c.old_value, c.new_value) for c in changes
    ] == (
        [
            (
                ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
                "twice",
                "kernel on spir64",
                "i32 (i32)",
                "i32 (f32)",
            )
        ]
        if reported
        else []
    )


@pytest.mark.parametrize(
    ("old_signature", "new_signature", "old_observed", "reported"),
    [
        ("i16 (i16 signext)", "i16 (i16 zeroext)", True, True),
        ("i16 (i16)", "i16 (i16 zeroext)", False, False),
        ("i16 (i16)", "i32 (i16 zeroext)", False, True),
    ],
    ids=["observed-change", "older-snapshot", "older-snapshot-type-change"],
)
def test_registered_integer_extension_comparison(
    old_signature, new_signature, old_observed, reported
):
    before, after = _provider(old_signature), _provider(new_signature)
    if old_observed:
        before["kernel_linkage"]["parameter_extensions_observed"] = True
    after["kernel_linkage"]["parameter_extensions_observed"] = True
    for old, new in ((before, after), (after, before)):
        changes = compare_sycl_linkage([old], [new], set())
        assert [(c.kind, c.symbol) for c in changes] == (
            [(ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED, "twice")] if reported else []
        )


@pytest.mark.parametrize(
    ("alternates", "reported"),
    [
        ([], True),
        ([_provider("i32 (i32)")], False),
        ([_provider(None)], False),
        ([_provider(None, registered=None)], False),
        ([_provider("i32 (i32)", registered=False)], True),
        ([_provider("i32 (i32)", target="spir64_gen")], True),
    ],
)
def test_kernel_replacement_requires_a_matching_provider_signature(
    alternates, reported
):
    old = _row(
        "spir64",
        ["kernel", "unrelated"],
        exports=("twice",),
        calls={"kernel": {"defined": ["twice"], "required": []}},
    )
    old["kernel_linkage"]["export_signatures"] = {"twice": "i32 (i32)"}
    new = _row(
        "spir64",
        ["kernel", "unrelated"],
        imports=("twice",),
        calls={"kernel": {"defined": [], "required": ["twice"]}},
    )
    new["kernel_linkage"]["import_signatures"] = {"twice": "i32 (i32)"}
    changes = compare_sycl_linkage(
        [old], [new, _provider("i32 (f32)"), *alternates], set()
    )
    assert [(c.kind, c.symbol, c.field_name) for c in changes] == (
        [(ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED, "twice", "kernel on spir64")]
        if reported
        else []
    )
