# SPDX-License-Identifier: Apache-2.0
"""A SPIR-V BuiltIn import moving CrossWorkgroup -> Input is not a client break.

oneAPI 2026 emits ``__spirv_BuiltIn*`` imports in the Input storage class
where oneAPI 2025 used CrossWorkgroup. The driver supplies a BuiltIn-decorated
variable whatever its storage class, so the move is compatible when both
images prove the same ``BuiltIn`` and value type. The name prefix proves
nothing: only the ``OpDecorate ... BuiltIn`` fact does.
"""

from __future__ import annotations

import json
import struct
import subprocess
from pathlib import Path

import pytest
from _abicheck_subprocess import abicheck_command

from abicheck.compare.sycl_linkage import (
    compare_image_global_linkage,
    compare_standalone_spirv_globals,
)
from abicheck.extract.sycl_images import standalone_spirv_entries
from abicheck.extract.sycl_spirv_linkage import read_global_linkage
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.sycl_facts import SpirvEntryPoints
from abicheck.storage.sycl_extension_facts import (
    ELF_SYCL_GLOBAL_LINKAGE,
    STANDALONE_SPIRV,
)

CROSS_WORKGROUP, INPUT = 5, 1
CHANGED = ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_CHANGED
UNVERIFIED = ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_UNVERIFIED
TYPE_CHANGED = ChangeKind.VAR_TYPE_CHANGED

# The eleven built-ins of the oneDAL 2026.0.0 release report, with their
# SPIR-V BuiltIn numbers taken from the SPIR-V specification (section 3.21).
ONEDAL_BUILTINS = {
    "GlobalInvocationId": (28, "vec3"),
    "GlobalOffset": (33, "vec3"),
    "GlobalSize": (31, "vec3"),
    "LocalInvocationId": (27, "vec3"),
    "NumWorkgroups": (24, "vec3"),
    "WorkgroupId": (26, "vec3"),
    "WorkgroupSize": (25, "vec3"),
    "NumSubgroups": (38, "i32"),
    "SubgroupId": (40, "i32"),
    "SubgroupLocalInvocationId": (41, "i32"),
    "SubgroupSize": (36, "i32"),
}


def _words(op: int, *args: int) -> list[int]:
    return [(len(args) + 1) << 16 | op, *args]


def _string(value: str) -> list[int]:
    data = value.encode("ascii") + b"\0"
    data += b"\0" * (-len(data) % 4)
    return list(struct.unpack(f"<{len(data) // 4}I", data))


def _module(
    name: str,
    storage: int,
    *,
    builtin: int | None = None,
    value: str = "vec3",
    bits: int = 64,
    linkage: int = 1,
) -> bytes:
    """One OpenCL module with one program-scope variable *name*.

    *value* is ``vec3`` (a 3-vector of *bits*-bit integers) or ``i32``.
    """
    integer, vector, pointer, variable = 1, 2, 3, 4
    data_type = vector if value == "vec3" else integer
    words = [
        *_words(17, 4),  # OpCapability Addresses
        *_words(17, 5),  # Linkage
        *_words(17, 6),  # Kernel
        *_words(17, 11),  # Int64
        *_words(14, 2, 2),  # OpMemoryModel Physical64 OpenCL
        *_words(71, variable, 41, *_string(name), linkage),
    ]
    if builtin is not None:
        words += _words(71, variable, 11, builtin)  # OpDecorate BuiltIn
    words += _words(21, integer, bits if value == "vec3" else 32, 0)
    words += _words(23, vector, integer, 3)  # OpTypeVector
    words += _words(32, pointer, storage, data_type)  # OpTypePointer
    words += _words(59, pointer, variable, storage)  # OpVariable
    header = [0x07230203, 0x00010000, 0, 5, 0]
    return struct.pack(f"<{len(header) + len(words)}I", *header, *words)


def _row(image: bytes, *, legacy: bool = False) -> dict:
    """An embedded-image row as the dumper stores it (gen7 lacks builtins)."""
    linkage = read_global_linkage(image)
    assert linkage is not None
    row = {
        "target": "spir64",
        "kernels": ["kernel"],
        "imports": linkage.imports,
        "exports": linkage.exports,
        "import_builtins": linkage.import_builtins,
    }
    if legacy:
        del row["import_builtins"]
    return row


