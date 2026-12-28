# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen dlopen client holding an exception after dlclose."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_exceptions import EXCEPTION_PINS, ExceptionPin
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_exceptions import _replay_exception_matrix

_HEADER = """\
using Hook = void (*)();
extern "C" void entry(Hook on_destroy);
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <exception>
#include <link.h>

constexpr char library[] = "./libpilot.so";
static unsigned destructions;
static void destroyed() { ++destructions; }

static int contains_base(dl_phdr_info* info, size_t, void* data) {
    return info->dlpi_addr == *static_cast<ElfW(Addr)*>(data);
}

int main() {
    void* original = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!original) return 1;
    auto raise = reinterpret_cast<decltype(&entry)>(dlsym(original, "entry"));
    link_map* map = nullptr;
    if (!raise || dlinfo(original, RTLD_DI_LINKMAP, &map) != 0 || !map) return 2;
    ElfW(Addr) original_base = map->l_addr;

    std::exception_ptr pending;
    try { raise(destroyed); }
    catch (...) { pending = std::current_exception(); }
    if (!pending || destructions != 0) return 3;

    if (dlclose(original) != 0 || destructions != 0) std::_Exit(4);
    const bool mapped = dl_iterate_phdr(contains_base, &original_base) != 0;
    void* probe = dlopen(library, RTLD_NOW | RTLD_NOLOAD);
    if (mapped != (probe != nullptr)) std::_Exit(5);
    if (!mapped) {
        // Destroying the exception here could jump into an unmapped DSO.
        // Report the failed lifetime promise without unwinding this frame.
        std::puts("0 0");
        if (std::fflush(stdout) != 0) std::_Exit(6);
        std::_Exit(0);
    }

    pending = {};
    if (destructions != 1 || dlclose(probe) != 0) return 7;
    std::puts("1 1");
}
"""


def _provider(profile: ExceptionPin, *, control: bool) -> Source:
    volatile_control = "volatile " if control else ""
    code = f"""\
#include "api.h"
#include <cstdlib>
#include <dlfcn.h>

struct Failure {{
    Hook on_destroy;
    ~Failure() {{ on_destroy(); }}
}};
static volatile unsigned mode = {profile.value};
extern "C" void entry(Hook on_destroy) {{
    {volatile_control}unsigned current = mode;
    int flags = RTLD_NOW | RTLD_NOLOAD;
    if (current == 2) flags |= RTLD_NODELETE;
    void* self = dlopen("./libpilot.so", flags);
    if (!self) std::abort();
    // Keeping one explicit reference and promoting NODELETE are both
    // compatible with this one-load contract.
    if (current != 1 && dlclose(self) != 0) std::abort();
    throw Failure{{on_destroy}};
}}
"""
    return Source(_HEADER, code, is_cxx=True)


def replay_exception_unload(root: Path, compiler: str = "g++") -> dict[str, Any]:
    released = ExceptionPin.NODELETE
    return _replay_exception_matrix(
        root,
        compiler,
        _CLIENT,
        _provider(released, control=False),
        released.observations,
        (
            (
                variant.label,
                _provider(variant, control=variant == released),
                variant.observations,
            )
            for variant in EXCEPTION_PINS
        ),
        client_flags=("-ldl",),
        export_map="{ global: entry; local: *; };\n",
        link_provider=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    receipt = replay_exception_unload(args.output, args.compiler)
    (args.output / "exception-unload-summary.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
