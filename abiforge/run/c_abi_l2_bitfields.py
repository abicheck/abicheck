# SPDX-License-Identifier: Apache-2.0
"""Audit native mixed-base bit-field layouts in the public C ABI campaign."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from abiforge.model.clang_ms_bitfields import MS, NO_MS, PACK_ONE, Profile
from abiforge.model.compiler_packing import PACK, PACK_LEVELS

from .clang_ms_bitfield_fixture import observe_client, write_sources

MS_BITFIELD_OPTIONS = {
    "control": (NO_MS,),
    "ms_only": (MS,),
    "pack_only": (NO_MS, PACK_ONE),
    "break": (MS, PACK_ONE),
    **{
        f"{prefix}_{level}": (switch, f"{PACK}={level}")
        for level in PACK_LEVELS
        if level != 1
        for prefix, switch in (("pack", NO_MS), ("ms_pack", MS))
    },
}

_LayoutChange = tuple[str, str, str | None, str, str]
_LAYOUT_KINDS = {
    "type_size_changed",
    "type_alignment_changed",
    "type_field_offset_changed",
}


def _profile(options: tuple[str, ...]) -> Profile:
    return Profile("c11", "-O0", options)


def _layout_changes(options: tuple[str, ...]) -> set[_LayoutChange]:
    before = _profile(()).layouts()
    after = _profile(options).layouts()
    changes = set()
    for name, old in before.items():
        new = after[name]
        if old.size != new.size:
            changes.add(("type_size_changed", name, None, str(old.size), str(new.size)))
        if old.align != new.align:
            changes.add(
                ("type_alignment_changed", name, None, str(old.align), str(new.align))
            )
        for member, offset in old.offsets.items():
            if offset != new.offsets[member]:
                changes.add(
                    (
                        "type_field_offset_changed",
                        name,
                        member,
                        str(offset),
                        str(new.offsets[member]),
                    )
                )
    return changes


def ms_bitfield_findings(options: tuple[str, ...]) -> set[tuple[str, str]]:
    return {(kind, name) for kind, name, *_ in _layout_changes(options)}


def build_ms_bitfields(folder: Path, cc: str, options: tuple[str, ...]) -> str:
    sources = folder / "sources"
    write_sources(sources)
    shutil.copyfile(sources / "api.h", folder / "api.h")
    shutil.copyfile(sources / "provider.c", folder / "api.c")
    subprocess.run(
        [
            cc,
            "-std=c11",
            *options,
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "-Wl,-soname,libbridge.so",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return (sources / "client.c").read_text().removeprefix('#include "api.h"\n')


def ms_bitfield_client(
    exe: Path, folder: Path, options: tuple[str, ...]
) -> dict[str, object]:
    layouts = observe_client(exe, folder / "libbridge.so", _profile(options))
    return {"client_exit": 0, "bit_field_layouts": layouts}


def verify_ms_bitfield_reports(folder: Path, options: tuple[str, ...]) -> None:
    expected = _layout_changes(options)
    for name in ("report.json", "report-live-old.json", "report-live-new.json"):
        path = folder / name
        report = json.loads(path.read_bytes())
        actual = {
            (
                row["kind"],
                row["symbol"],
                row.get("field_name"),
                row["old_value"],
                row["new_value"],
            )
            for row in report["changes"]
            if row["kind"] in _LAYOUT_KINDS
        }
        if actual != expected:
            raise ValueError(
                f"{path}: unexpected exact bit-field findings; "
                f"missing {sorted(expected - actual)}, extra {sorted(actual - expected)}"
            )
