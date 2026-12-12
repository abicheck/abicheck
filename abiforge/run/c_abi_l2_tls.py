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
        pthread_join(thread, &failure) || failure || slot[0] != 31)
        return 96;
    return 17;
}
"""


def build_tls_model(folder: Path, variant: str, cc: str) -> tuple[str, dict[str, str]]:
    model = {
        "old": "global-dynamic",
        "control": "local-dynamic",
        "break": "initial-exec",
    }[variant]
    (folder / "api.h").write_text(_HEADER)
    (folder / "api.c").write_text(_PROVIDER)
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            f"-ftls-model={model}",
            "api.c",
            "-Wl,-soname,libbridge.so",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    relocation = "R_X86_64_TPOFF64" if variant == "break" else "R_X86_64_DTPMOD64"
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
