# SPDX-License-Identifier: Apache-2.0
"""Frozen SysV AMD64 client for a registration API and callback table."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
from pathlib import Path

from abiforge.checkers import abicheck_cli

CLIENT = """#include "old/api.h"
#include <stdio.h>
#include <dlfcn.h>
extern long receive(long context, struct Pair payload);
int main(int argc,char **argv) {
    void *h=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
    if(!h) return 2;
    long (*invoke)(const struct Hooks*,long*) = dlsym(h,"invoke");
    if(!invoke) return 3;
    struct Hooks hooks={receive};
    long result=0;
    long entered=invoke(&hooks,&result);
    printf("%ld %ld\\n",entered,result);
}
"""
# Observes the original context and pair as raw words, never dereferences
# a potentially shifted pointer or calls a mismatched C function body.
RECEIVER = """.text
.globl receive
.type receive,@function
receive:
  imul $10000,%rdi,%rax
  imul $100,%rsi,%rsi
  add %rsi,%rax
  add %rdx,%rax
  ret
.section .note.GNU-stack,"",@progbits
"""


def build(path: Path, driver: str, insert: bool) -> tuple[Path, Path]:
    path.mkdir(parents=True)
    extra = "long added, " if insert else ""
    arg = "9, " if insert else ""
    api = path / "api.h"
    api.write_text(f"""struct Pair {{long a,b;}};
struct Hooks {{long (*callback)({extra}long context, struct Pair payload);}};
long invoke(const struct Hooks *hooks,long *result);
""")
    impl = path / "impl.c"
    impl.write_text(f"""#include "api.h"
long invoke(const struct Hooks *hooks,long *result) {{
    *result=hooks->callback({arg}1,(struct Pair){{2,3}});
    return 73;
}}
""")
    lib = path / "libhooks.so"
    subprocess.run(
        [driver, "-shared", "-g", "-fPIC", str(impl), "-o", str(lib)], check=True
    )
    return lib, api


def run(out: Path, driver: str = "gcc") -> dict:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires SysV AMD64 Linux")
    out = out.resolve()
    old = build(out / "old", driver, False)
    new = build(out / "new", driver, True)
    (out / "client.c").write_text(CLIENT)
    (out / "receive.S").write_text(RECEIVER)
    subprocess.run(
        [driver, "client.c", "receive.S", "-ldl", "-o", "client"], cwd=out, check=True
    )
    observations = [
        tuple(
            map(int, subprocess.check_output([out / "client", lib], text=True).split())
        )
        for lib, _ in (old, new)
    ]
    if observations != [(73, 10203), (73, 90102)]:
        raise ValueError(f"unexpected transport {observations}")
    comparison = abicheck_cli.run(
        old[0], new[0], out, headers=([old[1]], [new[1]]), stem="hooks"
    )
    step = comparison.steps[0]
    if step.exit not in abicheck_cli.ANSWER_EXITS:
        raise ValueError(step.stderr_tail)
    report = abicheck_cli.parse((out / comparison.reports["report"]).read_text())

    # Only the three incoming registers read by the frozen callback are observable.
    def measured(encoded: int) -> dict[str, int]:
        return {
            "rdi": encoded // 10000,
            "rsi": (encoded // 100) % 100,
            "rdx": encoded % 100,
        }

    result = dict(
        forward_preserved=True,
        callback_preserved=False,
        observations=observations,
        before=measured(observations[0][1]),
        after=measured(observations[1][1]),
        verdict=report["verdict"],
        exit=step.exit,
        findings=[
            (c["kind"], c["symbol"], c.get("field_name")) for c in report["changes"]
        ],
    )
    (out / "callback.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--driver", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    result = run(args.out, args.driver)
    raise SystemExit(
        0
        if result["exit"] == 4
        and ("type_field_type_changed", "Hooks", "callback") in result["findings"]
        else 1
    )
