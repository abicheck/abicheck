# SPDX-License-Identifier: Apache-2.0
"""Native producer and loader witnesses for the AMD64 C boundary."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

INTERPOSERS = {"dependency_object_shadow": "OBJECT", "dependency_ifunc_shadow": "IFUNC"}


def build_shadow(
    folder: Path, variant: str, cc: str, kind: str
) -> tuple[str, dict[str, str]]:
    """Freeze both importers. Resolve an address without calling data as code."""
    (folder / "api.h").write_text("#define _GNU_SOURCE\nvoid *entry(void);\n")
    build = [cc, "-shared", "-fPIC", "-s", "-O2"]

    def library(name: str, source: str, *links: str) -> None:
        soname = f"lib{name}.so"
        (folder / f"{name}.c").write_text(source + "\n")
        subprocess.run(
            [
                *build,
                f"{name}.c",
                "-L.",
                "-Wl,--no-as-needed",
                *links,
                "-Wl,-rpath,$ORIGIN",
                f"-Wl,-soname,{soname}",
                "-o",
                soname,
            ],
            cwd=folder,
            check=True,
        )

    if variant == "old":
        library("bias", "int bias(void){return 17;}")
    else:
        for name in ("bias", "codec", "bridge"):
            shutil.copyfile(
                folder.parent / "old" / f"lib{name}.so", folder / f"lib{name}.so"
            )
    shadow = "int marker(void) {return 9;}"
    if variant == "control":
        shadow += ' __attribute__((visibility("hidden"))) int bias = 29;'
    if variant == "break":
        shadow += (
            " int bias=29;"
            if kind == "OBJECT"
            else """
static int implementation(void) {return 29;}
static int (*choose(void))(void) {return implementation;}
int bias(void) __attribute__((ifunc("choose")));
"""
        )
    library("shadow", shadow)
    if variant == "old":
        library(
            "codec",
            "int bias(void); void *lookup(void) {return (void*)bias;}",
            "-lshadow",
            "-lbias",
        )
        library(
            "bridge",
            '#include "api.h"\nvoid *lookup(void); void *entry(void){return lookup();}',
            "-lcodec",
        )

    def symbol(provider: str) -> list[str]:
        table = subprocess.check_output(
            ["readelf", "--dyn-syms", "--wide", f"lib{provider}.so"],
            cwd=folder,
            text=True,
        )
        return [
            "IFUNC"
            if "<OS specific>:" in line and line.split()[5] == "10"
            else line.split()[3]
            for line in table.splitlines()
            if line.split() and line.split()[-1] == "bias"
        ]

    if symbol("bias") != ["FUNC"] or symbol("shadow") != (
        [kind] if variant == "break" else []
    ):
        raise ValueError(f"{folder}: unexpected provider symbol kind")
    client = """#include <dlfcn.h>
#include <string.h>
int main(void) {
    Dl_info info;
    void *p = entry();
    void *handle = dlopen("libbias.so", RTLD_NOW|RTLD_NOLOAD);
    if (!handle || !p || !dladdr(p,&info)) return 97;
    void *direct = dlsym(handle,"bias");
    if (!direct || dlsym(RTLD_DEFAULT,"bias") != p) return 94;
    const char *name = strrchr(info.dli_fname,'/');
    if (!name) return 96;
    if (p == direct && !strcmp(name+1,"libbias.so")) return 17;
    if (p != direct && !strcmp(name+1,"libshadow.so")) return 29;
    return 95;
}"""
    return client, {"shadow_kind": kind if variant == "break" else "absent"}


def build_go_packet(
    folder: Path, variant: str, cc: str, go: str
) -> tuple[str, dict[str, str]]:
    fields = (
        "int second; int first;" if variant == "break" else "int first; int second;"
    )
    (folder / "packet.h").write_text(f"#pragma once\nstruct Packet {{ {fields} }};\n")
    (folder / "api.h").write_text(
        '#include "packet.h"\nint bridge_value(struct Packet p);\n'
    )
    (folder / "exports.map").write_text("{ global: bridge_value; local: *; };\n")
    extra = "+ 0" if variant == "control" else ""
    (folder / "bridge.go").write_text(f"""package main
// #cgo LDFLAGS: -Wl,--version-script=${{SRCDIR}}/exports.map
// #include "packet.h"
import "C"
//export bridge_value
func bridge_value(p C.struct_Packet) C.int {{ return p.first {extra} }}
func main() {{}}
""")
    subprocess.run(
        [
            go,
            "build",
            "-buildmode=c-shared",
            "-ldflags=-s -w",
            "-o",
            "libbridge.so",
            "bridge.go",
        ],
        env={
            **os.environ,
            "CGO_ENABLED": "1",
            "CGO_LDFLAGS_ALLOW": r"-Wl,--version-script=.*",
            "GOCACHE": os.environ.get("GOCACHE")
            or str(folder.parent.parent / "go-cache"),
        },
        cwd=folder,
        check=True,
    )
    # Check both a valid public facade and a deliberately stale pointer prototype.
    verify = [cc, "-std=c11", "-Werror", "-fsyntax-only", "-x", "c", "-"]
    preamble = '#include "libbridge.h"\n'
    subprocess.run(
        verify, input=preamble + '#include "api.h"\n', cwd=folder, text=True, check=True
    )
    stale = subprocess.run(
        verify,
        input=preamble + "int bridge_value(struct Packet *p);\n",
        cwd=folder,
        text=True,
        capture_output=True,
    )
    if not stale.returncode or "bridge_value" not in stale.stderr:
        raise ValueError("cgo failed to reject the incompatible pointer declaration")
    return "int main(void) { struct Packet p={17,29}; return bridge_value(p); }", {
        "cgo_header": "value accepted, pointer rejected"
    }
