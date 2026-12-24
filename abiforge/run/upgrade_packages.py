# SPDX-License-Identifier: Apache-2.0
"""Verify installed header options through public release comparisons."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import tarfile
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.checkers import warm_cli
from abiforge.model.upgrade_minimum import Profile, check_transfer, profiles
from abiforge.run.upgrade_flags import _LIB, _PROVIDER, _build, _call, _flags, _freeze


def archive(folder: Path, flags: list[str]) -> Path:
    metadata = folder / "packet.pc"
    metadata.write_text(
        "prefix=/usr\nincludedir=${prefix}/include\nlibdir=${prefix}/lib\n"
        "Name: packet\nDescription: Packet consumer\nVersion: 1\n"
        "Libs: -L${libdir} -lupgrade_flags\n"
        "Cflags: -I${includedir} " + " ".join(flags) + "\n",
        encoding="utf-8",
    )
    out = folder / "release.tar.gz"
    with tarfile.open(out, "w:gz") as tar:
        tar.add(folder / _LIB, arcname="lib/" + _LIB)
        tar.add(folder / "api.hpp", arcname="include/api.hpp")
        tar.add(metadata, arcname="lib/pkgconfig/packet.pc")
    return out


def _compare(
    old: Path, new: Path, backend: str, profile: Profile, baseline: Profile
) -> dict[str, Any]:
    report = new.parent / "result.json"
    run = subprocess.run(
        warm_cli.command("compare", old, new, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "ABICHECK_AST_FRONTEND": backend},
    )
    if not report.is_file():
        raise ValueError(f"package comparison failed for {profile.id}: {run.stderr}")
    result = json.loads(report.read_text(encoding="utf-8"))
    (member,) = result["libraries"]
    changed = profile.layout != baseline.layout
    verdict, code = ("BREAKING", 4) if changed else ("NO_CHANGE", 0)
    if (run.returncode, result["verdict"], member["verdict"], member["library"]) != (
        code,
        verdict,
        verdict,
        _LIB,
    ):
        raise ValueError(
            f"{profile.id}: unexpected package verdict {run.returncode} {result['verdict']} {run.stderr}"
        )
    provenance = member["input_provenance"]
    for side, path, expected in (("old", old, baseline), ("new", new, profile)):
        data = provenance[side]
        if (
            data["frontend"] != backend
            or data["compiler_arguments"] != _flags(expected)
            or data["binary_sha256"]
            != hashlib.sha256((path.parent / _LIB).read_bytes()).hexdigest()
        ):
            raise ValueError(
                f"{profile.id}: wrong {side} package input or header flags {data}"
            )
    facts = member["surface_changes"]["modifications"]
    shifts = [
        (f["old_declaration"], f["new_declaration"])
        for f in facts
        if f["kind"] == "type_field_offset_changed"
        and f["symbol"] == "Packet"
        and "Packet::tail " in f["description"]
        and f["verdict"] == "BREAKING"
    ]
    expected_shifts = (
        [(str(baseline.layout[-1] * 8), str(profile.layout[-1] * 8))] if changed else []
    )
    if shifts != expected_shifts or (not changed and member.get("findings", [])):
        raise ValueError(
            f"{profile.id}: incorrect tail diagnosis or noisy control {facts}"
        )
    return {
        "verdict": verdict,
        "exit": code,
        "tail_bits": shifts,
        "outcome": "TP" if changed else "TN",
        "claims": sorted(
            (f["kind"], f["symbol"], f["description"])
            for f in member.get("findings", [])
        ),
    }


def _run(root: Path, driver: str, backend: str) -> dict[str, Any]:
    grid = profiles()
    default = grid[0]
    old = root / "baseline"
    _build(old, driver, default)
    client = _freeze(old, driver, default)
    before = _call(old, client)
    if before != (42, 85, 119):
        raise ValueError("invalid frozen package client")
    reference = archive(old, [])
    rows = {}
    twins = {}
    for profile in grid:
        folder = root / profile.id
        layout = _build(folder, driver, profile)
        output = _call(folder, client)
        if (before != output) != (layout != default.layout):
            raise ValueError("unexpected frozen package client result")
        release = archive(folder, _flags(profile))
        rows[profile.id] = {
            "client": output,
            **_compare(reference, release, backend, profile, default),
        }
        if layout != default.layout and layout[0] == default.layout[0]:
            twin = next(
                p
                for p in grid
                if p.opt == profile.opt
                and p.pack == profile.pack
                and p.layout == default.layout
            )
            control = root / ("control-" + profile.id)
            _build(
                control,
                driver,
                twin,
                source_text=_PROVIDER.replace("L'U', { 119 }", "0x770055, { 0 }"),
            )
            if any(
                (control / name).read_bytes() != (folder / name).read_bytes()
                for name in (_LIB, "api.hpp")
            ):
                raise ValueError("ELF and header twin mismatch")
            if (
                _call(control, client) != output
                or _call(control, _freeze(control, driver, twin)) != output
            ):
                raise ValueError("compatible client replay mismatch")
            twins[profile.id] = _compare(
                reference, archive(control, _flags(twin)), backend, twin, default
            )
        print(driver, profile.id, rows[profile.id]["outcome"], flush=True)
    check_transfer(rows)
    return {"rows": rows, "twins": twins}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires Linux x86-64")
    with tempfile.TemporaryDirectory() as temp:
        producers = {
            cc: _run(Path(temp) / cc, cc, args.backend) for cc in ("g++", "clang++")
        }
    counts = Counter(
        r["outcome"] for p in producers.values() for r in p["rows"].values()
    )
    controls = sum(len(p["twins"]) for p in producers.values())
    if counts != {"TP": 56, "TN": 8} or controls != 8:
        raise ValueError("incomplete package campaign")
    report = dict(
        backend=args.backend,
        profile="B+H+pkg-config",
        counts=counts,
        extra_controls=controls,
        producers=producers,
    )
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(args.backend, counts, controls)


if __name__ == "__main__":
    main()
