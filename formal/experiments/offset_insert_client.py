# SPDX-License-Identifier: Apache-2.0
"""Exercise E10's exported use_sN against old and new providers."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any


def source(count: int) -> str:
    # Each provider reads f0 only. A fresh, maximally aligned, zeroed buffer
    # is large enough for either layout (at most five 8-byte fields).
    preamble = """#include <stdio.h>
#include <stdlib.h>
#include "old.h"
#define READ(N) do { \\
    struct s##N *p = calloc(1, 64); \\
    if (!p) return 1; \\
    p->f0 = 1; \\
    printf("%d %d\\n", N, use_s##N(p)); \\
    free(p); \\
} while(0)
int main(void) {
"""
    return preamble + "".join(f"READ({i});\n" for i in range(count)) + "return 0;\n}\n"


def observe(out: Path, cc: str, count: int) -> dict[str, list[list[int]]]:
    program = out / "consumer.c"
    program.write_text(source(count), encoding="utf-8")
    executable = out / f"consumer_{cc}"
    provider = out / "libprovider.so"
    shutil.copyfile(out / f"libold_{cc}.so", provider)
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-O0",
            str(program),
            "-L",
            str(out),
            "-lprovider",
            "-o",
            str(executable),
        ],
        check=True,
    )
    results = {}
    for side in ("old", "new"):
        shutil.copyfile(out / f"lib{side}_{cc}.so", provider)
        stdout = subprocess.check_output(
            [str(executable)], text=True, env={"LD_LIBRARY_PATH": str(out)}
        )
        results[side] = [list(map(int, line.split())) for line in stdout.splitlines()]
    return results


def check(rows: list[dict[str, Any]], observations: dict[str, list[list[int]]]) -> int:
    """A shifted f0 starts beyond the original f0, at untouched zero bytes."""
    changed = 0
    for side in ("old", "new"):
        if len(observations[side]) != len(rows):
            raise ValueError(f"{side}: missing or extra E10 client rows")
        for row, result in zip(rows, observations[side], strict=True):
            moved = side == "new" and row["pos"] == 0
            if result != [row["id"], int(not moved)]:
                raise ValueError(f"{side}/s{row['id']}: provider read {result}")
            changed += moved
    return changed