def _kinds(old: bytes, new: bytes, *, legacy: bool = False) -> list[ChangeKind]:
    changes = compare_image_global_linkage([_row(old, legacy=legacy)], [_row(new)])
    return [change.kind for change in changes]


def test_builtin_decoration_is_read_only_from_the_decoration():
    decorated = read_global_linkage(
        _module("__spirv_BuiltInGlobalInvocationId", INPUT, builtin=28)
    )
    plain = read_global_linkage(_module("__spirv_BuiltInGlobalInvocationId", INPUT))
    assert decorated is not None and plain is not None
    assert decorated.imports == {
        "__spirv_BuiltInGlobalInvocationId": "vec3<i64> storage=1"
    }
    assert decorated.import_builtins == {"__spirv_BuiltInGlobalInvocationId": 28}
    assert plain.import_builtins == {}


@pytest.mark.parametrize(("suffix", "spec"), sorted(ONEDAL_BUILTINS.items()))
def test_every_onedal_builtin_move_is_compatible_with_both_facts(suffix, spec):
    number, value = spec
    name = f"__spirv_BuiltIn{suffix}"
    old = _module(name, CROSS_WORKGROUP, builtin=number, value=value)
    new = _module(name, INPUT, builtin=number, value=value)
    changes = compare_image_global_linkage([_row(old)], [_row(new)])
    assert [c.kind for c in changes] == [CHANGED]
    assert suffix in changes[0].description
    assert changes[0].old_value.endswith("storage=5")
    assert changes[0].new_value.endswith("storage=1")


@pytest.mark.parametrize(("suffix", "spec"), sorted(ONEDAL_BUILTINS.items()))
def test_old_facts_without_builtins_report_the_missing_fact_as_risk(suffix, spec):
    number, value = spec
    name = f"__spirv_BuiltIn{suffix}"
    old = _module(name, CROSS_WORKGROUP, builtin=number, value=value)
    new = _module(name, INPUT, builtin=number, value=value)
    changes = compare_image_global_linkage([_row(old, legacy=True)], [_row(new)])
    assert [c.kind for c in changes] == [UNVERIFIED]
    assert "did not record SPIR-V BuiltIn decorations" in changes[0].description


# (name, old module kwargs, new module kwargs) -> each must stay a type change.
NEGATIVE = {
    "ordinary import": (
        "runtime_table",
        {"storage": CROSS_WORKGROUP},
        {"storage": INPUT},
    ),
    "builtin-like name, no decoration": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": CROSS_WORKGROUP},
        {"storage": INPUT},
    ),
    "value type changed": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": CROSS_WORKGROUP, "builtin": 28, "bits": 64},
        {"storage": INPUT, "builtin": 28, "bits": 32},
    ),
    "BuiltIn value changed": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": CROSS_WORKGROUP, "builtin": 28},
        {"storage": INPUT, "builtin": 27},
    ),
    "old import undecorated": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": CROSS_WORKGROUP},
        {"storage": INPUT, "builtin": 28},
    ),
    "reverse direction": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": INPUT, "builtin": 28},
        {"storage": CROSS_WORKGROUP, "builtin": 28},
    ),
    "other storage class": (
        "__spirv_BuiltInGlobalInvocationId",
        {"storage": CROSS_WORKGROUP, "builtin": 28},
        {"storage": 0, "builtin": 28},  # UniformConstant
    ),
}


@pytest.mark.parametrize("case", sorted(NEGATIVE))
def test_similar_changes_stay_type_changes(case):
    name, old, new = NEGATIVE[case]
    assert _kinds(_module(name, **old), _module(name, **new)) == [TYPE_CHANGED]


@pytest.mark.parametrize(
    "case",
    ["ordinary import", "builtin-like name, no decoration", "value type changed"],
)
def test_missing_old_fact_never_relaxes_an_undecorated_or_retyped_import(case):
    name, old, new = NEGATIVE[case]
    assert _kinds(_module(name, **old), _module(name, **new), legacy=True) == [
        TYPE_CHANGED
    ]


def test_exports_never_take_the_builtin_rule():
    name = "__spirv_BuiltInGlobalInvocationId"
    old = _module(name, CROSS_WORKGROUP, builtin=28, linkage=0)
    new = _module(name, INPUT, builtin=28, linkage=0)
    assert _kinds(old, new) == [TYPE_CHANGED]


