# SPDX-License-Identifier: Apache-2.0
"""Freeze a glibc client of a public GNU indirect function or data symbol."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_CLIENT = """\
#include <dlfcn.h>
#include <link.h>
#include <stdint.h>

struct resolved_address {
    uintptr_t address;
    int executable;
};

static int locate(struct dl_phdr_info *info, size_t size, void *argument) {
    (void)size;
    struct resolved_address *result = argument;
    for (size_t i = 0; i < info->dlpi_phnum; ++i) {
        const ElfW(Phdr) *segment = &info->dlpi_phdr[i];
        uintptr_t start = info->dlpi_addr + segment->p_vaddr;
        if (segment->p_type == PT_LOAD && result->address >= start
            && result->address - start < segment->p_memsz) {
            result->executable = (segment->p_flags & PF_X) != 0;
            return 1;
        }
    }
    return 0;
}

int main(void) {
    void *library = dlopen("libbridge.so", RTLD_NOW | RTLD_LOCAL);
    if (!library)
        return 99;
    void *address = dlsym(library, "entry");
    if (!address)
        return 98;
    struct resolved_address result = {.address = (uintptr_t)address};
    if (!dl_iterate_phdr(locate, &result))
        return 97;
    int value = result.executable ? ((int (*)(void))address)() : *(int *)address;
    if (value != (result.executable ? 17 : 29))
        return 96;
    return result.executable == EXPECT_CALLABLE ? 17 : 29;
}
"""


def build_ifunc_storage(
    folder: Path, family: str, variant: str, cc: str
) -> tuple[str, dict[str, str]]:
    baseline_callable = family == "ifunc_to_object"
    callable_export = baseline_callable != (variant == "break")
    header = "int entry(void);\n" if baseline_callable else "extern int entry;\n"
    (folder / "api.h").write_text("#define _GNU_SOURCE\n" + header)
    if callable_export:
        name = "replay" if variant == "control" else "implementation"
        source = (
            f"static int {name}(void) {{ return 17; }}\n"
            f"static int (*resolve(void))(void) {{ return {name}; }}\n"
            'int entry(void) __attribute__((ifunc("resolve")));\n'
        )
    else:
        source = "int entry = 0x1d;\n" if variant == "control" else "int entry = 29;\n"
    (folder / "api.c").write_text(source)
    subprocess.run(
        [
            cc,
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "-Wl,-soname,libbridge.so",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    dynsym = subprocess.check_output(
        ["readelf", "--dyn-syms", "--wide", "libbridge.so"], cwd=folder, text=True
    )
    entry_type = "IFUNC" if callable_export else "OBJECT"
    shown_type = r"(?:IFUNC|<OS specific>:\s+10)" if callable_export else "OBJECT"
    if not re.search(
        rf"\s{shown_type}\s+GLOBAL\s+DEFAULT\s+\d+\s+entry$", dynsym, re.M
    ):
        raise ValueError(f"{folder}: expected a public {entry_type} export")
    return (
        f"#define EXPECT_CALLABLE {int(baseline_callable)}\n" + _CLIENT,
        {"elf_export_kind": entry_type},
    )
