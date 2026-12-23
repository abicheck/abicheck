# SPDX-License-Identifier: Apache-2.0
"""Run the ABIForge value corpus against rattle-bridge v0.2.0 text helpers."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from abiforge.run import bridge_values, rattle_ffi

# Only stage these sources from Zdgsd/rattle-bridge e9629d0a22acc7f7139daa103c359c86109fdeab.
_SOURCES = {
    "lib.rt": "445b4aa0a5ebd58eaf70ccc52c28430ef78503d666b111e21e6178ba5e1c485d",
    "text.rt": "0d8a20a71105e5b08fec124af28eca51cb1bdaafa54b77098b1806e432b067f9",
}
_CLIENT = """use bridge::text::{trim, trim_str};

#[unconfined]
fn probe(id: usize, input: &[u8]) {
    println!("{} trim {:?}", id, trim(input));
    if let Ok(text) = str::from_utf8(input) {
        println!("{} trim_str {:?}", id, trim_str(text).as_bytes());
    }
}

#[unconfined]
fn main() {
"""


def prepare(
    out: Path, checkout: Path, bridge: Path, rows: list[dict[str, Any]]
) -> None:
    """Create a fresh Bazel workspace without loading the third-party build files."""
    out.mkdir(parents=True)
    src = out / "bridge/src"
    src.mkdir(parents=True)
    for name, digest in _SOURCES.items():
        data = (bridge / "src" / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"expected rattle-bridge v0.2.0 source for {name}")
        (src / name).write_bytes(data)
    rattle_ffi.configure_module(out, checkout)
    (out / "bridge/BUILD.bazel").write_text(
        'load("@rattle//bazel:rules.bzl", "rattle_library")\n'
        'rattle_library(name="bridge", proved=False, deps=["@rattle//library/std"], '
        'visibility=["//visibility:public"])\n'
    )
    (out / "BUILD.bazel").write_text(
        'load("@rattle//bazel:rules.bzl", "rattle_binary")\n'
        'rattle_binary(name="client", proved=False, deps=["//bridge:bridge", "@rattle//library/std"])\n'
    )
    (out / "src").mkdir()
    with (out / "src/main.rt").open("w", encoding="ascii") as f:
        f.write(_CLIENT)
        for row in rows:
            literal = "".join(f"\\x{b:02x}" for b in bytes.fromhex(row["hex"]))
            f.write(f'    probe({row["id"]}, b"{literal}");\n')
        f.write("}\n")


def compare(expected: list[dict[str, Any]], output: str) -> list[dict[str, Any]]:
    """Require exactly one byte array for each applicable (id, operation)."""
    pending = {}
    for row in expected:
        pending[str(row["id"]), "trim"] = row["trim"]
        if row["utf16"] is not None:
            text = bytes.fromhex(row["utf16"]).decode("utf-16-le")
            pending[str(row["id"]), "trim_str"] = text.encode().hex()
    errors = []
    for line in output.splitlines():
        index, operation, payload = line.split(" ", 2)
        key = (index, operation)
        if key not in pending:
            raise ValueError(f"unexpected or repeated observation {key}")
        raw = json.loads(payload)
        if not isinstance(raw, list) or any(
            type(b) is not int or not 0 <= b <= 255 for b in raw
        ):
            raise ValueError(f"invalid bytes at {key}")
        actual = bytes(raw).hex()
        want = pending.pop(key)
        if actual != want:
            errors.append(
                dict(id=int(index), operation=operation, expected=want, observed=actual)
            )
    if pending:
        raise ValueError(f"missing observation {next(iter(pending))}")
    return errors


def run(out: Path, checkout: Path, bridge: Path) -> dict[str, Any]:
    out = out.resolve()
    prepare(out, checkout, bridge, bridge_values.vectors())
    controls = out / "controls"
    report = bridge_values.run(controls)
    expected = json.loads((controls / "expected.json").read_text())
    stage = "build"
    try:
        with (out / "build.log").open("wb") as log:
            subprocess.run(
                ["bazel", "build", "//:client"],
                cwd=out,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        stage = "client"
        observed = out / "observed.txt"
        with observed.open("wb") as stream, (out / "client.log").open("wb") as log:
            subprocess.run(
                [out / "bazel-bin/client"],
                cwd=out,
                stdout=stream,
                stderr=log,
                timeout=30,
                check=True,
            )
        stage = "validation"
        errors = compare(expected, observed.read_text(encoding="ascii"))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        errors = [dict(stage=stage, reason=str(exc))]
    report["errors"]["bridge_text"] = errors
    report["trim_str_cases"] = sum(row["utf16"] is not None for row in expected)
    report["sources"] = _SOURCES
    (out / "summary.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rattle-root", required=True, type=Path)
    parser.add_argument("--bridge-root", required=True, type=Path)
    args = parser.parse_args()
    result = run(args.out, args.rattle_root, args.bridge_root)
    raise SystemExit(int(any(result["errors"].values())))
