# SPDX-License-Identifier: Apache-2.0
"""Build one library per option choice and measure its record from outside."""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.build_options import Build, Layout
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

HEADER = """\
#pragma once
#if defined(__AVX512F__)
#define ALIGNED alignas(64)
#elif defined(__AVX2__)
#define ALIGNED alignas(32)
#else
#define ALIGNED alignas(8)
#endif
struct ALIGNED Packet {
    unsigned char lead;
    ALIGNED unsigned char lane[8];
#ifdef WIDE_ID
    unsigned long long wide;
#endif
#ifdef _OPENMP
    unsigned char lock[80];
#endif
    unsigned int tail;
};
extern "C" unsigned packet_tail(const Packet *packet);
extern "C" int packet_layout(unsigned index);
"""
# The order of Layout's fields.
_NUMBERS = """\
#ifdef WIDE_ID
#define WIDE_AT int(__builtin_offsetof(Packet, wide))
#else
#define WIDE_AT -1
#endif
#ifdef _OPENMP
#define LOCK_AT int(__builtin_offsetof(Packet, lock))
#else
#define LOCK_AT -1
#endif
#define LAYOUT                                                             \\
    int(sizeof(Packet)), int(alignof(Packet)), WIDE_AT, LOCK_AT,           \\
        int(__builtin_offsetof(Packet, tail))
"""
_PROVIDER = f"""\
#include "api.hpp"
{_NUMBERS}
unsigned packet_tail(const Packet *packet) {{ return packet->tail; }}
int packet_layout(unsigned index) {{
    static const int numbers[] = {{ LAYOUT }};
    return index < 5 ? numbers[index] : -2;
}}
"""
# The client passes integers only, so it is safe against every build.
_CLIENT = """\
#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    void *library = argc == 2 ? dlopen(argv[1], RTLD_NOW | RTLD_LOCAL) : 0;
    if (!library) { fputs(argc == 2 ? dlerror() : "usage", stderr); return 2; }
    int (*number)(unsigned) = (int (*)(unsigned))dlsym(library, "packet_layout");
    if (!number || !dlsym(library, "packet_tail") || number(5) != -2) return 3;
    for (unsigned i = 0; i < 5; ++i) printf("%d ", number(i));
    return 0;
}
"""
_PROBE = f"""\
#include "api.hpp"
{_NUMBERS}
extern const int probe[];
const int probe[] = {{ LAYOUT }};
"""

LIBRARY = "libpacket.so"
COMMON = ("-std=c++17", "-O2", "-g0", "-fPIC", "-shared", "-s")
OPENMP_RUNTIME = "libiomp5.so"


@dataclass(frozen=True)
class Toolchain:
    """A driver plus the directories its run-time libraries load from."""

    driver: str
    runtime: tuple[str, ...]
    openmp_stand_in: str | None
    client: str


def prepare(root: Path, driver: str) -> Toolchain:
    """Build the client and make sure ``-qopenmp`` can link.

    The driver adds ``-liomp5`` whenever ``-qopenmp`` is on the command line.
    Some installations do not ship that library. Then an empty one takes its
    place: the fixture has no parallel code and calls nothing from it.
    """
    source = root / "client.cpp"
    source.write_text(_CLIENT, encoding="utf-8")
    client = root / "client"
    run([driver, "-O2", "-g0", str(source), "-ldl", "-o", str(client)], root)
    runtime = []
    for name in ("libimf.so", OPENMP_RUNTIME):
        found = Path(run([driver, f"-print-file-name={name}"], root).stdout.strip())
        if found.is_absolute() and found.exists():
            runtime.append(str(found.resolve().parent))
    stand_in = None
    empty = root / "empty.cpp"
    empty.write_text("", encoding="utf-8")
    trial = [driver, "-qopenmp", "-shared", "-fPIC", str(empty), "-o", "trial.so"]
    if run(trial, root, check=False).returncode:
        folder = root / "openmp-stand-in"
        folder.mkdir()
        run(
            [
                *(driver, "-shared", "-fPIC", f"-Wl,-soname,{OPENMP_RUNTIME}"),
                *(str(empty), "-o", str(folder / OPENMP_RUNTIME)),
            ],
            root,
        )
        stand_in = str(folder)
        runtime.append(stand_in)
    return Toolchain(driver, tuple(dict.fromkeys(runtime)), stand_in, str(client))


