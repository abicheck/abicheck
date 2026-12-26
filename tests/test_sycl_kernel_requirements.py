"""SYCL kernel launch requirements: property-set reader and comparison.

The libraries are built from the DPC++ property-set layout with the host C
compiler (``abiforge.model.seeds.sycl_property_sets``), so the oracle is the
layout the offload wrapper emits, not the reader's own helper.
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys

import pytest
from elftools.elf.elffile import ELFFile

from abicheck.compare.sycl_kernels import compare_sycl_kernels
from abicheck.extract.sycl_properties import read_sycl_kernel_requirements
from abicheck.model.elf_facts import ElfMetadata
from abiforge.model.seeds import (
    SYCL_EXPORTS,
    SYCL_GLOBALS,
    SYCL_KERNELS,
    SYCL_SPEC_CONSTANTS,
    sycl_property_sets,
)
from abiforge.run.sycl_images import build_manifest_registered_image

needs_cc = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("cc") is None,
    reason="needs a host C compiler producing x86-64 ELF",
)


@needs_cc
@pytest.mark.integration
def test_v2_descriptor_connects_kernel_arguments_to_registration(tmp_path):
    rows = []
    for width in (32, 64):
        library = tmp_path / f"libv2-{width}.so"
        build_manifest_registered_image(library, "_ZTSv2", width)
        with library.open("rb") as stream:
            (row,) = read_sycl_kernel_requirements(ELFFile(stream))
        assert row["registered_kernel_count"] == [1]
        assert row["kernel_arguments"]["arguments"] == {"_ZTSv2": [f"i{width}"]}
        rows.append(row)
    (change,) = _changes([rows[0]], [rows[1]])
    assert change.symbol == "_ZTSv2"
    assert change.kind.value == "sycl_kernel_argument_abi_changed"


def _rows(tmp_path, name, **props):
    src = tmp_path / f"{name}.c"
    lib = tmp_path / f"lib{name}.so"
    src.write_text(sycl_property_sets(**props))
    subprocess.run(["cc", "-shared", "-fPIC", str(src), "-o", str(lib)], check=True)
    with lib.open("rb") as f:
        return read_sycl_kernel_requirements(ELFFile(f))


BASE = {
    "kernels": sorted(SYCL_KERNELS),
    "exported_symbols": sorted(SYCL_EXPORTS),
    "aspects": [],
    "device_globals": SYCL_GLOBALS,
    "spec_constants": SYCL_SPEC_CONSTANTS,
    "spec_defaults": {name: "00" * size for name, size in SYCL_SPEC_CONSTANTS.items()},
    # A scalar is one member: its width tells it from a pair of the same size.
    "spec_default_members": {
        name: [{"offset": 0, "value": "00" * size}]
        for name, size in SYCL_SPEC_CONSTANTS.items()
    },
}


@needs_cc
@pytest.mark.parametrize(
    ("props", "changed"),
    [
        ({}, {}),
        ({"aspects": (5, 6)}, {"aspects": [5, 6]}),
        (
            {"wg": (16, 2, 1)},
            {"reqd_work_group_size": [16, 2, 1], "work_group_num_dim": None},
        ),
        (
            {"wg": (16, 1, 1), "wg_dims": 2, "legacy_wg": (8, 1, 1)},
            {"reqd_work_group_size": [16, 1, 1], "work_group_num_dim": [2]},
        ),
        (
            {"legacy_wg": (16, 2)},
            {"reqd_work_group_size": [16, 2], "work_group_num_dim": None},
        ),
        ({"kernels": ("_ZTS1K",)}, {"kernels": ["_ZTS1K"]}),
        (
            {"globals_": {"_Z1a": 8, "_Z1b": 24}},
            {"device_globals": {"_Z1a": 8, "_Z1b": 24}},
        ),
        # One {id, offset, size} triple per 4-byte element, summed back.
        (
            {"spec": {"_ZL1s": 12}},
            {
                "spec_constants": {"_ZL1s": 12},
                "spec_defaults": {"_ZL1s": "00" * 12},
                "spec_default_members": {
                    "_ZL1s": [
                        {"offset": offset, "value": "00000000"} for offset in (0, 4, 8)
                    ]
                },
            },
        ),
        # Defaults are recovered per constant, in element-id order.
        (
            {
                "spec": {"_ZL1a": 4, "_ZL1b": 8},
                "defaults": {"_ZL1a": 7, "_ZL1b": 2**40},
            },
            {
                "spec_constants": {"_ZL1a": 4, "_ZL1b": 8},
                "spec_defaults": {"_ZL1a": "07000000", "_ZL1b": "0000000000010000"},
                "spec_default_members": {
                    "_ZL1a": [{"offset": 0, "value": "07000000"}],
                    "_ZL1b": [
                        {"offset": 0, "value": "00000000"},
                        {"offset": 4, "value": "00010000"},
                    ],
                },
            },
        ),
        ({"exports": ("_Z1z", "_Z1a")}, {"exported_symbols": ["_Z1a", "_Z1z"]}),
        # A read image always carries its list: [] is "exports nothing".
        ({"exports": ()}, {"exported_symbols": []}),
        (
            {"globals_": {}, "spec": {}},
            {
                "device_globals": None,
                "spec_constants": None,
                "spec_defaults": None,
                "spec_default_members": None,
            },
        ),
    ],
)
def test_reader_recovers_the_layout(tmp_path, props, changed):
    expected = {**BASE, **changed}
    expected = {
        k: v for k, v in expected.items() if v is not None or k == "work_group_num_dim"
    }
    assert _rows(tmp_path, "lib", **props) == [expected]


@needs_cc
def test_reader_keeps_default_unknown_when_local_names_collide_in_one_image(tmp_path):
    source = tmp_path / "collision.c"
    library = tmp_path / "libcollision.so"
    source.write_text(
        sycl_property_sets(
            spec={"s": 4, "t": 8, "u": 4}, defaults={"s": 1, "t": 7, "u": 3}
        ).replace('uid0123456789abcdef___t"', 'uidfedcba9876543210___s"')
    )
    subprocess.run(
        ["cc", "-shared", "-fPIC", str(source), "-o", str(library)], check=True
    )
    with library.open("rb") as stream:
        rows = read_sycl_kernel_requirements(ELFFile(stream))
    assert rows and rows[0]["spec_defaults"] == {"s": None, "u": "03000000"}
    assert rows[0]["spec_constants"] == {"s": None, "u": 4}


@needs_cc
def test_unreadable_specialization_inventory_cannot_prove_removal(tmp_path):
    old = _rows(tmp_path, "old", spec={"s": 4})
    source = tmp_path / "truncated.c"
    library = tmp_path / "libtruncated.so"
    source.write_text(
        sycl_property_sets(spec={"s": 4}).replace(
            '"SYCL/specialization constants", sy_spec, sy_spec + 1',
            '"SYCL/specialization constants", sy_spec + 1, sy_spec',
        )
    )
    subprocess.run(
        ["cc", "-shared", "-fPIC", str(source), "-o", str(library)], check=True
    )
    with library.open("rb") as stream:
        new = read_sycl_kernel_requirements(ELFFile(stream))
    assert new and new[0]["spec_constant_count"] is None
    assert _changes(old, new) == []


@needs_cc
@pytest.mark.integration
@pytest.mark.parametrize(("old_dim", "new_dim"), [(1, 2), (2, 3), (3, 1)])
def test_runtime_launch_rank_changes_with_the_same_padded_sizes(
    tmp_path, old_dim, new_dim
):
    old = _rows(tmp_path, "old", wg=(16, 1, 1), wg_dims=old_dim)
    new = _rows(tmp_path, "new", wg=(16, 1, 1), wg_dims=new_dim)
    changes = _changes(old, new)
    assert len(changes) == len(SYCL_KERNELS)
    assert all(change.kind.value == SIZE for change in changes)
    assert all(
        f"'work_group_num_dim': [{old_dim}]" in change.old_value for change in changes
    )
    assert all(
        f"'work_group_num_dim': [{new_dim}]" in change.new_value for change in changes
    )


@needs_cc
@pytest.mark.integration
def test_padded_and_unpadded_encodings_have_the_same_launch_contract(tmp_path):
    old = _rows(tmp_path, "old", legacy_wg=(16, 2))
    new = _rows(tmp_path, "new", wg=(16, 2, 1), wg_dims=2)
    assert _changes(old, new) == []


def test_older_snapshot_does_not_infer_launch_rank_from_padding():
    old = [{"kernels": [K], "reqd_work_group_size": [16, 1, 1]}]
    new = [{**old[0], "work_group_num_dim": [1]}]
    assert _changes(old, new) == []


@needs_cc
@pytest.mark.integration
@pytest.mark.parametrize("property_name", ["wg", "legacy_wg"])
def test_reader_keeps_the_rank_of_omitted_padded_extents_unknown(
    tmp_path, property_name
):
    omitted = _rows(tmp_path, "omitted", **{property_name: (16, 1, 1)})
    known = _rows(tmp_path, "known", wg=(16, 1, 1), wg_dims=1)
    assert omitted[0]["work_group_num_dim"] is None
    assert _changes(omitted, known) == _changes(known, omitted) == []


@needs_cc
@pytest.mark.integration
@pytest.mark.parametrize("bad_rank_on_old", [False, True])
def test_unread_launch_rank_preserves_confirmed_requirements(tmp_path, bad_rank_on_old):
    old = _rows(
        tmp_path,
        "old",
        wg=(16, 1, 1),
        wg_dims=4 if bad_rank_on_old else 1,
    )
    new = _rows(
        tmp_path,
        "new",
        aspects=(6,),
        wg=(32, 1, 1),
        wg_dims=1 if bad_rank_on_old else 4,
    )

    unread = old if bad_rank_on_old else new
    assert unread[0]["work_group_num_dim"] is None
    findings = _changes(old, new)
    assert {(change.symbol, change.kind.value) for change in findings} == {
        (symbol, kind) for symbol in SYCL_KERNELS for kind in (ASPECT, SIZE)
    }


def test_unread_launch_rank_does_not_prove_a_rank_change():
    old = [
        {"kernels": [K], "reqd_work_group_size": [16, 1, 1], "work_group_num_dim": None}
    ]
    new = [{**old[0], "work_group_num_dim": [3]}]
    assert _changes(old, new) == []


@pytest.mark.parametrize(
    ("unread_key", "reported_sizes", "reports_aspect"),
    [
        ("aspects", {"reqd_work_group_size": [32], "reqd_sub_group_size": [16]}, False),
        ("reqd_work_group_size", {"reqd_sub_group_size": [16]}, True),
        ("reqd_sub_group_size", {"reqd_work_group_size": [32]}, True),
    ],
)
@pytest.mark.parametrize("unread_on_old", [False, True])
def test_unread_launch_requirement_keeps_other_properties(
    unread_key, reported_sizes, reports_aspect, unread_on_old
):
    old = {"kernels": [K], "reqd_work_group_size": [16], "reqd_sub_group_size": [8]}
    new = {
        **old,
        "reqd_work_group_size": [32],
        "reqd_sub_group_size": [16],
        "aspects": [6],
    }
    (old if unread_on_old else new)[unread_key] = None

    changes = {change.kind.value: change.new_value for change in _changes([old], [new])}
    assert ("sycl_kernel_aspect_required" in changes) is reports_aspect
    assert ast.literal_eval(changes[SIZE]) == reported_sizes


@needs_cc
@pytest.mark.integration
def test_launch_rank_is_reported_for_live_and_stored_operands(tmp_path):
    from click.testing import CliRunner

    from abicheck.cli import main

    runner = CliRunner()
    libraries, snapshots = [], []
    for side, rank in (("old", 1), ("new", 2)):
        _rows(tmp_path, side, wg=(16, 1, 1), wg_dims=rank)
        lib = tmp_path / f"lib{side}.so"
        stored = tmp_path / f"{side}.json"
        dumped = runner.invoke(main, ["dump", str(lib), "-o", str(stored)])
        assert dumped.exit_code == 0, dumped.output
        libraries.append(str(lib))
        snapshots.append(str(stored))

    report = tmp_path / "report.json"
    for operands in (libraries, snapshots):
        compared = runner.invoke(
            main, ["compare", *operands, "--output", f"json={report}"]
        )
        assert compared.exit_code == 4, compared.output
        findings = [
            change
            for change in json.loads(report.read_text())["changes"]
            if change["kind"] == SIZE
        ]
        assert {finding["symbol"] for finding in findings} == set(SYCL_KERNELS)
        for finding in findings:
            assert "'work_group_num_dim': [1]" in finding["old_value"]
            assert "'work_group_num_dim': [2]" in finding["new_value"]


@pytest.mark.parametrize(
    ("new_inventory", "expected"),
    [
        ({"registered_kernel_count": [0]}, ["sycl_kernel_removed"]),
        ({"registered_kernel_count": None}, []),
        ({}, []),
    ],
)
def test_kernel_absence_requires_a_comparable_registration_inventory(
    new_inventory, expected
):
    old = [{"kernels": [K], "registered_kernel_count": [1]}]
    new = [{"kernels": [], **new_inventory}]
    assert _kinds(old, new) == expected


def _changes(old_rows, new_rows):
    old, new = ElfMetadata(), ElfMetadata()
    old.sycl_kernel_requirements, new.sycl_kernel_requirements = old_rows, new_rows
    return compare_sycl_kernels(old, new)


def _kinds(old_rows, new_rows):
    old, new = ElfMetadata(), ElfMetadata()
    old.sycl_kernel_requirements, new.sycl_kernel_requirements = old_rows, new_rows
    return [c.kind.value for c in compare_sycl_kernels(old, new)]


K = "_ZTS1K"
ASPECT = "sycl_kernel_aspect_required"
SIZE = "sycl_kernel_launch_size_required"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        # Requirements added narrow what works; dropped ones widen it.
        ({"aspects": []}, {"aspects": [6]}, [ASPECT]),
        ({"aspects": [6]}, {"aspects": []}, []),
        ({"aspects": [5]}, {"aspects": [5, 6]}, [ASPECT]),
        ({"aspects": [5, 6]}, {"aspects": [6, 5]}, []),
        ({"aspects": []}, {"aspects": [], "reqd_work_group_size": [32, 1, 1]}, [SIZE]),
        (
            {"aspects": [], "reqd_work_group_size": [32, 1, 1]},
            {"aspects": [], "reqd_work_group_size": [64, 1, 1]},
            [SIZE],
        ),
        ({"aspects": [], "reqd_work_group_size": [32, 1, 1]}, {"aspects": []}, []),
        ({"aspects": []}, {"aspects": [], "reqd_sub_group_size": [16]}, [SIZE]),
        (
            {"aspects": []},
            {"aspects": [6], "reqd_sub_group_size": [16]},
            [ASPECT, SIZE],
        ),
        # An unreadable value supplies no evidence about its own requirement.
        ({"aspects": []}, {"aspects": None}, []),
        ({"aspects": []}, {"aspects": [6], "reqd_work_group_size": None}, [ASPECT]),
    ],
)
def test_added_requirement_iff_reported(old, new, expected):
    assert _kinds([{"kernels": [K], **old}], [{"kernels": [K], **new}]) == expected


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (None, [{"kernels": [K], "aspects": [6]}]),
        ([{"kernels": [K], "aspects": []}], None),
        # A kernel on one side only is not compared.
        ([{"kernels": ["_ZTS1A"], "aspects": []}], [{"kernels": [K], "aspects": [6]}]),
    ],
)
def test_nothing_without_both_sides(old, new):
    assert ASPECT not in _kinds(old, new)


def test_kernel_takes_every_image_requirement():
    # The same kernel in two images: the runtime checks the image it loads,
    # so a requirement of either is the kernel's.
    old = [{"kernels": [K], "aspects": []}, {"kernels": [K], "aspects": []}]
    new = [{"kernels": [K], "aspects": []}, {"kernels": [K], "aspects": [6]}]
    assert _kinds(old, new) == [ASPECT]


def _targeted_launch(target, size, *, aspects=(), format="spirv"):
    return {
        "kernels": [K],
        "aspects": list(aspects),
        "reqd_work_group_size": [size, 1, 1],
        "work_group_num_dim": [1],
        "kernel_arguments": {"target": target, "format": format, "arguments": None},
    }


@pytest.mark.parametrize("reverse_old", [False, True])
@pytest.mark.parametrize("reverse_new", [False, True])
def test_launch_requirements_follow_the_target(reverse_old, reverse_new):
    cpu = _targeted_launch("spir64_x86_64", 4, aspects=(6,), format="opencl-cpu-aot")
    old = [_targeted_launch("spir64", 8), cpu]
    new = [_targeted_launch("spir64", 16, aspects=(6,)), cpu]
    findings = _changes(
        old[::-1] if reverse_old else old, new[::-1] if reverse_new else new
    )
    assert [(change.kind.value, change.field_name) for change in findings] == [
        (ASPECT, "spir64"),
        (SIZE, "spir64"),
    ]
    assert all("on spir64 now requires" in change.description for change in findings)


def test_conflicting_alternates_for_one_target_leave_the_other_comparable():
    old = [
        _targeted_launch("spir64", 8),
        _targeted_launch("spir64", 4),
        _targeted_launch("spir64_x86_64", 4, format="opencl-cpu-aot"),
    ]
    new = [
        _targeted_launch("spir64", 16),
        _targeted_launch("spir64_x86_64", 8, format="opencl-cpu-aot"),
    ]
    assert [(c.kind.value, c.field_name) for c in _changes(old, new)] == [
        (SIZE, "spir64_x86_64")
    ]


def test_replaced_and_unidentified_device_targets_do_not_pair():
    first = _targeted_launch("spir64_gen@12.60.7", 4, format="zebin")
    replaced = _targeted_launch("spir64_gen@20.1.0", 8, format="zebin")
    unresolved = _targeted_launch("spir64_gen", 8, format="zebin")
    assert _changes([first], [replaced]) == []
    assert _changes([first], [unresolved]) == []


def test_legacy_single_image_keeps_its_kernel_only_finding():
    old = {"kernels": [K], "reqd_work_group_size": [4, 1, 1]}
    new = _targeted_launch("spir64", 8)
    assert [(c.kind.value, c.field_name) for c in _changes([old], [new])] == [
        (SIZE, None)
    ]


@needs_cc
def test_non_x86_64_is_not_read(tmp_path):
    src = tmp_path / "p.c"
    src.write_text(sycl_property_sets(aspects=(6,)))
    lib = tmp_path / "lib32.so"
    built = subprocess.run(
        ["cc", "-m32", "-shared", "-fPIC", str(src), "-o", str(lib)],
        capture_output=True,
    )
    if built.returncode:
        pytest.skip("no 32-bit toolchain")
    with lib.open("rb") as f:
        assert read_sycl_kernel_requirements(ELFFile(f)) is None


KERNEL_GONE = "sycl_kernel_removed"
GLOBAL = "sycl_device_global_size_changed"
SPEC_SIZE = "sycl_spec_constant_size_changed"
SPEC_GONE = "sycl_spec_constant_removed"
DEFAULT = "sycl_spec_constant_default_changed"
EXPORT_GONE = "sycl_device_export_removed"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ({"kernels": ["_ZTS1A", K]}, {"kernels": [K]}, [KERNEL_GONE]),
        # An unnamed-lambda kernel is named after its enclosing function, so a
        # signature change renames it; no consumer can name it (local type),
        # nor the runtime's wrapper around it.
        ({"kernels": ["_ZTSZ3runRiEUlvE_", K]}, {"kernels": [K]}, []),
        (
            {
                "kernels": [
                    "_ZTSN4sycl3_V16detail18RoundedRangeKernelIZ3runvEUlvE_EE",
                    K,
                ]
            },
            {"kernels": [K]},
            [],
        ),
        # A namespace-scope kernel name declared in a function is still nameable.
        ({"kernels": ["_ZTS9sy_reduce", K]}, {"kernels": [K]}, [KERNEL_GONE]),
        ({"kernels": [K]}, {"kernels": ["_ZTS1A", K]}, []),
        ({"device_globals": {"g": 4}}, {"device_globals": {"g": 8}}, [GLOBAL]),
        ({"device_globals": {"g": 4}}, {"device_globals": {"g": 4}}, []),
        # A device global that goes is the host-symbol detectors' finding.
        ({"device_globals": {"g": 4}}, {}, []),
        ({"device_globals": {"g": 4}}, {"device_globals": {"g": None}}, []),
        ({"spec_constants": {"s": 4}}, {"spec_constants": {"s": 8}}, [SPEC_SIZE]),
        (
            {"spec_constants": {"s": 4, "t": 4}},
            {"spec_constants": {"s": 4}},
            [SPEC_GONE],
        ),
        ({"spec_constants": {"s": 4}}, {"spec_constants": {"s": 4, "t": 4}}, []),
        ({"spec_constants": {"s": 4}}, {"spec_constant_count": None}, []),
        (
            {"spec_defaults": {"s": "01000000"}},
            {"spec_defaults": {"s": "05000000"}},
            [DEFAULT],
        ),
        (
            {"spec_defaults": {"s": "01000000"}},
            {"spec_defaults": {"s": "01000000"}},
            [],
        ),
        # A size change is the size finding, not a second default finding.
        (
            {"spec_defaults": {"s": "01000000"}},
            {"spec_defaults": {"s": "0100000000000000"}},
            [],
        ),
        ({"spec_defaults": {"s": "01000000"}}, {"spec_defaults": {"s": None}}, []),
        (
            {"exported_symbols": ["f", "g"]},
            {"exported_symbols": ["f"]},
            [EXPORT_GONE],
        ),
        ({"exported_symbols": ["f"]}, {"exported_symbols": ["f", "g"]}, []),
        # A new side with no export list at all (an older reader) decides nothing.
        ({"exported_symbols": ["f"]}, {}, []),
        # An empty list is read: every export gone (or dynamic linking off,
        # which fails the importing image's link the same way).
        ({"exported_symbols": ["f", "g"]}, {"exported_symbols": []}, [EXPORT_GONE] * 2),
        ({"exported_symbols": []}, {"exported_symbols": []}, []),
    ],
)
def test_inventory_change_iff_reported(old, new, expected):
    old_row = {"kernels": [K], **old}
    new_row = {"kernels": [K], **new}
    assert _kinds([old_row], [new_row]) == expected


@pytest.mark.parametrize(
    ("old_images", "new_images", "scopes"),
    [
        (
            [("spir64", 1), ("spir64_x86_64", 1)],
            [("spir64_x86_64", 1), ("spir64", 5)],
            ["spir64"],
        ),
        (
            [("spir64", 1), ("spir64_x86_64", 7)],
            [("spir64", 5), ("spir64_x86_64", 5)],
            ["spir64", "spir64_x86_64"],
        ),
        (
            [("spir64", 1), ("spir64_x86_64", 1)],
            [("spir64", 5), ("spir64_x86_64", 5)],
            [None],
        ),
        (
            [("spir64", 1), ("spir64_x86_64", 1)],
            [("spir64", 5), ("spir64", 9), ("spir64_x86_64", 1)],
            [],
        ),
        (
            [("spir64", 1), ("spir64_x86_64", 1)],
            [("spir64", None), ("spir64", 5), ("spir64_x86_64", 1)],
            [],
        ),
        ([("spir64", 1), ("spir64_x86_64", 1)], [("spir64", 5), (None, 1)], []),
        ([(None, 1)], [("spir64", 5), ("spir64_x86_64", 5)], [None]),
        ([("spir64", 1)], [("spir", 5)], []),
        (
            [("spir64", 1), ("spir64_x86_64", 7)],
            [("spir", 5), ("spir64_x86_64", 7)],
            [],
        ),
    ],
)
def test_specialization_default_changes_follow_matched_targets(
    old_images, new_images, scopes
):
    def rows(images):
        return [
            {
                "kernels": [K],
                "spec_defaults": {
                    "s": value.to_bytes(4, "little").hex()
                    if value is not None
                    else None,
                },
                "kernel_arguments": {
                    "target": target or "unknown",
                    "arguments": {K: []},
                },
            }
            for target, value in images
        ]

    assert [
        (change.kind.value, change.symbol, change.field_name)
        for change in _changes(rows(old_images), rows(new_images))
    ] == [(DEFAULT, "s", scope) for scope in scopes]


@pytest.mark.parametrize(
    ("new_variants", "scopes"),
    [
        ([(K, 5, True), ("_ZTS1J", 7, True)], [K]),
        ([("_ZTS1J", 8, True), (K, 5, True)], ["_ZTS1J", K]),
        ([(K, 5, False), ("_ZTS1J", 7, True)], []),
        ([(K, 5, True), (K, 8, True), ("_ZTS1J", 7, True)], []),
        ([("_ZTS1J", 7, True), ("_ZTS1L", 5, True)], []),
        ([(K, 5, True), ("_ZTSZ3runRiEUlvE_", 7, True)], [K]),
    ],
)
def test_specialization_default_changes_follow_registered_images(new_variants, scopes):
    def rows(variants):
        return [
            {
                "kernels": [kernel],
                "registered_kernel_count": [1] if registered else None,
                "spec_constant_count": [1],
                "spec_defaults": {"s": value.to_bytes(4, "little").hex()},
                "kernel_arguments": {"target": "spir64", "arguments": {kernel: []}},
            }
            for kernel, value, registered in variants
        ]

    old = rows([(K, 1, True), ("_ZTS1J", 7, True)])
    assert [
        (change.kind.value, change.symbol, change.field_name)
        for change in _changes(old, rows(new_variants))
        if change.kind.value == DEFAULT
    ] == [(DEFAULT, "s", f"{kernel} on spir64") for kernel in scopes]


@pytest.mark.parametrize(
    ("new_evidence", "missing"),
    [
        ({"spec_constant_count": [0]}, True),
        ({"spec_constant_count": None}, False),
        ({}, False),
        ({"spec_constant_count": [0], "registered_kernel_count": None}, False),
    ],
)
@pytest.mark.parametrize(
    ("other_kernel", "other_target"), [("_ZTS1J", "spir64"), (K, "spir")]
)
def test_specialization_removal_from_one_kernel_bundle(
    new_evidence, missing, other_kernel, other_target
):
    target = "spir64"
    kernel_image = {
        "kernels": [K],
        "registered_kernel_count": [1],
        "kernel_arguments": {"target": target, "arguments": {K: []}},
    }
    old = {**kernel_image, "spec_constant_count": [1], "spec_constants": {"s": 4}}
    new = {**kernel_image, **new_evidence}
    other = {
        "kernels": [other_kernel],
        "registered_kernel_count": [1],
        "spec_constant_count": [1],
        "spec_constants": {"s": 4},
        "kernel_arguments": {"target": other_target, "arguments": {other_kernel: []}},
    }
    changes = _changes([old, other], [new, other])
    assert [(c.kind.value, c.symbol, c.field_name) for c in changes] == (
        [(SPEC_GONE, "s", f"{K} on {target}")] if missing else []
    )
    # A second image for the same kernel keeps the constant available.
    assert _changes([old, other], [old, new, other]) == []


@pytest.mark.parametrize(
    ("old", "new", "lost"),
    [
        # Two targets export f; one stops: that image fails to link.
        ([["f"], ["f"]], [["f"], []], ["f"]),
        ([["f"], ["f"]], [["f"], ["f"]], []),
        # A target removed (fewer images): only what no image keeps is lost.
        ([["f", "g"], ["f"]], [["f"]], ["g"]),
        ([["f"], ["f"]], [["f"]], []),
        # Exports moving between images of the same count still count per image.
        ([["f"], ["g"]], [["g"], ["f"]], ["f", "g"]),
    ],
)
def test_exports_are_decided_per_image(old, new, lost):
    def rows(lists):
        return [{"kernels": [K], "exported_symbols": e} for e in lists]

    kinds = [
        c.symbol for c in _changes(rows(old), rows(new)) if c.kind.value == EXPORT_GONE
    ]
    assert kinds == lost


def test_one_entity_two_sizes_is_unknown():
    old = [{"kernels": [K], "device_globals": {"g": 4}}]
    new = [
        {"kernels": [K], "device_globals": {"g": 8}},
        {"kernels": [K], "device_globals": {"g": 4}},
    ]
    assert _kinds(old, new) == []


@pytest.mark.parametrize(
    "value",
    [
        {},
        [{"aspects": [6]}],  # no kernel list
        [{"kernels": [1]}],
        [{"kernels": [], "aspects": ["fp64"]}],
        [{"kernels": [], "device_globals": {"g": "4"}}],
        [{"kernels": [], "spec_constants": [4]}],
        [{"kernels": [], "spec_defaults": {"s": 1}}],
        ["row"],
    ],
)
def test_stored_value_is_validated(value):
    from abicheck.storage.sycl_extension_facts import ELF_SYCL_KERNEL_REQUIREMENTS

    with pytest.raises(ValueError):
        ELF_SYCL_KERNEL_REQUIREMENTS.decode(value)


def test_valid_stored_value_round_trips():
    from abicheck.storage.sycl_extension_facts import ELF_SYCL_KERNEL_REQUIREMENTS

    value = [{"kernels": [K], "aspects": None, "device_globals": {"g": None}}]
    assert ELF_SYCL_KERNEL_REQUIREMENTS.decode(value) == value


@pytest.mark.parametrize("value", [{}, [["f"], "g"], [[1]], "f"])
def test_stored_exports_are_validated(value):
    from abicheck.storage.sycl_extension_facts import ELF_SYCL_DEVICE_EXPORTS

    with pytest.raises(ValueError):
        ELF_SYCL_DEVICE_EXPORTS.decode(value)


def test_exports_travel_apart_from_the_requirements():
    """The requirements payload never carries exports: a reader that predates
    the exports fact decodes it unchanged (ADR-062 D19)."""
    from abicheck.storage.sycl_extension_facts import (
        ELF_SYCL_KERNEL_REQUIREMENTS,
        merge_device_exports,
        split_device_exports,
    )

    rows = [
        {"kernels": [K], "exported_symbols": ["f", "g"]},
        {"kernels": ["_ZTS1L"]},
    ]
    bare, exports = split_device_exports(rows)
    assert all("exported_symbols" not in row for row in bare)
    assert ELF_SYCL_KERNEL_REQUIREMENTS.decode(bare) == bare
    assert exports == [["f", "g"], None]
    assert merge_device_exports(bare, exports) == rows
    # No image exports anything: no exports fact at all.
    assert split_device_exports([{"kernels": [K]}]) == ([{"kernels": [K]}], None)


def test_exports_for_other_images_are_unreadable():
    from abicheck.errors import SnapshotError
    from abicheck.storage.sycl_extension_facts import merge_device_exports

    with pytest.raises(SnapshotError):
        merge_device_exports([{"kernels": [K]}], [["f"], ["g"]])


def test_snapshot_round_trip_keeps_exports_per_image():
    from abicheck.model import AbiSnapshot
    from abicheck.model.elf_facts import ElfMetadata
    from abicheck.storage.extension_facts import (
        apply_model_extension_facts,
        sync_model_extension_facts,
    )

    rows = [{"kernels": [K], "exported_symbols": ["f"]}, {"kernels": ["_ZTS1L"]}]
    snap = AbiSnapshot(library="libsy.so", version="1")
    snap.elf = ElfMetadata()
    snap.elf.sycl_kernel_requirements = rows
    sync_model_extension_facts(snap)
    snap.elf.sycl_kernel_requirements = None
    apply_model_extension_facts(snap)
    assert snap.elf.sycl_kernel_requirements == rows


@needs_cc
@pytest.mark.integration
@pytest.mark.parametrize(
    ("props", "kind"),
    [
        ({"aspects": (6,)}, "sycl_kernel_aspect_required"),
        ({"wg": (32, 1, 1)}, "sycl_kernel_launch_size_required"),
        ({"kernels": (SYCL_KERNELS[0],)}, "sycl_kernel_removed"),
        ({"globals_": {"_Z6sy_glb": 8}}, "sycl_device_global_size_changed"),
        ({"spec": {"_ZL5sy_sc": 8, "_ZL5sy_sd": 4}}, "sycl_spec_constant_size_changed"),
        ({"spec": {"_ZL5sy_sc": 4}}, "sycl_spec_constant_removed"),
        ({"defaults": {"_ZL5sy_sd": 9}}, "sycl_spec_constant_default_changed"),
        ({"exports": (SYCL_EXPORTS[0],)}, "sycl_device_export_removed"),
    ],
)
def test_compare_reports_the_edit_end_to_end(tmp_path, props, kind):
    """Two built libraries through the public dump and compare: only the edit shows."""
    from abicheck.checker import compare
    from abicheck.elf_metadata import parse_elf_metadata
    from abicheck.model import AbiSnapshot

    def snapshot(name, **edit):
        src = tmp_path / f"{name}.c"
        lib = tmp_path / f"lib{name}.so"
        src.write_text(sycl_property_sets(**edit))
        subprocess.run(["cc", "-shared", "-fPIC", str(src), "-o", str(lib)], check=True)
        snap = AbiSnapshot(library="libsy.so", version=name)
        snap.elf = parse_elf_metadata(lib)
        return snap

    kinds = [
        c.kind.value
        for c in compare(snapshot("old"), snapshot("new", **props)).changes
        if c.kind.value.startswith("sycl_")
    ]
    assert kind in kinds
    assert set(kinds) == {kind}


@pytest.mark.parametrize(
    "rows",
    [
        [{"kernels": [K], "exported_symbols": []}],
        [
            {"kernels": [K], "exported_symbols": []},
            {"kernels": ["_ZTS1L"], "exported_symbols": []},
        ],
    ],
)
def test_snapshot_round_trip_keeps_an_all_empty_export_list(rows):
    """Every image exporting nothing stays decided ([]), not undecided."""
    from abicheck.model import AbiSnapshot
    from abicheck.storage.extension_facts import (
        apply_model_extension_facts,
        sync_model_extension_facts,
    )

    snap = AbiSnapshot(library="libsy.so", version="1")
    snap.elf = ElfMetadata()
    snap.elf.sycl_kernel_requirements = rows
    sync_model_extension_facts(snap)
    snap.elf.sycl_kernel_requirements = None
    apply_model_extension_facts(snap)
    assert snap.elf.sycl_kernel_requirements == rows


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Two translation units relinked in the other order: same exports.
        (
            [(["_ZTS1A"], ["f"]), (["_ZTS1B"], ["g"])],
            [(["_ZTS1B"], ["g"]), (["_ZTS1A"], ["f"])],
        ),
        (
            [(["_ZTS1A"], ["f"]), (["_ZTS1B"], []), (["_ZTS1C"], ["h"])],
            [(["_ZTS1C"], ["h"]), (["_ZTS1A"], ["f"]), (["_ZTS1B"], [])],
        ),
    ],
)
def test_reordered_images_lose_no_export(old, new):
    def rows(spec):
        return [{"kernels": k, "exported_symbols": e} for k, e in spec]

    assert [
        c for c in _changes(rows(old), rows(new)) if c.kind.value == EXPORT_GONE
    ] == []


@needs_cc
@pytest.mark.integration
def test_unreadable_export_entry_leaves_the_list_undecided(tmp_path, monkeypatch):
    """An export entry the reader cannot read is not "exports nothing"."""
    from abicheck.extract import sycl_properties

    real = sycl_properties._properties

    def drop_one_export(image, begin, end):
        return [p for p in real(image, begin, end) if p[0] != "_Z1a"]

    monkeypatch.setattr(sycl_properties, "_properties", drop_one_export)
    (row,) = _rows(tmp_path, "lib", exports=("_Z1a", "_Z1b"))
    assert "exported_symbols" not in row


@needs_cc
@pytest.mark.integration
def test_unreadable_export_descriptor_leaves_the_list_undecided(tmp_path, monkeypatch):
    """An export set whose bounds cannot be read is not "exports nothing",
    even when the image's other sets read."""
    from abicheck.extract import sycl_properties

    real_pointer = sycl_properties._Image.pointer
    real_cstr = sycl_properties._Image.cstr

    def pointer(self, at):
        for slot in (at - 8, at - 16):  # a set's begin / end field
            target = self.rel.get(slot)
            if (
                target is not None
                and real_cstr(self, target) == sycl_properties._EXPORTED
            ):
                return None
        return real_pointer(self, at)

    monkeypatch.setattr(sycl_properties._Image, "pointer", pointer)
    (row,) = _rows(tmp_path, "lib", exports=("_Z1a",))
    assert "exported_symbols" not in row
    assert row["kernels"] == sorted(SYCL_KERNELS)


