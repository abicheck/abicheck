# SPDX-License-Identifier: Apache-2.0
"""Frozen C client for aliasing among public ELF data exports."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .c_abi_l2_elf_versions import remove_elf_section_table

_HEADER = """\
extern int primary;
extern int alternate;
extern int mirror;
int witness(void);
"""

_CLIENT = """\
#include <dlfcn.h>

int main(void) {
    if (witness())
        return 99;
    void *library = dlopen("libbridge.so", RTLD_NOW);
    if (!library)
        return 98;
    int *first = dlsym(library, "primary");
#ifdef VERSIONED_ALIAS
    int *mirror_address = dlvsym(library, "mirror", "ALIAS_1");
    int *latest = dlsym(library, "mirror");
    if (!latest || latest != dlsym(library, "alternate"))
        return 95;
#else
    int *mirror_address = dlsym(library, "mirror");
#endif
    if (!first || !mirror_address)
        return 97;
    *first = 31;
    if (first == mirror_address && *mirror_address == 31)
        return 17;
    if (first != mirror_address && *mirror_address == 29)
        return 29;
    return 96;
}
"""


_TLS_CLIENT = """\
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>

struct observation {
    void *library;
    uintptr_t address;
    int result;
};

static void *observe(void *argument) {
    struct observation *thread = argument;
    int *first = dlsym(thread->library, "primary");
#ifdef VERSIONED_ALIAS
    int *mirror_address = dlvsym(thread->library, "mirror", "ALIAS_1");
    int *latest = dlsym(thread->library, "mirror");
    if (!latest || latest != dlsym(thread->library, "alternate")) {
        thread->result = 95;
        return NULL;
    }
#else
    int *mirror_address = dlsym(thread->library, "mirror");
#endif
    if (!first || !mirror_address || *first != 17) {
        thread->result = 97;
        return NULL;
    }
    thread->address = (uintptr_t)first;
    *first = 41;
    if (first == mirror_address && *mirror_address == 41)
        thread->result = 17;
    else if (first != mirror_address && *mirror_address == 29)
        thread->result = 29;
    else
        thread->result = 96;
    return NULL;
}

int main(void) {
    if (witness())
        return 99;
    void *library = dlopen("libbridge.so", RTLD_NOW);
    if (!library)
        return 98;
    struct observation main_thread = {.library = library};
    struct observation other_thread = {.library = library};
    observe(&main_thread);
    pthread_t worker;
    if (pthread_create(&worker, NULL, observe, &other_thread) || pthread_join(worker, NULL))
        return 95;
    if (main_thread.address == other_thread.address || main_thread.result != other_thread.result)
        return 94;
    return main_thread.result;
}
"""


def build_object_alias(
    folder: Path,
    variant: str,
    cc: str,
    *,
    weak: bool = False,
    versioned: bool = False,
    tls: bool = False,
) -> tuple[str, dict[str, str]]:
    target = "alternate" if variant == "break" else "primary"
    directive = "equ" if variant == "control" else "set"
    padding = 80 if variant == "control" else 16
    binding = "weak" if weak else "globl"
    internal_mirror = "mirror_v1" if versioned else "mirror"
    alias_name = "mirror@ALIAS_1" if versioned else "mirror"
    symbol_type = "tls_object" if tls else "object"
    versions = (
        ".symver mirror_v1,mirror@ALIAS_1,remove\n"
        f".globl mirror_v2\n.type mirror_v2,@{symbol_type}\n.size mirror_v2,4\n"
        ".set mirror_v2,alternate\n.symver mirror_v2,mirror@@ALIAS_2,remove"
        if versioned
        else ""
    )
    ld_flags = ["-Wl,--version-script=aliases.map"] if versioned else []
    if versioned:
        (folder / "aliases.map").write_text("ALIAS_1 {}; ALIAS_2 {};\n")
    section = '.tdata,"awT",@progbits' if tls else '.data,"aw",@progbits'
    (folder / "api.h").write_text(
        _HEADER.replace("extern int", "extern _Thread_local int") if tls else _HEADER
    )
    (folder / "api.c").write_text('#include "api.h"\nint witness(void) { return 0; }\n')
    (folder / "alias.s").write_text(
        f"""\
.section {section}
.p2align 6
.zero {padding}
.globl primary
.type primary,@{symbol_type}
.size primary,4
primary:
.long 17
.zero 28
.globl alternate
.type alternate,@{symbol_type}
.size alternate,4
alternate:
.long 29
.{binding} {internal_mirror}
.type {internal_mirror},@{symbol_type}
.size {internal_mirror},4
.{directive} {internal_mirror},{target}
{versions}
.section .note.GNU-stack,"",@progbits
"""
    )
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "alias.s",
            "-Wl,-soname,libbridge.so",
            *ld_flags,
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    output = subprocess.check_output(
        ["readelf", "--dyn-syms", "--wide", "libbridge.so"],
        cwd=folder,
        text=True,
    )
    objects = {}
    observed_binding = None
    for line in output.splitlines():
        words = line.split()
        if (
            len(words) == 8
            and words[3] == ("TLS" if tls else "OBJECT")
            and words[-1]
            in {
                "primary",
                "alternate",
                alias_name,
                "mirror@@ALIAS_2",
            }
        ):
            objects[words[-1]] = int(words[1], 16)
            if words[-1] == alias_name:
                observed_binding = words[4]
    if (
        not {"primary", "alternate", alias_name} <= set(objects)
        or objects["primary"] == objects["alternate"]
        or objects[alias_name] != objects[target]
        or (versioned and objects.get("mirror@@ALIAS_2") != objects["alternate"])
        or observed_binding != ("WEAK" if weak else "GLOBAL")
    ):
        raise ValueError(f"{folder}: ELF object alias should refer to {target}")
    if versioned and variant != "old":
        remove_elf_section_table(folder / "libbridge.so")
    client = _TLS_CLIENT if tls else _CLIENT
    if versioned:
        client = "#define _GNU_SOURCE\n#define VERSIONED_ALIAS\n" + client
    return client, {
        "elf_object_alias": f"{alias_name} shares storage with {target}",
        "elf_mirror_binding": observed_binding or "",
    }
