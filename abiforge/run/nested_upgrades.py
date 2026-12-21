# SPDX-License-Identifier: Apache-2.0
"""Replay directed nested-array replacements with stripped C and C++ releases."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.nested_upgrades import Profile, schedule
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.family_reduction import _fingerprint
from abiforge.run.l2_mechanisms import _receipt
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIB = "libnested.so"
_HEADER = """\
enum Mode { idle = 0, active = 42 };
struct Leaf { unsigned char tag; enum Mode mode; unsigned char suffix; };
struct Batch { unsigned char head; struct Leaf items[2]; unsigned char marker; };
#ifdef __cplusplus
extern "C" {
#endif
extern struct Batch batch;
unsigned byte_at(unsigned index);
#ifdef __cplusplus
}
#endif
"""
_PROVIDER = """\
#include "api.h"
struct Batch batch;
unsigned byte_at(unsigned index) {
    volatile unsigned char *bytes = (volatile unsigned char *)&batch;
    for (unsigned i = 0; i < sizeof batch; ++i) bytes[i] = 0;
    bytes[__builtin_offsetof(struct Batch, marker)] = 119;
    return index < sizeof batch ? bytes[index] : 255;
}
"""
_PROBE = r"""
#include "api.h"
#include <stdio.h>
int main(void) {
    printf("%zu %zu %zu %zu %zu %zu\n",
           sizeof(enum Mode), __alignof__(struct Batch), sizeof(struct Leaf),
           __builtin_offsetof(struct Batch, items[1].mode),
           __builtin_offsetof(struct Batch, marker), sizeof(struct Batch));
    return 0;
}
"""
# Access only a scalar interface. A shorter provider returns a sentinel
# instead of indexing an object past its bounds with an old client's offset.
_CLIENT = r"""
#include "api.h"
#include <stdio.h>
int main(void) {
    printf("%u\n", byte_at(__builtin_offsetof(struct Batch, marker)));
    return 0;
}
"""


def _build(root: Path, driver: str, p: Profile) -> dict[str, Any]:
    root.mkdir()
    release = root / "release"
    release.mkdir()
    (release / "api.h").write_text(_HEADER, encoding="utf-8")
    cxx = driver.endswith("++")
    args = [
        driver,
        "-std=c++17" if cxx else "-std=c17",
        "-g0",
        *p.flags,
        "-Irelease",
        "-x",
        "c++" if cxx else "c",
        "-",
    ]
    so = release / _LIB
    run(
        [*args, "-fPIC", "-shared", "-s", f"-Wl,-soname,{_LIB}", "-o", so],
        root,
        _PROVIDER,
    )
    sections = release_sections(run(["readelf", "-SW", so], root).stdout)
    run([*args, "-o", "probe"], root, _PROBE)
    measured = tuple(map(int, run(["./probe"], root).stdout.split()))
    symbols = dynamic_symbols(so, "--defined-only")
    if (
        measured != p.layout
        or symbols.keys() != {"byte_at", "batch"}
        or int(symbols["batch"][2], 16) != measured[-1]
    ):
        raise ValueError(
            f"invalid nested layout or exports for {driver}/{p.name}: {measured}, {symbols}"
        )
    return {
        "layout": measured,
        "flags": [args[1], "-g0", *p.flags, "-fPIC", "-shared", "-s"],
        "sections": sections,
        "elf_sha256": hashlib.sha256(so.read_bytes()).hexdigest(),
    }


def _call(client: Path, release: Path) -> int:
    result = run(
        ["env", "-i", "LD_BIND_NOW=1", f"LD_LIBRARY_PATH={release}", client], release
    )
    return int(result.stdout)


def _freeze(root: Path, driver: str, p: Profile) -> Path:
    client = root / "client"
    cxx = driver.endswith("++")
    run(
        [
            driver,
            "-std=c++17" if cxx else "-std=c17",
            *p.flags,
            "-Irelease",
            "-x",
            "c++" if cxx else "c",
            "-",
            "-x",
            "none",
            "release/" + _LIB,
            "-o",
            client,
        ],
        root,
        _CLIENT,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if (
        "byte_at" not in imports
        or "batch" in imports
        or _call(client, root / "release") != 119
    ):
        raise ValueError(f"invalid frozen client for {driver}/{p.name}")
    return client


def _dump(release: Path, driver: str, backend: str, version: str) -> AbiSnapshot:
    cxx = driver.endswith("++")
    snap = snapshot(
        release / _LIB,
        [release / "api.h"],
        version=version,
        is_cxx=cxx,
        compiler=driver,
        backend=backend,
        gcc_options="-std=c++17" if cxx else "-std=c17",
        public_dump=True,
    )
    verify_release_evidence(snap, backend)
    if snap.build_source is not None:
        raise ValueError("unexpected build context")
    return snap


def replay(root: Path, driver: str, backend: str, reduced: bool) -> dict[str, Any]:
    target = run([driver, "-dumpmachine"], root).stdout.strip()
    if (
        platform.system() != "Linux"
        or not target.startswith("x86_64-")
        or "linux" not in target
    ):
        raise RuntimeError("nested upgrades require Linux x86-64")
    pairs = schedule(reduced)
    old = dict.fromkeys(p for p, _ in pairs)
    new = dict.fromkeys(q for _, q in pairs)
    providers = {p.name: _build(root / p.name, driver, p) for p in old | new}
    clients = {p: _freeze(root / p.name, driver, p) for p in old}
    left = {p: _dump(root / p.name / "release", driver, backend, "1") for p in old}
    right = {q: _dump(root / q.name / "release", driver, backend, "2") for q in new}
    rows = []
    for p, q in pairs:
        value = _call(clients[p], root / q.name / "release")
        expected = (
            119
            if p.layout == q.layout
            else (255 if p.layout[-2] >= q.layout[-1] else 0)
        )
        if value != expected:
            raise ValueError(f"client mismatch at {driver}/{p.name}->{q.name}: {value}")
        result = CHECKER.judge(left[p], right[q])
        if p.layout == q.layout:
            if result.verdict != "NO_CHANGE" or result.kinds or result.findings:
                raise ValueError(
                    f"expected a clean control at {driver}/{p.name}->{q.name}: {result}"
                )
        elif result.verdict != "BREAKING" or not any(
            (f.kind, f.symbol, f.old_value, f.new_value, f.impact)
            == (
                "SYMBOL_SIZE_CHANGED",
                "batch",
                str(p.layout[-1]),
                str(q.layout[-1]),
                "BREAKING",
            )
            for f in result.findings
        ):
            raise ValueError(f"missed layout at {driver}/{p.name}->{q.name}: {result}")
        rows.append(
            {"old": p.name, "new": q.name, "client": value, "checker": _receipt(result)}
        )
    return {
        "target": target,
        "driver_version": run([driver, "--version"], root).stdout.splitlines()[0],
        "providers": providers,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument("--mode", choices=("reduced", "full"), required=True)
    args = parser.parse_args()
    results = {}
    for driver in ("gcc", "g++", "clang", "clang++"):
        with tempfile.TemporaryDirectory() as tmp:
            results[driver] = replay(
                Path(tmp), driver, args.backend, args.mode == "reduced"
            )
        print(
            driver,
            args.backend,
            len(results[driver]["providers"]),
            len(results[driver]["rows"]),
            flush=True,
        )
    report = {
        "backend": args.backend,
        "mode": args.mode,
        "checker_sha256": _fingerprint(),
        "header_sha256": hashlib.sha256(_HEADER.encode()).hexdigest(),
        "runs": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