def command(tools: Toolchain, build: Build) -> list[str]:
    """One command that compiles and links, as a small project would write it."""
    return [
        *(tools.driver, *COMMON, *build.tokens),
        *(f"-Wl,-soname,{LIBRARY}", "provider.cpp", "-o", LIBRARY),
    ]


def write_database(folder: Path, tools: Toolchain, build: Build) -> Path:
    path = folder / "compile_commands.json"
    entry = {
        "directory": str(folder),
        "file": "provider.cpp",
        "command": shlex.join(command(tools, build)),
        "output": LIBRARY,
    }
    path.write_text(json.dumps([entry], indent=2) + "\n", encoding="utf-8")
    return path


def _environment(tools: Toolchain) -> list[str]:
    # The stand-in is not an option under test, so it stays off the recorded
    # command and reaches the linker through the environment.
    paths = ":".join(tools.runtime)
    link = [f"LIBRARY_PATH={tools.openmp_stand_in}"] if tools.openmp_stand_in else []
    return ["env", *link, f"LD_LIBRARY_PATH={paths}"]


def layout_of(numbers: list[str]) -> Layout:
    return Layout(*map(int, numbers))


def build_library(folder: Path, tools: Toolchain, build: Build) -> dict[str, object]:
    """Build one release and return what the client, linker and ELF file show."""
    folder.mkdir(parents=True)
    (folder / "api.hpp").write_text(HEADER, encoding="utf-8")
    (folder / "provider.cpp").write_text(_PROVIDER, encoding="utf-8")
    write_database(folder, tools, build)
    run([*_environment(tools), *command(tools, build)], folder)
    library = folder / LIBRARY
    release_sections(run(["readelf", "-SW", library], folder).stdout)
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != {"packet_tail", "packet_layout"}:
        raise ValueError(f"{build.name}: unexpected exports {sorted(exports)}")
    seen = run([*_environment(tools), tools.client, library], folder).stdout.split()
    if layout_of(seen) != build.layout:
        raise ValueError(f"{build.name}: measured {seen}, expected {build.layout}")
    dynamic = run(["readelf", "-dW", library], folder).stdout
    needed = re.findall(r"\(NEEDED\).*\[(.+)\]", dynamic)
    linked = {
        # LLVM installs its own runtime under this name too.
        "openmp": bool({OPENMP_RUNTIME, "libomp.so.5"} & {*needed}),
        "static_stdcxx": "libstdc++.so.6" not in needed,
        "static_gcc": "libgcc_s.so.1" not in needed,
        "static_intel": "libintlc.so.5" not in needed,
        "symbolic": "SYMBOLIC" in dynamic,
        "now": "NOW" in dynamic,
    }
    # The driver links the OpenMP run time even when the option is cancelled.
    wanted = {name: name == build.link for name in linked}
    wanted["openmp"] = build.openmp != "none"
    if linked != wanted:
        raise ValueError(f"{build.name}: link shows {linked}, expected {wanted}")
    return {
        "layout": [int(n) for n in seen],
        "needed": needed,
        "link_effects": sorted(name for name, on in linked.items() if on),
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
    }


def probe_layout(folder: Path, driver: str, build: Build) -> Layout:
    """Compile only, and read the numbers from the assembly text."""
    folder.mkdir(parents=True)
    (folder / "api.hpp").write_text(HEADER, encoding="utf-8")
    (folder / "probe.cpp").write_text(_PROBE, encoding="utf-8")
    arguments = [driver, "-std=c++17", "-O2", "-g0", *build.tokens]
    text = run([*arguments, "-S", "probe.cpp", "-o", "-"], folder).stdout
    numbers = re.findall(r"^\s*\.long\s+(\d+)", text.partition("\nprobe:")[2], re.M)
    if len(numbers) != 5:
        raise ValueError(f"{build.name}: no layout constant in the assembly")
    # The assembler prints -1 as an unsigned word.
    return layout_of([str(int(n) - (int(n) >> 31 << 32)) for n in numbers])
