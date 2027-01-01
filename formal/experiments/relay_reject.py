# SPDX-License-Identifier: Apache-2.0
"""Test unsupported relay inputs and alternate eager relocation schedules.

python -B -m formal.experiments.relay_reject --images /tmp/relay/c17 --out /tmp/controls.json

Only RelayInspect reads the modified bytes, as data in non-executable
temporary files. The schedules are model inputs. No native loader or
process is asked to apply them.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from .needed_graph import SONAME
from .relay_graph import CASES, facts

UNSUPPORTED = "unsupported ELF, schedule, instruction or non-UTF-8 name"
LEFT, RIGHT = SONAME["left"], SONAME["right"]
SHARED, LEAF = SONAME["shared"], SONAME["leaf"]
SCHEDULES = ((LEAF, SHARED, RIGHT, LEFT), (LEAF, SHARED, LEFT, RIGHT))


def rw_memsz_offset(data: bytes, base: int) -> int:
    """Find the ELF64 p_memsz field of the RW load ending at page two."""
    elf = ELFFile(io.BytesIO(data))
    [(index, rw)] = [
        (i, seg)
        for i, seg in enumerate(elf.iter_segments())
        if seg["p_type"] == "PT_LOAD" and seg["p_flags"] == 6
    ]
    offset = elf["e_phoff"] + index * elf["e_phentsize"] + 40
    if (
        rw["p_vaddr"] + rw["p_memsz"] != base + 8192
        or rw["p_filesz"] != rw["p_memsz"]
        or data[offset] == 255
    ):
        raise ValueError("expected a writable segment filling its reservation")
    return offset


def controls(
    originals: dict[str, bytes],
) -> list[tuple[str, str, str | None, int, int]]:
    """Locate symbols by role, independently of their order in .dynsym."""
    right = ELFFile(io.BytesIO(originals[RIGHT]))
    imported = right.get_section_by_name(".rela.plt").get_relocation(0)["r_info_sym"]
    shared = ELFFile(io.BytesIO(originals[SHARED]))
    symbols = shared.get_section_by_name(".dynsym")
    exported = next(
        i for i, s in enumerate(symbols.iter_symbols()) if s.name == "inner_a"
    )
    # Label, object, section, byte within section, signed change. The two
    # slot tests move one address back a word without changing its partner.
    return [
        ("initial_got", LEFT, ".got", 24, 1),
        ("tail_call_instead_of_jump", LEFT, ".text", 0, -1),
        ("tail_destination", RIGHT, ".text", 1, 1),
        ("plt_wrong_slot", LEFT, ".plt", 16 + 2, -8),
        ("rela_wrong_slot", RIGHT, ".rela.plt", 0, -8),
        ("version_requirement_hash", LEFT, ".gnu.version_r", 16, 1),
        ("import_version_index", RIGHT, ".gnu.version", 2 * imported, -1),
        (
            "non_function_export",
            SHARED,
            ".dynsym",
            symbols["sh_entsize"] * exported + 4,
            -1,
        ),
        ("reader_opcode", SHARED, ".text", 0, -1),
        ("reader_return", LEAF, ".text", 3, 1),
        ("reader_past_record", LEAF, ".text", 2, 1),
        # Extend only the zero-fill tail by one byte. Program headers use
        # absolute file offsets because they are outside the sections.
        (
            "client_rw_memsz",
            "client",
            None,
            rw_memsz_offset(originals["client"], 0x400000),
            1,
        ),
        ("relay_rw_memsz", LEFT, None, rw_memsz_offset(originals[LEFT], 0), 1),
    ]


def inspect(root: Path, order: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "RelayInspect.lean",
            "--",
            root / "client",
            *(root / name for name in order),
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )


def schedules(
    root: Path, case: str, files: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Predict writes from the two original graphs, without reading Lean receipts."""

    def patch(owner: str, symbol: str, provider: str) -> list[str | int]:
        return [
            owner,
            symbol,
            provider,
            files[owner]["slots"][symbol],
            files[provider]["value"],
        ]

    b = patch(RIGHT, "inner_b", LEAF)
    rows = []
    for order in SCHEDULES:
        if case == "basic":
            a = patch(LEFT, "inner_a", SHARED)
            if a[3] != b[3]:
                raise ValueError("expected equal GOT offsets in distinct requesters")
            writes = [a, b] if order[-2] == LEFT else [b, a]
            writes.extend(
                [patch("client", "read_a", LEFT), patch("client", "read_b", RIGHT)]
            )
            expected = dict(
                status="returned", failed=None, patches=writes, values=[7, 11], exit=123
            )
        else:
            expected = dict(
                status="symbol",
                failed=[LEFT, "inner_a", "TAG_1.0"],
                patches=[b] if order[-2] == RIGHT else [],
                values=[],
                exit=None,
            )
        run = inspect(root, order)
        if run.returncode or json.loads(run.stdout) != expected:
            raise ValueError(f"{case}, {order}: expected {expected}, got {run}")
        rows.append(dict(case=case, order=order, reply=json.loads(run.stdout)))
    return rows


def reject(root: Path, originals: dict[str, bytes]) -> list[dict[str, Any]]:
    rows = []
    for label, name, section, index, delta in controls(originals):
        source = originals[name]
        offset = index
        if section is not None:
            block = ELFFile(io.BytesIO(source)).get_section_by_name(section)
            if block is None or index >= block["sh_size"]:
                raise ValueError(f"{label}: unexpected original section")
            offset = block["sh_offset"] + index
        edited = bytearray(source)
        edited[offset] += delta
        path = root / name
        try:
            path.write_bytes(edited)
            run = inspect(root, SCHEDULES[0])
        finally:
            path.write_bytes(source)
        if (run.returncode, run.stdout, run.stderr.strip()) != (1, "", UNSUPPORTED):
            raise ValueError(
                f"{label}: expected explicit unsupported result, got {run}"
            )
        rows.append(
            dict(
                test=label,
                file=name,
                offset=offset,
                before=source[offset],
                after=edited[offset],
                sha256=hashlib.sha256(edited).hexdigest(),
                returncode=run.returncode,
                stderr=run.stderr.strip(),
            )
        )
    return rows


def replay(images: Path) -> dict[str, Any]:
    inputs, checks, outside = {}, [], []
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for case in CASES:
            if case.name not in ("basic", "missingSymbol"):
                continue
            files = {"client": facts(images / "client")}
            files.update(
                {
                    SONAME[k]: facts(images / case.name / SONAME[k], spec)
                    for k, spec in case.graph.items()
                }
            )
            originals = {}
            for name, info in files.items():
                source = (
                    images / "client" if name == "client" else images / case.name / name
                )
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != info["sha256"]:
                    raise ValueError(f"{source} changed during the check")
                originals[name] = data
                (root / name).write_bytes(data)
                (root / name).chmod(0o600)
            inputs[case.name] = {name: f["sha256"] for name, f in files.items()}
            checks.extend(schedules(root, case.name, files))
            if case.name == "basic":
                outside = reject(root, originals)
    return dict(input_sha256=inputs, schedules=checks, unsupported=outside)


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
    print(
        f"{len(report['schedules'])} schedule checks and {len(report['unsupported'])} unsupported inputs verified"
    )


if __name__ == "__main__":
    main()