def test_gen7_row_shape_still_decodes_and_new_rows_round_trip():
    legacy = {
        "target": "spir64",
        "kernels": ["kernel"],
        "imports": {"__spirv_BuiltInSubgroupId": "i32 storage=5"},
        "exports": {},
    }
    assert ELF_SYCL_GLOBAL_LINKAGE.decode([legacy]) == [legacy]
    fresh = {**legacy, "import_builtins": {"__spirv_BuiltInSubgroupId": 40}}
    assert ELF_SYCL_GLOBAL_LINKAGE.decode([fresh]) == [fresh]
    with pytest.raises(ValueError):
        ELF_SYCL_GLOBAL_LINKAGE.decode([{**legacy, "import_builtins": {"x": "40"}}])


def test_standalone_facts_keep_absent_builtins_distinct_from_none_observed():
    image = _module("__spirv_BuiltInSubgroupId", INPUT, builtin=40, value="i32")
    stored = STANDALONE_SPIRV.encode(
        SpirvEntryPoints(
            "spir64",
            ("k",),
            global_imports={"__spirv_BuiltInSubgroupId": "i32 storage=1"},
            global_import_builtins={"__spirv_BuiltInSubgroupId": 40},
        )
    )
    assert STANDALONE_SPIRV.decode(stored).global_import_builtins == {
        "__spirv_BuiltInSubgroupId": 40
    }
    stored.pop("global_import_builtins")
    assert STANDALONE_SPIRV.decode(stored).global_import_builtins is None
    assert read_global_linkage(image) is not None


@pytest.mark.parametrize(
    ("old_builtins", "expected"),
    [
        ({"__spirv_BuiltInSubgroupId": 40}, CHANGED),
        (None, UNVERIFIED),
        ({}, TYPE_CHANGED),
    ],
)
def test_standalone_modules_use_the_same_rule(old_builtins, expected):
    name = "__spirv_BuiltInSubgroupId"

    def side(storage, builtins):
        return SpirvEntryPoints(
            "spir64",
            ("k",),
            global_imports={name: f"i32 storage={storage}"},
            global_exports={},
            global_import_builtins=builtins,
        )

    changes = compare_standalone_spirv_globals(
        side(CROSS_WORKGROUP, old_builtins), side(INPUT, {name: 40})
    )
    assert [c.kind for c in changes] == [expected]


def _kernel_module(storage: int, builtin: int | None) -> bytes:
    """A module the standalone reader accepts: one kernel entry point."""
    base = _module("__spirv_BuiltInGlobalInvocationId", storage, builtin=builtin)
    words = list(struct.unpack(f"<{len(base) // 4}I", base))
    header, body = words[:5], words[5:]
    void, signature, function, label = 5, 6, 7, 8
    header[3] = 9
    entry = _words(15, 6, function, *_string("kernel"))  # OpEntryPoint Kernel
    # Entry points follow OpMemoryModel (the fifth instruction, 3 words).
    cut = 2 * 4 + 3
    code = (
        _words(19, void)
        + _words(33, signature, void)
        + _words(54, void, function, 0, signature)
        + _words(248, label)
        + _words(253)
        + _words(56)
    )
    words = header + body[:cut] + entry + body[cut:] + code
    return struct.pack(f"<{len(words)}I", *words)


def test_cli_compare_live_stored_and_gen7_shaped(tmp_path: Path):
    """The public workflow: exit 0 with both facts, the risk with legacy facts."""
    assert standalone_spirv_entries(_kernel_module(INPUT, 28)) is not None
    checker = abicheck_command()
    paths = {}
    for side, storage in (("old", CROSS_WORKGROUP), ("new", INPUT)):
        device = tmp_path / f"{side}.spv"
        device.write_bytes(_kernel_module(storage, 28))
        snapshot = tmp_path / f"{side}.json"
        subprocess.run([*checker, "dump", device, "-o", snapshot], check=True)
        paths[side] = (device, snapshot)
    legacy = json.loads(paths["old"][1].read_text())
    facts = legacy["sections"]["binary"]["extensions"]["abicheck.standalone_spirv"]
    assert facts.pop("global_import_builtins") == {
        "__spirv_BuiltInGlobalInvocationId": 28
    }
    gen7_shaped = tmp_path / "legacy.json"
    gen7_shaped.write_text(json.dumps(legacy))
    for old, new, kind, exit_code in (
        (paths["old"][0], paths["new"][0], CHANGED, 0),
        (paths["old"][1], paths["new"][1], CHANGED, 0),
        (gen7_shaped, paths["new"][1], UNVERIFIED, 0),
    ):
        output = tmp_path / "report.json"
        result = subprocess.run(
            [*checker, "compare", old, new, "-o", f"json={output}"], check=False
        )
        report = json.loads(output.read_text())
        assert result.returncode == exit_code, report
        assert [(c["kind"], c["symbol"]) for c in report["changes"]] == [
            (kind.value, "__spirv_BuiltInGlobalInvocationId")
        ]
        assert "BuiltIn GlobalInvocationId" in report["changes"][0]["description"]


