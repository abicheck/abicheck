# SPDX-License-Identifier: Apache-2.0
"""Frozen repr(C) consumer on Linux AMD64. Rattle requires an explicit checkout."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from abiforge.checkers import abicheck_cli

_DECL = """#include <stdint.h>
struct Pair { uint64_t FIELDS; };
typedef uint64_t (*Callback)(struct Pair);
uint64_t probe(struct Pair p, Callback cb);
"""
_BRIDGE = """#include "old/api.h"
#include <dlfcn.h>
#include <stdlib.h>
uint64_t bridge(struct Pair p, Callback cb) {
    void *so = dlopen(getenv("PAIR_LIBRARY"), RTLD_NOW | RTLD_LOCAL);
    if (!so) abort();
    uint64_t (*fn)(struct Pair, Callback) = dlsym(so, "probe");
    if (!fn) abort();
    return fn(p, cb);
}
"""
_RT = """#[repr(C)]
#[derive(Clone, Copy)]
struct Pair { a: u64, b: u64 }

unsafe extern "C" {
    safe fn bridge(p: Pair, callback: extern "C" fn(Pair) -> u64) -> u64;
}
extern "C" fn receive(p: Pair) -> u64 {
    10 * p.a + p.b
}
fn main() -> u8 {
    let result = bridge(Pair { a: 1, b: 2 }, receive);
    if result == 1234 { 12 } else if result == 2143 { 21 } else { 1 }
}
"""


def configure_module(out: Path, checkout: Path) -> None:
    root = checkout.resolve()
    shutil.copyfile(root / ".bazelversion", out / ".bazelversion")
    (out / ".bazelrc").write_text(f"try-import {root}/user.bazelrc\n")
    (out / "MODULE.bazel").write_text(
        'bazel_dep(name = "rattle")\n'
        f'local_path_override(module_name = "rattle", path = {json.dumps(str(root))})\n'
        'bazel_dep(name = "rules_cc", version = "0.2.18")\n'
    )


def module(out: Path, checkout: Path) -> None:
    configure_module(out, checkout)
    (
        out / "BUILD.bazel"
    ).write_text("""load("@rattle//bazel:rules.bzl", "rattle_binary")
load("@rules_cc//cc:cc_library.bzl", "cc_library")
cc_library(name="loader", srcs=["bridge.c"], hdrs=["old/api.h"], linkopts=["-ldl"])
rattle_binary(name="client", cc_deps=[":loader"], proved=False, deps=["@rattle//library/std"])
""")
    (out / "src").mkdir()
    (out / "src/main.rt").write_text(_RT)


def provider(root: Path, fields: str) -> tuple[Path, Path]:
    root.mkdir(parents=True)
    header = root / "api.h"
    header.write_text(_DECL.replace("FIELDS", fields))
    source = root / "provider.c"
    source.write_text("""#include "api.h"
uint64_t probe(struct Pair p, Callback cb) {
    return (10*p.a+p.b)*100 + cb((struct Pair){.a=3,.b=4});
}
""")
    lib = root / "libpair.so"
    subprocess.run(["gcc", "-g", "-shared", "-fPIC", source, "-o", lib], check=True)
    return lib, header


def run(out: Path, checkout: Path | None = None) -> dict:
    out = out.resolve()
    old = provider(out / "old", "a,b")
    new = provider(out / "new", "b,a")
    (out / "bridge.c").write_text(_BRIDGE)
    (out / "control.c").write_text("""#include "old/api.h"
uint64_t bridge(struct Pair, Callback);
static uint64_t receive(struct Pair p) { return 10*p.a+p.b; }
int main(void) {
    uint64_t result = bridge((struct Pair){1,2}, receive);
    return result == 1234 ? 12 : result == 2143 ? 21 : 1;
}
""")
    subprocess.run(
        ["gcc", "control.c", "bridge.c", "-ldl", "-o", "control"], cwd=out, check=True
    )
    clients = {"c_control": out / "control"}
    if checkout is not None:
        module(out, checkout)
        subprocess.run(["bazel", "build", "//:client"], cwd=out, check=True)
        clients["rattle"] = out / "bazel-bin/client"
    codes = {}
    for name, client in clients.items():
        codes[name] = [
            subprocess.run(
                [client], env={**os.environ, "PAIR_LIBRARY": str(lib)}, timeout=15
            ).returncode
            for lib, _ in (old, new)
        ]
        if codes[name] != [12, 21]:
            raise ValueError(f"unexpected {name} forward/callback pair {codes[name]}")
    check = abicheck_cli.run(
        old[0], new[0], out, headers=([old[1]], [new[1]]), stem="pair"
    )
    if check.steps[0].exit != 4:
        raise ValueError(f"expected a breaking ABI gate: {check.steps[0].stderr_tail}")
    report = abicheck_cli.parse((out / check.reports["report"]).read_text())
    fields = sorted(
        [c["symbol"], c["field_name"], c["old_value"], c["new_value"]]
        for c in report["changes"]
        if c["kind"] == "type_field_offset_changed"
    )
    result = dict(
        clients=codes,
        verdict=report["verdict"],
        exit=check.steps[0].exit,
        fields=fields,
    )
    (out / "ffi.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rattle", type=Path)
    args = parser.parse_args()
    result = run(args.out, args.rattle)
    expected = [["Pair", "a", "0", "64"], ["Pair", "b", "64", "0"]]
    raise SystemExit(
        0 if result["verdict"] == "BREAKING" and result["fields"] == expected else 1
    )