@needs_cc
@pytest.mark.parametrize("prefix_length", [511, 512, 1024, 2048])
def test_long_property_names_are_kept_distinct(tmp_path, prefix_length):
    prefix = "_ZTS" + "x" * (prefix_length - 4)
    before = _rows(tmp_path, "before", kernels=(prefix + "A", prefix + "B"))
    after = _rows(tmp_path, "after", kernels=(prefix + "A", prefix + "C"))
    assert before[0]["kernels"] == [prefix + "A", prefix + "B"]
    old = ElfMetadata(sycl_kernel_requirements=before, sycl_entry_points={})
    new = ElfMetadata(sycl_kernel_requirements=after, sycl_entry_points={})
    assert [c.symbol for c in compare_sycl_kernels(old, new)] == [prefix + "B"]


@pytest.mark.parametrize("legacy_side", ["old", "new"])
def test_legacy_truncated_name_does_not_manufacture_removal(legacy_side):
    prefix = "_ZTS" + "x" * 508
    stamped = ElfMetadata(
        sycl_kernel_requirements=[{"kernels": [prefix + "Full"]}],
        sycl_entry_points={},
    )
    legacy = ElfMetadata(sycl_kernel_requirements=[{"kernels": [prefix]}])
    before, after = (legacy, stamped) if legacy_side == "old" else (stamped, legacy)
    assert compare_sycl_kernels(before, after) == []
