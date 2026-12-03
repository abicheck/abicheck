"""Reorder four fields at fixed size, observing the physical argument and trailing marker."""

import os
import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

# At entry SysV passes the adjacent-float layout as SSE + INTEGER,
# interleaved as INTEGER + INTEGER. Return both candidate marker registers.
ENTRY = """
.text
.globl inspect
.type inspect,@function
inspect:
    movq %rsi,%rax
    ret
.size inspect,.-inspect
.globl other
.type other,@function
other:
    movq %rdx,%rax
    ret
.size other,.-other
.section .note.GNU-stack,"",@progbits
"""
CLIENT = """
#include "api.h"
#include <stdio.h>
int main(void){
    struct Item p={.a=5,.b=7,.x=11,.y=13};
    unsigned long rsi=inspect(p,37L,43L), rdx=other(p,37L,43L);
    printf("%d %d %ld", rsi==37, rdx==37, marker(p,37L,43L));
}
"""


def measure(root, backend):
    versions = []
    for interleaved in (False, True):
        path = root / str(int(interleaved))
        path.mkdir()
        fields = (
            "float a; int x; float b; int y;" if interleaved else "float a,b; int x,y;"
        )
        hdr = path / "api.h"
        hdr.write_text(
            f"struct Item {{ {fields} }};\n"
            + "".join(
                f"unsigned long {name}(struct Item,long,long);\n"
                for name in ("inspect", "other", "marker")
            )
        )
        (path / "entry.S").write_text(ENTRY)
        (path / "provider.c").write_text(
            '#include "api.h"\n_Static_assert(sizeof(struct Item)==16,"size");'
            "unsigned long marker(struct Item p,long m,long n){return m==37;}"
        )
        so = path / "libcall.so"
        subprocess.run(
            [
                "gcc",
                "-std=c17",
                "-shared",
                "-s",
                "-fPIC",
                "provider.c",
                "entry.S",
                "-o",
                so,
            ],
            cwd=path,
            check=True,
        )
        client = path / "client"
        subprocess.run(
            ["gcc", "-std=c17", "-x", "c", "-", "-L.", "-lcall", "-o", client],
            input=CLIENT,
            cwd=path,
            text=True,
            check=True,
        )
        snap = snapshot(
            so, [hdr], version="1", is_cxx=False, backend=backend, gcc_options=None
        )
        versions.append((path, client, snap))
    rows = []
    for old, (_, client, before) in enumerate(versions):
        for new, (path, _, after) in enumerate(versions):
            actual = subprocess.check_output(
                [client],
                timeout=10,
                text=True,
                env={**os.environ, "LD_LIBRARY_PATH": str(path)},
            )
            expected = f"{1 - old} {old} {int(old == new)}"
            _judgement = CHECKER.judge(before, after)
            verdict, _, _, findings = (
                _judgement.verdict,
                _judgement.kinds,
                _judgement.disclosed,
                _judgement.findings,
            )
            row = dict(
                old=old,
                new=new,
                actual=actual,
                expected=expected,
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
            rows.append(row)
            if actual != expected or verdict != (
                "NO_CHANGE" if old == new else "BREAKING"
            ):
                raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "gcc")
