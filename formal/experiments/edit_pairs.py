# SPDX-License-Identifier: Apache-2.0
"""Compile ordered edits, observe old array reads and recheck offset reports."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.checkers.offset_certificate import certify
from abiforge.model.config import STANDARD_BY_NAME, Config, Toolchain
from abiforge.model.edit_contract import compose_edits
from abiforge.model.opkit import EditOp, Roles
from abiforge.model.seeds import RoleText, Seed
from formal.experiments import layout_fragment as layout
from formal.experiments.offset_campaign import require

EXPORT = Path(__file__).resolve().parents[1] / "lean" / "edit_pairs.csv"
ROLE = "struct.rec"
NAMES = ("swap", "pack", "widen", "insert")
SEED = Seed("pairs", "c", (ROLE,), (), {ROLE: ("char a;int b;", "")})


def operator(name: str) -> EditOp:
    def patch(roles: Roles) -> dict[str, RoleText]:
        body, packing = roles[ROLE]
        fields = body.rstrip(";").split(";")
        if name == "swap":
            fields[0], fields[1] = fields[1], fields[0]
        elif name == "pack":
            packing = "" if packing else "packed"
        elif name == "widen":
            fields = [
                {"char a": "long a", "long a": "char a"}.get(f, f) for f in fields
            ]
        elif name == "insert":
            require("char x" not in fields, "duplicate insertion")
            fields.insert(1, "char x")
        else:
            raise ValueError(name)
        return {ROLE: (";".join(fields) + ";", packing)}

    return EditOp(name, (ROLE,), patch, "bounded composition", touches=(ROLE,))


def programs(
    producer: Toolchain = Toolchain("gcc", 14, "gcc", "g++"),
) -> dict[str, RoleText]:
    config = Config(std=STANDARD_BY_NAME["c11"], producer=producer)
    names = [(n,) for n in NAMES] + [
        pair for pair in product(NAMES, repeat=2) if pair != ("insert", "insert")
    ]
    return {
        "base": SEED.roles[ROLE],
        **{
            "+".join(seq): compose_edits(
                SEED, config, *(operator(n) for n in seq)
            ).seed.roles[ROLE]
            for seq in names
        },
    }


def reference() -> dict[str, list[int]]:
    with EXPORT.open(encoding="utf-8") as file:
        rows = list(csv.reader(file))
    result = {name: list(map(int, values)) for name, *values in rows}
    require(
        len(rows) == len(result) and result.keys() == programs().keys(),
        "Lean domain mismatch",
    )
    return result


def sources(out: Path, programs_by_name: dict[str, RoleText]) -> None:
    client = ['#include "old.h"', "#include <stdio.h>", "int main(void) {"]
    for side in ("old", "new"):
        h = ["#include <stddef.h>", layout.PREMISE]
        c = [f'#include "{side}.h"', "#include <string.h>"]
        probe = [f'#include "{side}.h"', "#include <stdio.h>", "int main(void) {"]
        for i, program in enumerate(programs_by_name.values()):
            body, packed = program if side == "new" else SEED.roles[ROLE]
            t = f"struct s{i}"
            if packed:
                h.append("#pragma pack(push,1)")
            h.append(f"{t} {{ {body} }};")
            if packed:
                h.append("#pragma pack(pop)")
            h.append(f"void write_{i}({t} *p);")
            c.append(
                f"void write_{i}({t} *p) {{ memset(&p[0].b,17,4); memset(&p[1].b,34,4); }}"
            )
            probe.append(
                f'printf("{i} %zu %zu %zu %zu\\n",sizeof({t}),_Alignof({t}),offsetof({t},a),offsetof({t},b));'
            )
            if side == "old":
                client.append(
                    f"{{ unsigned char *p = calloc(2,64); if(!p) return 1; write_{i}(({t}*)p); "
                    f'printf("%d %d\\n",p[offsetof({t},b)],p[sizeof({t})+offsetof({t},b)]); free(p); }}'
                )
        probe.append("}")
        for file, lines in [
            (side + ".h", h),
            (side + ".c", c),
            ("probe_" + side + ".c", probe),
        ]:
            (out / file).write_text("\n".join(lines) + "\n", encoding="utf-8")
    client.append("}")
    (out / "client.c").write_text(
        "#include <stdlib.h>\n" + "\n".join(client) + "\n", encoding="utf-8"
    )


def run(out: Path, cc: str) -> list[dict[str, Any]]:
    out = out.resolve()
    out.mkdir(parents=True)
    target = subprocess.check_output([cc, "-dumpmachine"], text=True).strip()
    require(target.startswith("x86_64-") and "linux" in target, "unsupported target")
    major = int(subprocess.check_output([cc, "-dumpversion"], text=True).split(".")[0])
    programs_by_name = programs(
        Toolchain(cc, major, cc, "g++" if cc == "gcc" else "clang++")
    )
    table = reference()
    sources(out, programs_by_name)
    actual = layout._build(out, cc)
    subprocess.run(
        [cc, "-std=c11", "-c", "client.c", "-o", "client.o"], cwd=out, check=True
    )
    reads = {}
    for side in ("old", "new"):
        subprocess.run(
            [cc, "client.o", str(out / f"lib{side}_{cc}.so"), "-o", "client"],
            cwd=out,
            check=True,
        )
        reads[side] = subprocess.check_output([out / "client"], text=True).splitlines()
        require(len(reads[side]) == len(table), "client domain")
    _, groups = layout._compare(out, cc)
    require(groups.keys() <= {f"s{i}" for i in range(len(table))}, "foreign report")
    results = []
    for i, name in enumerate(programs_by_name):
        measured = []
        expected = []
        for side in ("old", "new"):
            row = table[name if side == "new" else "base"]
            starts, size, alignment = actual[side][i]
            require([*starts, size, alignment] == row, f"{name}: {side} layout")
            expected.append(dict(a=row[0] * 8, b=row[1] * 8))
            measured.append(dict(a=starts[0] * 8, b=starts[1] * 8))
            memory = bytearray(128)
            for j in (0, 1):
                pos = row[1] + row[2] * j
                memory[pos : pos + 4] = bytes([17 * (j + 1)]) * 4
            frozen = table["base"]
            require(
                reads[side][i]
                == " ".join(str(memory[frozen[1] + j * frozen[2]]) for j in (0, 1)),
                f"{name}: stale read",
            )
        record = f"s{i}"
        result = certify(
            {"changes": groups.get(record, [])},
            record,
            target,
            True,
            expected,
            measured,
        )
        require(
            result["status"] in ("verified", "no_offset_change"), f"{name}: {result}"
        )
        results.append(
            dict(name=name, layout=table[name], reads=reads["new"][i], check=result)
        )
    (out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    print(len(run(args.out, args.cc)))
