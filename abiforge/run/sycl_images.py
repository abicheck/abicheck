# SPDX-License-Identifier: Apache-2.0
"""Generate indexed DPC++ device-image edits and check the public ELF workflow.

Run with python -m abiforge.run.sycl_images OUT. The host compiler embeds
SPIR-V byte fixtures. The supplied entry names are the comparison oracle.
"""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
from pathlib import Path

import zstandard

from abiforge.checkers import abicheck_cli
from abiforge.checkers.tools import run_tool
from abiforge.model.seeds import sycl_property_sets

SECTION = "__CLANG_OFFLOAD_BUNDLE__sycl-spir64"


def spirv_image(kernel: str, addressing: int = 2) -> bytes:
    return spirv_module((kernel,), addressing)


def spirv_module(
    kernels: tuple[str, ...], addressing: int = 2, order: str = "<"
) -> bytes:
    prefix = struct.pack(
        order + "10I",
        0x07230203,
        0x10000,
        0,
        len(kernels) + 1,
        0,
        (2 << 16) | 17,
        6,
        (3 << 16) | 14,
        addressing,
        2,
    )
    return prefix + b"".join(
        _entry_point(kernel, index, order)
        for index, kernel in enumerate(kernels, start=1)
    )


def _entry_point(kernel: str, index: int, order: str) -> bytes:
    name = kernel.encode() + b"\0"
    name += b"\0" * (-len(name) % 4)
    if order == ">":
        name = b"".join(name[i : i + 4][::-1] for i in range(0, len(name), 4))
    return struct.pack(order + "3I", ((len(name) // 4 + 3) << 16) | 15, 6, index) + name


def spirv_scalar_argument(
    width: int | None,
    order: str,
    kernel: str = "scalar",
    *,
    exported: bool = False,
    extension: str | None = None,
    subgroup_size: int | None = None,
    device_resources: tuple[int, int] | None = None,
) -> bytes:
    def instruction(opcode: int, *operands: int) -> tuple[int, ...]:
        return (((len(operands) + 1) << 16) | opcode, *operands)

    capabilities = [4, 6]  # Addresses, Kernel
    if exported:
        capabilities.append(5)  # Linkage
    if width == 64:
        capabilities.append(11)  # Int64
    if width == 16:
        capabilities.append(22)  # Int16
    if subgroup_size is not None:
        capabilities.extend([19, 58])  # DeviceEnqueue, SubgroupDispatch
    extension_words = ()
    if device_resources is not None:
        capabilities.extend([5619, 5617])  # VectorAnyINTEL, VectorComputeINTEL
        extension_name = b"SPV_INTEL_vector_compute\0"
        extension_name += b"\0" * (-len(extension_name) % 4)
        extension_words = instruction(
            10, *struct.unpack(f"<{len(extension_name) // 4}I", extension_name)
        )
    header = (
        0x07230203,
        0x10100 if subgroup_size is not None else 0x10000,
        0,
        7,
        0,
        *(word for cap in capabilities for word in instruction(17, cap)),
        *extension_words,
        *instruction(14, 2, 2),
    )
    body = (
        *instruction(19, 2),  # void
        *(instruction(20, 3) if width is None else instruction(21, 3, width, 0)),
        *instruction(33, 4, 2, 3),
        *instruction(54, 2, 1, 0, 4),
        *instruction(55, 3, 5),
        *instruction(248, 6),
        *instruction(253),
        *instruction(56),
    )
    if exported:
        name = kernel.encode() + b"\0"
        name += b"\0" * (-len(name) % 4)
        words = struct.unpack(f"<{len(name) // 4}I", name)
        decoration = instruction(71, 1, 41, *words, 0)
        identity = struct.pack(f"{order}{len(decoration)}I", *decoration)
    else:
        identity = _entry_point(kernel, 1, order)
    if subgroup_size is not None:
        mode = instruction(16, 1, 35, subgroup_size)
        identity += struct.pack(f"{order}{len(mode)}I", *mode)
    if device_resources is not None:
        for kind, amount in zip((5618, 6417), device_resources, strict=True):
            mode = instruction(16, 1, kind, amount)
            identity += struct.pack(f"{order}{len(mode)}I", *mode)
    if extension is not None:
        decoration = instruction(71, 5, 38, {"zeroext": 0, "signext": 1}[extension])
        identity += struct.pack(f"{order}{len(decoration)}I", *decoration)
    return (
        struct.pack(f"{order}{len(header)}I", *header)
        + identity
        + struct.pack(f"{order}{len(body)}I", *body)
    )


def build_indexed_images(library: Path, payloads: list[bytes]) -> None:
    source = ["int host_anchor(void) { return 7; }"]
    for index, payload in enumerate(payloads):
        values = ",".join(map(str, payload))
        source.append(
            f'__attribute__((used, section("{SECTION}"), aligned(16))) '
            f"static const unsigned char image{index}[] "
            f'__asm__(".sycl_offloading.{index}.data") = {{{values}}};'
        )
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(library)],
        input="\n".join(source),
        text=True,
        check=True,
    )


def build_manifest_registered_image(
    library: Path, kernel: str, width: int, *, extension: str | None = None
) -> None:
    """Build a v2 DPC++ registration descriptor with the manifest fields."""
    exported = extension is not None
    properties = sycl_property_sets(
        kernels=() if exported else (kernel,),
        globals_={},
        spec={},
        exports=(kernel,) if exported else (),
        wg=(),
    )
    values = ",".join(
        map(
            str,
            spirv_scalar_argument(
                width, "<", kernel, exported=exported, extension=extension
            ),
        )
    )
    source = f"""
{properties}
__attribute__((used, section("{SECTION}"), aligned(16)))
static const unsigned char payload[] __asm__(".sycl_offloading.0.data") = {{{values}}};
struct sy_entry {{ const void *address; const char *name; unsigned long size; int flags; int reserved; }};
static const struct sy_entry entries[] = {{ {{ 0, {json.dumps(kernel)}, 0, 0, 0 }} }};
struct sy_image_v2 {{
    unsigned short version;
    unsigned char kind, format;
    const char *target, *compile, *link;
    const unsigned char *manifest_begin, *manifest_end;
    const unsigned char *binary_begin, *binary_end;
    const struct sy_entry *entries_begin, *entries_end;
    const struct sy_set *sets_begin, *sets_end;
}};
__attribute__((used)) static const struct sy_image_v2 image = {{
    2, 4, 0, "spir64", "", "", 0, 0,
    payload, payload + sizeof payload, entries, entries + 1,
    sy_sets, sy_sets + sizeof sy_sets / sizeof sy_sets[0],
}};
"""
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(library)],
        input=source,
        text=True,
        check=True,
    )


