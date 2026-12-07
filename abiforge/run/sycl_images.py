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

SECTION = "__CLANG_OFFLOAD_BUNDLE__sycl-spir64"


def spirv_image(kernel: str, addressing: int = 2) -> bytes:
    name = kernel.encode() + b"\0"
    name += b"\0" * (-len(name) % 4)
    return (
        struct.pack(
            "<13I",
            0x07230203,
            0x10000,
            0,
            8,
            0,
            (2 << 16) | 17,
            6,
            (3 << 16) | 14,
            addressing,
            2,
            ((len(name) // 4 + 3) << 16) | 15,
            6,
            1,
        )
        + name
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
    (out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
