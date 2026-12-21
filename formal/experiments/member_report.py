# SPDX-License-Identifier: Apache-2.0
"""Measure the production call axis on E15's actual C++ header/DSO pairs."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from abicheck.compare.call_interface import (
    CallSignature,
    assess_call_interface,
    call_signature_of,
    linkage_evidence_reliable,
)
from abicheck.model.call_interface import SYSV_AMD64
from abicheck.model.sysv_aggregate import struct_returns_in
from abicheck.serialization import load_snapshot


def signatures(path: Path, count: int) -> dict[str, CallSignature]:
    snap = load_snapshot(str(path))
    returns = struct_returns_in(snap)
    reliable = linkage_evidence_reliable(snap)
    found = {}
    for fn in snap.declarations.functions:
        if not re.fullmatch(r"mf[0-9]+", fn.mangled):
            continue
        if fn.mangled in found:
            raise ValueError(f"duplicate member {fn.mangled}")
        found[fn.mangled] = call_signature_of(
            fn, returns(fn), linkage_reliable=reliable
        )
    if set(found) != {f"mf{i}" for i in range(count)}:
        raise ValueError("member domain differs from generated exports")
    return found


def assess(out: Path, compiler: str, count: int) -> dict[int, dict[str, str]]:
    cfg = out / "members.yml"
    cfg.write_text("compile:\n  frontend: castxml\n  lang: c++\n", encoding="utf-8")
    sides = []
    for side in ("old", "new"):
        path = out / f"{side}.json"
        lib = out / f"lib{side}_{compiler.replace('+', 'x')}.so"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                str(lib),
                "-H",
                str(out / f"{side}.h"),
                "--config",
                str(cfg),
                "-o",
                str(path),
            ],
            check=True,
        )
        sides.append(signatures(path, count))
    old, new = sides
    return {
        i: {
            "symbol": name,
            "status": assess_call_interface(
                old[name], new[name], SYSV_AMD64
            ).status.value,
        }
        for i in range(count)
        for name in [f"mf{i}"]
    }
