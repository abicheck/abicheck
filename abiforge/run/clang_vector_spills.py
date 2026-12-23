# SPDX-License-Identifier: Apache-2.0
"""Linux AMD64 AVX call sites, definitions and L2 evidence, without executing AVX."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from itertools import product
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.checkers.compile_database import database_snapshot
from abiforge.run.clang_abi_fixture import _run
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.clang_call_matrix import _instructions
from abiforge.run.clang_frontier import _compare, _elf, _provider, scan

# Order is shared with the exported Lean schedule. Width is checked against
# both sides of the machine call and is never derived from the checker's answer.
PROFILES = (
    ("-mno-avx",),
    ("-mavx",),
    ("-mavx512f",),
    ("-mavx", "-mno-avx"),
    ("-mavx2",),
    ("-mavx512vl",),
    ("-mavx512f", "-mno-avx"),
    ("-mavx2", "-mavx512f", "-mno-avx512f"),
    ("-mavx512f", "-mno-avx512f", "-mavx512f"),
    ("-mno-avx", "-mavx", "-mno-avx"),
    ("-mfma",),
    ("-mavx512bw",),
)
SLOTS = {f"pass{size}_{n}": (size, n) for size in (32, 64) for n in (0, 7, 8, 9)}
WIDTHS = (16, 32, 64)
_CC = "CALLING_CONVENTION_CHANGED"


def sources() -> tuple[str, str, str]:
    header, provider, client = [], [], []
    for size in (32, 64):
        header.append(f"typedef float V{size} __attribute__((vector_size({size})));")
        provider.append(f"static volatile V{size} sink{size};")
        client.append(f"extern volatile V{size} input{size};")
    for symbol, (size, n) in SLOTS.items():
        prefix = "".join(f"double a{i}," for i in range(n))
        sig = f"void {symbol}({prefix}V{size} v)"
        header.append(sig + ";")
        provider.append(f"{sig} {{ sink{size}=v; }}")
        client.append(
            f"void use_{symbol}(void) {{ {symbol}({'1.,' * n}input{size}); }}"
        )
    return "\n".join(header), "\n".join(provider), "\n".join(client)


def locations(width: int) -> dict[str, str]:
    return {
        name: ("ymm" if size == 32 else "zmm") + str(n)
        if n < 8 and width >= size
        else f"stack+{size if n > 8 else 0}"
        for name, (size, n) in SLOTS.items()
    }


def verify_assembly(provider: str, client: str, width: int) -> None:
    """Check register operands or aligned outgoing stores and incoming loads."""
    for symbol, location in locations(width).items():
        body = _instructions(provider, symbol)
        caller = _instructions(client, "use_" + symbol)
        transfer = re.search(rf"\b(?:callq|jmp)\s+{symbol}\b", caller)
        if not transfer:
            raise ValueError(f"missing call to {symbol}")
        caller = caller[: transfer.start()]
        size, _ = SLOTS[symbol]
        if location.startswith("stack+"):
            offset = int(location.split("+")[1])
            # On entry rbp points to the saved frame pointer, below the
            # return address. The ninth double precedes the aligned vector.
            chunk = min(size, width)
            bank = {16: "xmm", 32: "ymm", 64: "zmm"}[chunk]
            for start in range(offset, offset + size, chunk):
                read = rf"\b{16 + start}\(%rbp\), %{bank}"
                write = rf"%{bank}\d+, {start or ''}\(%rsp\)"
                if not re.search(read, body) or not re.search(write, caller):
                    raise ValueError(f"missing stack chunk {start} for {symbol}")
            continue
        read = rf"%{location}, sink{size}\("
        write = rf"\([^)]*\), %{location}\b"
        if re.search(r"\d+\(%rbp\), %[xyz]mm", body):
            raise ValueError(f"{symbol} loaded a stack argument")
        if not re.search(read, body) or not re.search(write, caller):
            raise ValueError(f"unconfirmed {location} transport for {symbol}")


def _build(root: Path, cc: str, index: int, side: str) -> dict[str, Any]:
    header, body, caller = sources()
    flags = list(PROFILES[index])
    cmd = _provider(root, cc, header, body, flags, False, side)
    (root / "client.c").write_text('#include "api.h"\n' + caller + "\n")
    build = [*cmd, "-c", "-o", "provider.o"]
    _run(build, root)
    _run(
        [cc, "provider.o", "-shared", "-nostdlib", "-s", "-Wl,-z,defs", "-o", "lib.so"],
        root,
    )
    _elf(root, 64)
    exports = {
        line.split()[-1]
        for line in _run(["nm", "-D", "--defined-only", "lib.so"], root).splitlines()
        if line.split()
    }
    if exports != set(SLOTS):
        raise ValueError(f"unexpected vector exports {exports}")
    verify_assembly(
        _run([*cmd, "-S", "-o", "-"], root),
        _run([*cmd[:-1], "-Wno-psabi", "client.c", "-S", "-o", "-"], root),
        WIDTHS[index % 3],
    )
    (root / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(root.resolve()), "file": cmd[-1], "arguments": build}]
        )
    )
    snaps = scan(cc, root, flags, False, side)
    snaps["database"] = database_snapshot(root, cc, False, side)
    verify_release_evidence(snaps["database"], "clang")
    return snaps


def _transport(slot: str) -> str:
    if slot.startswith("stack+"):
        return "stack"
    return (
        "256-bit vector register"
        if slot.startswith("ymm")
        else "512-bit vector register"
    )


def verify_row(i: int, j: int, row: dict[str, Any]) -> int:
    old, new = (locations(WIDTHS[k % 3]) for k in (i, j))
    expected = sorted(
        (name, _transport(old[name]), _transport(new[name]))
        for name in SLOTS
        if old[name] != new[name]
    )
    for lane in ("matched", "database", "default"):
        answer = row[lane]
        want = [] if lane == "default" else expected
        changes = sorted((f[1], f[4], f[5]) for f in answer["findings"])
        if (
            answer["verdict"] != ("BREAKING" if want else "NO_CHANGE")
            or answer["kinds"] != ([_CC] if want else [])
            or any(f[0] != _CC for f in answer["findings"])
            or changes != want
        ):
            raise ValueError(f"{lane} {i}->{j}: expected {want}, got {answer}")
    return len(expected)


def audit(root: Path, *, full: bool = False) -> dict[str, Any]:
    cc = which("clang-19")
    if not cc:
        raise ValueError("Clang 19 required")
    version = _run([cc, "--version"], root).splitlines()[0]
    check_target(version, _run([cc, "-dumpmachine"], root).strip())
    ids = range(len(PROFILES) if full else len(WIDTHS))
    builds = {
        (side, i): _build(root / f"{side}{i}", cc, i, side)
        for side, i in product(("old", "new"), ids)
    }
    rows = {}
    breaks = changes = 0
    for i, j in product(ids, repeat=2):
        row = _compare(builds["old", i], builds["new", j])
        count = verify_row(i, j, row)
        changes += count
        breaks += bool(count)
        rows[f"{i}:{j}"] = row
    for i, j in product(ids, repeat=2):
        if rows[f"{i}:{j}"] != rows[f"{i % 3}:{j % 3}"]:
            raise ValueError(f"non-equivalent checker result {i}->{j}")
    return {
        "compiler": version,
        "profiles": PROFILES[: len(ids)],
        "rows": rows,
        "summary": {
            "breaks": breaks,
            "controls": len(rows) - breaks,
            "changed_exports": changes,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = audit(Path(tmp), full=args.full)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(report["summary"])


if __name__ == "__main__":
    main()