def _twin_imports(storage: int, decorations: tuple[int | None, int | None]) -> bytes:
    """Two i32 imports that share one linkage name, decorated per *decorations*."""
    first, second = 3, 4
    words = [
        *_words(17, 4),
        *_words(17, 5),
        *_words(17, 6),
        *_words(14, 2, 2),
        *_words(71, first, 41, *_string("N"), 1),
        *_words(71, second, 41, *_string("N"), 1),
    ]
    for variable, builtin in zip((first, second), decorations, strict=True):
        if builtin is not None:
            words += _words(71, variable, 11, builtin)
    words += _words(21, 1, 32, 0)
    words += _words(32, 2, storage, 1)
    words += _words(59, 2, first, storage)
    words += _words(59, 2, second, storage)
    header = [0x07230203, 0x00010000, 0, 5, 0]
    return struct.pack(f"<{len(header) + len(words)}I", *header, *words)


@pytest.mark.parametrize(
    ("decorations", "recorded", "kind"),
    [
        ((40, 40), {"N": 40}, CHANGED),
        ((40, None), {"N": None}, TYPE_CHANGED),
        ((None, 40), {"N": None}, TYPE_CHANGED),
        ((40, 41), {"N": None}, TYPE_CHANGED),
        ((None, None), {}, TYPE_CHANGED),
    ],
)
def test_same_named_imports_must_all_agree_on_their_builtin(
    decorations, recorded, kind
):
    old = _twin_imports(CROSS_WORKGROUP, decorations)
    linkage = read_global_linkage(old)
    assert linkage is not None and linkage.import_builtins == recorded
    assert _kinds(old, _twin_imports(INPUT, (40, 40))) == [kind]


@pytest.mark.parametrize("storage", ["²", "٥", "1⁵", "9" * 5000, "1" * 11])
def test_a_non_ascii_storage_digit_is_compared_not_raised(storage):
    old = {"N": "i32 storage=5"}
    new = {"N": f"i32 storage={storage}"}
    changes = compare_standalone_spirv_globals(
        SpirvEntryPoints("spir64", ("k",), global_imports=old, global_exports={}),
        SpirvEntryPoints(
            "spir64",
            ("k",),
            global_imports=new,
            global_exports={},
            global_import_builtins={"N": 40},
        ),
    )
    assert [c.kind for c in changes] == [TYPE_CHANGED]


def test_an_unchanged_import_beside_a_moved_one_is_not_reported():
    name = "__spirv_BuiltInGlobalInvocationId"
    old = _row(_module(name, CROSS_WORKGROUP, builtin=28))
    new = _row(_module(name, INPUT, builtin=28))
    for row in (old, new):
        row["imports"]["stable_global"] = "i32 storage=5"
    changes = compare_image_global_linkage([old], [new])
    assert [(c.kind, c.symbol) for c in changes] == [(CHANGED, name)]


def test_a_non_opencl_module_yields_no_global_linkage():
    image = bytearray(_module("__spirv_BuiltInSubgroupSize", INPUT, builtin=36))
    # OpMemoryModel sits after the header (5 words) and four capabilities (8 words);
    # its third word is the memory model: 2 = OpenCL, 1 = GLSL450.
    struct.pack_into("<I", image, (5 + 8 + 2) * 4, 1)
    assert read_global_linkage(bytes(image)) is None
    assert (
        read_global_linkage(_module("__spirv_BuiltInSubgroupSize", INPUT, builtin=36))
        is not None
    )
