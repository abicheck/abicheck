# SPDX-License-Identifier: Apache-2.0
"""Seeded homonyms. Check qualified owner identity against compiled offset probes."""

from __future__ import annotations

import argparse
import json
import random
import subprocess
from pathlib import Path

from abiforge.checkers import abicheck_cli


def owners(seed: int) -> list[str]:
    names = [
        f"{outer}::{inner}::Record"
        for outer in ("left", "right")
        for inner in ("api", "impl")
    ]
    random.Random(seed).shuffle(names)
    return names


def build(
    folder: Path, order: list[str], moved: str | None, driver: str
) -> tuple[Path, Path, dict[str, int]]:
    folder.mkdir(parents=True)
    declarations = []
    definitions = []
    probe = []
    for name in order:
        ns = name.rsplit("::", 1)[0]
        gap = "int gap;" if name == moved else ""
        declarations.append(f"""namespace {ns} {{
struct Record;
using Alias = Record;
struct Record {{ int tag; {gap} int value; }};
int read(Alias *);
int read(int);
}}
""")
        definitions.append(f"""namespace {ns} {{
int read(Record *r) {{ return r->value; }}
int read(int v) {{ return v; }}
}}
""")
        probe.append(f'''std::printf("{name} %zu\\n", offsetof({name}, value));''')
    api = folder / "api.hpp"
    api.write_text("".join(declarations))
    cpp = folder / "api.cpp"
    cpp.write_text('#include "api.hpp"\n' + "".join(definitions))
    so = folder / "libidentity.so"
    subprocess.run(
        [driver, "-std=c++17", "-g", "-shared", "-fPIC", str(cpp), "-o", str(so)],
        check=True,
    )
    exe = folder / "probe"
    code = (
        '#include "api.hpp"\n#include <cstdio>\n#include <cstddef>\nint main(){'
        + "".join(probe)
        + "}"
    )
    subprocess.run(
        [driver, "-std=c++17", "-I", str(folder), "-xc++", "-", "-o", str(exe)],
        input=code,
        text=True,
        check=True,
    )
    layout = {
        name: int(n) * 8
        for name, n in (
            line.split()
            for line in subprocess.check_output([exe], text=True).splitlines()
        )
    }
    if layout.keys() != set(order):
        raise ValueError("incomplete layout probes")
    return so, api, layout


def check(before: dict[str, int], after: dict[str, int], changes: list[dict]) -> bool:
    expected = sorted(
        (name, "value", str(bits), str(after[name]))
        for name, bits in before.items()
        if bits != after[name]
    )
    actual = [
        (c["symbol"], c.get("field_name"), c.get("old_value"), c.get("new_value"))
        for c in changes
        if c["kind"] == "type_field_offset_changed"
    ]
    return len(actual) == len(expected) and all(
        actual.count(item) == 1 for item in expected
    )


def _compare(old, new, out: Path, name: str) -> list[dict]:
    result = abicheck_cli.run(
        old[0], new[0], out, headers=([old[1]], [new[1]]), stem=name
    )
    if result.steps[0].exit not in abicheck_cli.ANSWER_EXITS:
        raise ValueError(result.steps[0].stderr_tail)
    return abicheck_cli.parse((out / result.reports["report"]).read_text())["changes"]


def replay(out: Path, owner: str, driver: str) -> dict | None:
    order = json.loads((out / "axes.json").read_bytes())["declarations"]
    if (
        not isinstance(order, list)
        or any(x not in owners(0) for x in order)
        or len(set(order)) != len(order)
    ):
        raise ValueError("invalid fixture declarations")
    if owner not in order:
        return None
    old = build(out / "old", order, None, driver)
    new = build(out / "new", order[::-1], owner, driver)
    if [k for k, v in old[2].items() if new[2][k] != v] != [owner]:
        raise ValueError("unexpected compiler observation")
    changes = _compare(old, new, out, "observed")
    want = [f"{owner}.value:{old[2][owner]}->{new[2][owner]}"]
    (out / "expected.json").write_text(json.dumps(want))
    rule = "type_field_offset_changed"
    got = sorted(
        f"{c['symbol']}.{c.get('field_name')}:{c.get('old_value')}->{c.get('new_value')}"
        for c in changes
        if c["kind"] == rule
    )
    if check(old[2], new[2], changes):
        return None
    return dict(phase="report", rule=rule, owner=owner, expected=want, observed=got)


def run(out: Path, driver: str, seed: int) -> list[dict]:
    order = owners(seed)
    before = build(out / "base", order, None, driver)
    (out / "axes.json").write_text(json.dumps({"declarations": order}))
    rows = []
    for i, name in enumerate([None, *order]):
        candidate = build(out / str(i), order[::-1], name, driver)
        moved = [k for k, v in before[2].items() if v != candidate[2][k]]
        if moved != ([] if name is None else [name]):
            raise ValueError("unexpected compiler observation")
        changes = _compare(before, candidate, out, f"case{i}")
        rows.append(
            dict(
                seed=seed,
                owner=name,
                before=before[2],
                after=candidate[2],
                agree=check(before[2], candidate[2], changes),
            )
        )
    (out / "identity.json").write_text(json.dumps(rows, indent=2))
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--driver", choices=("g++", "clang++"), default="g++")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--replay", choices=owners(0))
    args = p.parse_args()
    if args.replay:
        failure = replay(args.out.resolve(), args.replay, args.driver)
        (args.out / "failure.json").write_text(json.dumps(failure))
        raise SystemExit(0)
    raise SystemExit(
        int(
            not all(r["agree"] for r in run(args.out.resolve(), args.driver, args.seed))
        )
    )