def _build_unindexed(
    library: Path,
    kernels: tuple[str, ...],
    *,
    invalid: bool = False,
    subgroup_size: int | None = None,
) -> None:
    modules = [
        spirv_scalar_argument(32, "<", kernel, subgroup_size=subgroup_size)
        for kernel in kernels
    ]
    data = b"".join(module + b"\0" * (-len(module) % 16) for module in modules)
    if not modules:
        data = spirv_module(()) + struct.pack("<3I", (3 << 16) | 3, 4, 100000)
    if invalid:
        data += b"\0\0\0\x01"
    initializer = ",".join(map(str, data))
    source = (
        "int host_anchor(void) { return 7; }\n"
        f'__attribute__((used, section("{SECTION}"), aligned(16))) '
        f"static const unsigned char raw_modules[] = {{{initializer}}};"
    )
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(library)],
        input=source,
        text=True,
        check=True,
    )


def _compare(
    out: Path,
    stem: str,
    old: Path,
    new: Path,
    expected: list[tuple[str, str]],
) -> dict[str, object]:
    result = abicheck_cli.run(old, new, out, headers=None, stem=stem)
    if result.steps[-1].exit not in abicheck_cli.ANSWER_EXITS:
        raise RuntimeError(result.steps[-1].stderr_tail)
    report = abicheck_cli.parse((out / f"{stem}.json").read_text())
    actual = sorted(
        (change["kind"], change["symbol"])
        for change in report["changes"]
        if change["kind"].startswith("sycl_")
    )
    return {"expected": expected, "actual": actual, "matches": actual == expected}


