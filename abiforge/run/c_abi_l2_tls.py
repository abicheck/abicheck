# SPDX-License-Identifier: Apache-2.0
"""TLS relocation and dynamic-loader witnesses for the native C ABI matrix."""

from __future__ import annotations

import subprocess
from pathlib import Path

_HEADER = "unsigned char *entry(void);\n"
_PROVIDER = """\
#include "api.h"
static _Thread_local unsigned char payload[65536] = {17};
unsigned char *entry(void) { return payload; }
"""
_CLIENT = """\
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>

static unsigned char *(*get_slot)(void);

static void *worker(void *main_slot) {
    unsigned char *slot = get_slot();
    if (slot == main_slot || slot[0] != 17)
        return main_slot;
    slot[0] = 29;
    return slot[0] == 29 ? NULL : main_slot;
}

int main(void) {
    void *library = dlopen("libbridge.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        fprintf(stderr, "%s\\n", dlerror());
        return 29;
    }
    get_slot = (unsigned char *(*)(void))dlsym(library, "entry");
    if (!get_slot)
        return 98;
    unsigned char *slot = get_slot();
    if (slot[0] != 17)
        return 97;
    slot[0] = 31;
    pthread_t thread;
    void *failure;
    if (pthread_create(&thread, NULL, worker, slot) ||
        pthread_join(thread, &failure))
        return 96;
    return failure || slot[0] != 31 ? 29 : 17;
}
"""


def build_tls_case(
    folder: Path, family: str, variant: str, cc: str
) -> tuple[str, dict[str, str]]:
    header = _HEADER
    provider = _PROVIDER
    if family == "tls_model":
        model = {
            "old": "global-dynamic",
            "control": "local-dynamic",
            "break": "initial-exec",
        }[variant]
        flags = [f"-ftls-model={model}"]
        relocation = "R_X86_64_TPOFF64" if variant == "break" else "R_X86_64_DTPMOD64"
    elif family == "tls_desc":
        cc = "gcc"
        dialect = "gnu2" if variant == "descriptor" else "gnu"
        model = dialect
        flags = [f"-mtls-dialect={dialect}"]
        relocation = (
            "R_X86_64_TLSDESC" if variant == "descriptor" else "R_X86_64_DTPMOD64"
        )
    else:
        storage = {"old": "_Thread_local ", "control": "__thread ", "break": ""}[
            variant
        ]
        header += f"extern {storage}unsigned char payload[65536];\n"
        provider = provider.replace("static _Thread_local ", storage)
        flags = []
        model = ""
        relocation = ""
    (folder / "api.h").write_text(header)
    (folder / "api.c").write_text(provider)
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            *flags,
            "api.c",
            "-Wl,-soname,libbridge.so",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    if family == "tls_symbol_kind":
        symbols = subprocess.check_output(
            ["readelf", "--dyn-syms", "--wide", "libbridge.so"], cwd=folder, text=True
        )
        payload = [
            row.split() for row in symbols.splitlines() if row.endswith(" payload")
        ]
        kind = "OBJECT" if variant == "break" else "TLS"
        if len(payload) != 1 or payload[0][3] != kind:
            raise ValueError(f"{folder}: expected {kind} symbol payload")
        return _CLIENT, {"tls_symbol_kind": kind}
    relocations = subprocess.check_output(
        ["readelf", "-rW", "libbridge.so"], cwd=folder, text=True
    )
    match = next(
        (
            line.strip()
            for line in relocations.splitlines()
            if relocation in line.split()
        ),
        "",
    )
    if not match:
        raise ValueError(f"{folder}: expected {relocation} for {model} TLS")
    return _CLIENT, {"tls_access_model": model, "tls_relocation": match}
