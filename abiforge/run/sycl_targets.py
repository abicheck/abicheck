# SPDX-License-Identifier: Apache-2.0
"""Check target-specific SYCL kernel changes in LLVM OffloadBinary packages."""

from __future__ import annotations

import argparse
import json
import struct
import subprocess
from pathlib import Path

from abiforge.checkers import abicheck_cli
from abiforge.checkers.tools import run_tool
from abiforge.run.sycl_images import spirv_image


def offload_binary(entries: list[tuple[str, bytes]]) -> bytes:
    """Construct a v2 package from explicit target and image bytes."""
    if not entries:
        raise ValueError("expected at least one target")
    table_start = 32 + 40 * len(entries)
    data_start = table_start + 24 * len(entries)
    strings, table, directory = bytearray(), bytearray(), bytearray()
    for index, (target, payload) in enumerate(entries):
        key = data_start + len(strings)
        strings += b"triple\0"
        value = data_start + len(strings)
        triple = f"{target}-unknown-unknown".encode()
        strings += triple + b"\0"
        image = data_start + len(strings)
        strings += payload
        table += struct.pack("<QQQ", key, value, len(triple))
        directory += struct.pack(
            "<HHIQQQQ", 6, 8, 0, table_start + 24 * index, 1, image, len(payload)
        )
    size = data_start + len(strings)
    return (
        struct.pack("<4sIQQQ", b"\x10\xff\x10\xad", 2, size, 32, len(entries))
        + directory
        + table
        + strings
    )


def _embed(path: Path, package: bytes) -> None:
    contents = ",".join(map(str, package))
    source = f"""
int host_anchor(void) {{ return 7; }}
__attribute__((used, section(".llvm.offloading")))
static const unsigned char images[] = {{{contents}}};
"""
    subprocess.run(
        ["cc", "-shared", "-fPIC", "-x", "c", "-", "-o", str(path)],
        input=source,
        text=True,
        check=True,
    )


def check_target_changes(out: Path) -> dict[str, bool]:
    """Generate changed, reordered and incomplete comparisons using the CLI."""
    out.mkdir(parents=True, exist_ok=True)
    kept = spirv_image("kept")
    shared = spirv_image("shared_kernel")
    cases = {
        "old": [("spir64", shared), ("spir64_gen", shared)],
        "removed": [("spir64", kept), ("spir64_gen", shared)],
        "reordered": [("spir64_gen", shared), ("spir64", shared)],
        "incomplete": [("spir64", kept[:-1]), ("spir64_gen", shared)],
    }
    for name, entries in cases.items():
        _embed(out / f"{name}.so", offload_binary(entries))
    for name in ("old", "removed"):
        step = run_tool(
            [
                *abicheck_cli.ABICHECK,
                "dump",
                str(out / f"{name}.so"),
                "-o",
                str(out / f"{name}.json.zst"),
            ],
            out / f"dump-{name}.log",
        )
        if step.exit != 0:
            raise RuntimeError(step.stderr_tail)
    removal = [("sycl_kernel_removed", "shared_kernel", "spir64")]
    expected = {
        "removed": removal,
        "reordered": [],
        "incomplete": [("sycl_image_coverage_unknown", "sycl::images", None)],
        "stored": removal,
    }
    matches: dict[str, bool] = {}
    for name, want in expected.items():
        left, right = (
            ("old.json.zst", "removed.json.zst")
            if name == "stored"
            else ("old.so", f"{name}.so")
        )
        result = abicheck_cli.run(out / left, out / right, out, headers=None, stem=name)
        if result.steps[-1].exit not in abicheck_cli.ANSWER_EXITS:
            raise RuntimeError(result.steps[-1].stderr_tail)
        report = abicheck_cli.parse((out / f"{name}.json").read_text())
        got = sorted(
            (c["kind"], c["symbol"], c.get("old_value"))
            for c in report["changes"]
            if c["kind"].startswith("sycl_")
        )
        matches[name] = got == want
    (out / "receipt.json").write_text(json.dumps(matches, indent=2) + "\n")
    return matches


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    return int(not all(check_target_changes(args.out).values()))


if __name__ == "__main__":
    raise SystemExit(main())
