# SPDX-License-Identifier: Apache-2.0
"""Check that single-byte changes leave the Lean GNU ld profile.

python -m formal.experiments.needed_reject \
    --images /tmp/needed/images/c17 --out /tmp/needed/reject.json

Run needed_graph first. Only Lean reads the altered bytes, always as input
data in temporary non-executable files. Rejection here means outside the
profile. It makes no prediction about the native loader for those files.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import tempfile
from pathlib import Path

from elftools.elf.elffile import ELFFile

from formal.experiments.needed_graph import (
    DIAMOND,
    NODES,
    SONAME,
    check_elf,
    expected_lean,
)

REJECT = "unsupported ELF, call shape or non-UTF-8 name"

# Name, image, section, section-relative byte, XOR mask. Sections are a
# convenient way of locating fields in the original GNU ld fixtures only.
CONTROLS = (
    ("interpreter", "client", ".interp", 1, 1),
    ("nonzero_after_null", "client", ".dynamic", 18 * 16, 1),
    ("bind_now_flag", "client", ".dynamic", 12 * 16 + 8, 8),
    ("sysv_bucket", "right", ".hash", 8, 1),
    ("shadowed_sysv_chain", "shared", ".hash", 20, 1),
    ("import_version_index", "client", ".gnu.version", 2, 2),
    ("requirement_hash", "client", ".gnu.version_r", 16, 1),
    ("definition_hash", "right", ".gnu.version_d", 28 + 8, 1),
    ("export_version_index", "right", ".gnu.version", 2, 2),
    ("relocation_type", "client", ".rela.plt", 8, 1),
    ("second_addend", "client", ".rela.plt", 24 + 16, 1),
    ("first_got_initial", "client", ".got", 24, 1),
    ("second_got_initial", "client", ".got", 32, 1),
    ("plt_jump", "client", ".plt", 16, 1),
    ("call_opcode", "client", ".text", 7, 1),
    ("shift_count", "client", ".text", 30, 1),
    ("reader_opcode", "right", ".text", 0, 1),
    ("reader_return", "leaf", ".text", 3, 1),
    ("record_overrun", "leaf", ".text", 2, 1),
)


def inspect(directory: Path) -> subprocess.CompletedProcess[str]:
    files = sorted(directory.glob("*.so.1"), reverse=True)
    return subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "NeededInspect.lean",
            "--",
            directory / "client",
            *files,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )


def replay(images: Path) -> dict:
    client = images / "client"
    libs = {SONAME[k]: images / "diamond" / SONAME[k] for k in NODES}
    check_elf(client, None)
    expected = expected_lean(
        client,
        {SONAME[k]: check_elf(libs[SONAME[k]], DIAMOND[k]) for k in NODES},
        list(libs),
        {"read_a": SONAME["right"], "read_b": SONAME["leaf"]},
        123,
    )
    originals = {
        "client": client.read_bytes(),
        **{k: p.read_bytes() for k, p in libs.items()},
    }
    results = []
    with tempfile.TemporaryDirectory() as work:
        root = Path(work).resolve()
        for name, data in originals.items():
            (root / name).write_bytes(data)
            (root / name).chmod(0o600)
        baseline = inspect(root)
        if baseline.returncode or json.loads(baseline.stdout) != expected:
            raise ValueError(f"positive control failed: {baseline}")

        for label, node, section, index, mask in CONTROLS:
            name = SONAME.get(node, node)
            original = originals[name]
            block = ELFFile(io.BytesIO(original)).get_section_by_name(section)
            if block is None or index >= block["sh_size"]:
                raise ValueError(f"{label}: unexpected fixture layout")
            offset = block["sh_offset"] + index
            data = bytearray(original)
            data[offset] ^= mask
            (root / name).write_bytes(data)
            run = inspect(root)
            (root / name).write_bytes(original)
            if (run.returncode, run.stdout, run.stderr.strip()) != (1, "", REJECT):
                raise ValueError(
                    f"{label}: expected explicit profile rejection, got {run}"
                )
            results.append(
                {
                    "test": label,
                    "file": name,
                    "offset": offset,
                    "before": original[offset],
                    "after": data[offset],
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "returncode": run.returncode,
                    "stderr": run.stderr.strip(),
                }
            )

    return {
        "fixture": "diamond",
        "input_sha256": {
            k: hashlib.sha256(v).hexdigest() for k, v in originals.items()
        },
        "positive": json.loads(baseline.stdout),
        "rejected": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.images.resolve()):
        parser.error("write the report outside the fixture directory")
    report = replay(args.images)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"diamond accepted, {len(report['rejected'])} profile controls rejected")


if __name__ == "__main__":
    main()