def _snapshot_spirv(module: Path) -> Path:
    snapshot = module.with_suffix(".snapshot.json")
    step = run_tool(
        [*abicheck_cli.ABICHECK, "dump", str(module), "-o", str(snapshot)],
        module.with_suffix(".dump.log"),
    )
    if step.exit != 0:
        raise RuntimeError(step.stderr_tail)
    return snapshot


def _standalone_campaign(out: Path, removed: str) -> dict[str, dict[str, object]]:
    old, new, retired, retargeted, malformed = (
        out / f"standalone-{name}.spv"
        for name in ("old", "new", "empty", "retargeted", "malformed")
    )
    old.write_bytes(spirv_module(("kept", removed)))
    new.write_bytes(spirv_module(("kept", "added"), order=">"))
    retired.write_bytes(spirv_module(()))
    retargeted.write_bytes(spirv_module(("kept", removed), addressing=1))
    malformed.write_bytes(new.read_bytes()[:-1])
    rows = {
        "standalone-live-removal": _compare(
            out, "standalone-live-removal", old, new, [("sycl_kernel_removed", removed)]
        ),
        "standalone-empty-inventory": _compare(
            out,
            "standalone-empty-inventory",
            new,
            retired,
            [("sycl_kernel_removed", "added"), ("sycl_kernel_removed", "kept")],
        ),
        "standalone-target-change": _compare(
            out,
            "standalone-target-change",
            old,
            retargeted,
            [("sycl_image_target_removed", "spir64")],
        ),
    }
    rows["standalone-stored-removal"] = _compare(
        out,
        "standalone-stored-removal",
        _snapshot_spirv(old),
        _snapshot_spirv(new),
        [("sycl_kernel_removed", removed)],
    )
    scalar, reordered, widened = (
        out / f"standalone-{name}.spv" for name in ("scalar", "reordered", "widened")
    )
    scalar.write_bytes(spirv_scalar_argument(32, "<"))
    reordered.write_bytes(spirv_scalar_argument(32, ">"))
    widened.write_bytes(spirv_scalar_argument(64, ">"))
    rows["standalone-argument-changed"] = _compare(
        out,
        "standalone-argument-changed",
        scalar,
        widened,
        [("sycl_kernel_argument_abi_changed", "scalar")],
    )
    rows["standalone-argument-byte-order"] = _compare(
        out, "standalone-argument-byte-order", scalar, reordered, []
    )
    boolean = out / "standalone-boolean.spv"
    boolean.write_bytes(spirv_scalar_argument(None, "<"))
    rows["standalone-boolean-argument-changed"] = _compare(
        out,
        "standalone-boolean-argument-changed",
        boolean,
        scalar,
        [("sycl_kernel_argument_abi_changed", "scalar")],
    )
    exported, expanded, renamed = (
        out / f"standalone-export-{name}.spv"
        for name in ("original", "widened", "renamed")
    )
    exported.write_bytes(spirv_scalar_argument(32, "<", "device_helper", exported=True))
    expanded.write_bytes(spirv_scalar_argument(64, ">", "device_helper", exported=True))
    renamed.write_bytes(spirv_scalar_argument(32, "<", "replacement", exported=True))
    rows["standalone-export-removed"] = _compare(
        out,
        "standalone-export-removed",
        exported,
        renamed,
        [("sycl_device_export_removed", "device_helper")],
    )
    expected_change = [("sycl_device_function_abi_changed", "device_helper")]
    rows["standalone-export-signature-changed"] = _compare(
        out,
        "standalone-export-signature-changed",
        exported,
        expanded,
        expected_change,
    )
    rows["standalone-stored-export-signature-changed"] = _compare(
        out,
        "standalone-stored-export-signature-changed",
        _snapshot_spirv(exported),
        _snapshot_spirv(expanded),
        expected_change,
    )
    sign_extended, zero_extended = (
        out / f"standalone-export-{extension}.spv"
        for extension in ("signext", "zeroext")
    )
    for module, extension in ((sign_extended, "signext"), (zero_extended, "zeroext")):
        module.write_bytes(
            spirv_scalar_argument(
                16, "<", "device_helper", exported=True, extension=extension
            )
        )
    rows["standalone-export-parameter-extension-changed"] = _compare(
        out,
        "standalone-export-parameter-extension-changed",
        sign_extended,
        zero_extended,
        expected_change,
    )
    plain_bool, extended_bool = (
        out / f"standalone-export-boolean-{tag}.spv" for tag in ("plain", "extended")
    )
    plain_bool.write_bytes(
        spirv_scalar_argument(None, "<", "device_helper", exported=True)
    )
    extended_bool.write_bytes(
        spirv_scalar_argument(
            None, "<", "device_helper", exported=True, extension="zeroext"
        )
    )
    rows["standalone-export-boolean-extension-changed"] = _compare(
        out,
        "standalone-export-boolean-extension-changed",
        plain_bool,
        extended_bool,
        expected_change,
    )
    subgroup8, subgroup16 = (
        out / f"standalone-subgroup-{width}.spv" for width in (8, 16)
    )
    subgroup8.write_bytes(spirv_scalar_argument(32, "<", subgroup_size=8))
    subgroup16.write_bytes(spirv_scalar_argument(32, ">", subgroup_size=16))
    expected_subgroup = [("sycl_kernel_launch_size_required", "scalar")]
    rows["standalone-subgroup-required-size-changed"] = _compare(
        out,
        "standalone-subgroup-required-size-changed",
        subgroup8,
        subgroup16,
        expected_subgroup,
    )
    rows["standalone-stored-subgroup-required-size-changed"] = _compare(
        out,
        "standalone-stored-subgroup-required-size-changed",
        _snapshot_spirv(subgroup8),
        _snapshot_spirv(subgroup16),
        expected_subgroup,
    )
    fewer, more = (
        out / f"standalone-resources-{suffix}.spv" for suffix in ("low", "high")
    )
    fewer.write_bytes(spirv_scalar_argument(32, "<", device_resources=(0, 0)))
    more.write_bytes(spirv_scalar_argument(32, "<", device_resources=(2048, 1)))
    rows["standalone-device-resources-increased"] = _compare(
        out,
        "standalone-device-resources-increased",
        _snapshot_spirv(fewer),
        _snapshot_spirv(more),
        [("sycl_kernel_device_resources_increased", "scalar")],
    )
    rows["standalone-device-resources-decreased"] = _compare(
        out,
        "standalone-device-resources-decreased",
        more,
        fewer,
        [],
    )
    refusal = abicheck_cli.run(
        old, malformed, out, headers=None, stem="standalone-invalid"
    )
    step = refusal.steps[-1]
    rows["standalone-invalid"] = {
        "exit": step.exit,
        "matches": step.exit == 64
        and "report" not in refusal.reports
        and not step.timed_out
        and "Invalid or unsupported OpenCL SPIR-V module" in step.stderr_tail,
    }
    mixed = abicheck_cli.run(
        old, out / "raw-old.so", out, headers=None, stem="standalone-host-mismatch"
    )
    step = mixed.steps[-1]
    rows["standalone-host-mismatch"] = {
        "exit": step.exit,
        "matches": step.exit == 64
        and "report" not in mixed.reports
        and "Standalone SPIR-V requires another standalone module" in step.stderr_tail,
    }
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    kept = spirv_image("kept")
    name = "_ZTS" + "X" * 764 + "removed"
    removed = spirv_image(name)
    replacement = spirv_image("replacement")
    compress = zstandard.ZstdCompressor().compress
    rows = {}
    for storage, prepare in (("raw", bytes), ("zstd", compress)):
        old, new, broken = (
            out / f"{storage}-{tag}.so" for tag in ("old", "new", "broken")
        )
        build_indexed_images(old, [prepare(kept), prepare(removed)])
        build_indexed_images(new, [prepare(kept), prepare(replacement)])
        build_indexed_images(broken, [prepare(kept), prepare(replacement)[:-1]])
        rows[f"{storage}-removed"] = _compare(
            out, f"{storage}-removed", old, new, [("sycl_kernel_removed", name)]
        )
        rows[f"{storage}-unchanged"] = _compare(
            out, f"{storage}-unchanged", new, new, []
        )
        rows[f"{storage}-incomplete"] = _compare(
            out,
            f"{storage}-incomplete",
            old,
            broken,
            [("sycl_image_coverage_unknown", "sycl::images")],
        )
    rows.update(_standalone_campaign(out, name))
    registered_old, registered_new = (
        out / f"registered-v2-{width}.so" for width in (32, 64)
    )
    build_manifest_registered_image(registered_old, "registered_kernel", 32)
    build_manifest_registered_image(registered_new, "registered_kernel", 64)
    rows["registered-v2-argument-changed"] = _compare(
        out,
        "registered-v2-argument-changed",
        registered_old,
        registered_new,
        [("sycl_kernel_argument_abi_changed", "registered_kernel")],
    )
    signed, zero = (
        out / f"registered-v2-export-{extension}.so"
        for extension in ("signext", "zeroext")
    )
    build_manifest_registered_image(signed, "device_helper", 16, extension="signext")
    build_manifest_registered_image(zero, "device_helper", 16, extension="zeroext")
    expected = [("sycl_device_function_abi_changed", "device_helper")]
    rows["registered-v2-parameter-extension-changed"] = _compare(
        out, "registered-v2-parameter-extension-changed", signed, zero, expected
    )
    rows["registered-v2-stored-parameter-extension-changed"] = _compare(
        out,
        "registered-v2-stored-parameter-extension-changed",
        _snapshot_spirv(signed),
        _snapshot_spirv(zero),
        expected,
    )
    legacy_old, legacy_new, legacy_bad, legacy_empty = (
        out / f"legacy-{tag}.so" for tag in ("old", "new", "bad", "empty")
    )
    _build_unindexed(legacy_old, ("kept", "gone"))
    _build_unindexed(legacy_new, ("kept", "added"))
    _build_unindexed(legacy_bad, ("kept", "added"), invalid=True)
    _build_unindexed(legacy_empty, ())
    rows["legacy-concatenated-removal"] = _compare(
        out,
        "legacy-concatenated-removal",
        legacy_old,
        legacy_new,
        [("sycl_kernel_removed", "gone")],
    )
    rows["legacy-concatenated-malformed"] = _compare(
        out,
        "legacy-concatenated-malformed",
        legacy_old,
        legacy_bad,
        [("sycl_image_coverage_unknown", "sycl::images")],
    )
    rows["legacy-empty-module"] = _compare(
        out,
        "legacy-empty-module",
        legacy_old,
        legacy_empty,
        [("sycl_kernel_removed", "gone"), ("sycl_kernel_removed", "kept")],
    )
    subgroup8, subgroup16 = (out / f"legacy-subgroup-{width}.so" for width in (8, 16))
    _build_unindexed(subgroup8, ("shared",), subgroup_size=8)
    _build_unindexed(subgroup16, ("shared",), subgroup_size=16)
    rows["legacy-subgroup-requirement-changed"] = _compare(
        out,
        "legacy-subgroup-requirement-changed",
        subgroup8,
        subgroup16,
        [("sycl_kernel_launch_size_required", "shared")],
    )
    (out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
