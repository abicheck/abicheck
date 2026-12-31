# SPDX-License-Identifier: Apache-2.0
"""Record the tool and runtime identities for the Linux AMD64 reference builds."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

_COMMON = ["-O2", "-g", "-fPIC", "-march=x86-64", "-mtune=generic", "-fno-lto"]
_CXX = ["-std=c++20", "-fexceptions", "-frtti", "-D_GLIBCXX_USE_CXX11_ABI=1"]
_LINK = ["-fuse-ld=bfd", "-Wl,-z,now"]
_C_BODY = """
#if !defined(__x86_64__) || !defined(__LP64__) || !defined(__SSE2__) || defined(__AVX__)
#error unexpected platform
#endif
_Static_assert(sizeof(long) == 8 && sizeof(void *) == 8 && sizeof(int) == 4, "LP64");
struct Pair { long x; double y; };
struct Pair rotate(struct Pair p) { return (struct Pair){p.x+1, p.y-1}; }
"""
_CXX_BODY = """
#include <stdexcept>
#include <string>
#if !defined(__GXX_RTTI) || !defined(__EXCEPTIONS) || !_GLIBCXX_USE_CXX11_ABI
#error unexpected C++ runtime
#endif
extern "C" int abi_version() { return __GXX_ABI_VERSION; }
void raise_error(std::string const& s) { throw std::runtime_error(s); }
"""
_CALLER = """
#include <cstdio>
#include <link.h>
#include <stdexcept>
#include <string>
#include <gnu/libc-version.h>
struct Pair { long x; double y; };
extern "C" Pair rotate(Pair);
extern "C" int abi_version();
void raise_error(std::string const&);
static int report(dl_phdr_info *info, size_t, void*) {
    if (*info->dlpi_name == '/') puts(info->dlpi_name);
    return 0;
}
int main() {
    Pair p = rotate({17, 8.5});
    if (p.x != 18 || p.y != 7.5) return 1;
    std::string payload(64, 'a');
    try { raise_error(payload); return 2; }
    catch (std::runtime_error const& e) {
        if (payload != e.what()) return 3;
    }
    printf("%d %s\\n", abi_version(), gnu_get_libc_version());
    return dl_iterate_phdr(report, nullptr);
}
"""


def _identity(path: Path) -> dict[str, str]:
    with path.open("rb") as stream:
        return {
            "file": path.resolve().name,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def _tool(name: str) -> Path:
    path = shutil.which(name)
    if not path:
        raise FileNotFoundError(name)
    return Path(path)


def measure(root: Path) -> dict[str, object]:
    """Use a fresh process per provider/caller pair, with no preloaded libraries."""
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C"}

    def run(*args: str) -> str:
        return subprocess.run(
            args,
            cwd=root,
            env=env,
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            timeout=60,
        ).stdout.strip()

    for name, source in (
        ("pair.c", _C_BODY),
        ("raise.cc", _CXX_BODY),
        ("main.cc", _CALLER),
    ):
        (root / name).write_text(source, encoding="utf-8")
    profiles = {}
    for cc, cxx in (("gcc", "g++"), ("clang", "clang++")):
        flags = [*_COMMON, *_CXX]
        tools = {driver: _identity(_tool(driver)) for driver in (cc, cxx)}
        if cc == "gcc":
            flags += ["-fabi-version=19", "-fabi-compat-version=13"]
            for driver, name in ((cc, "cc1"), (cxx, "cc1plus"), (cc, "as")):
                tools[name] = _identity(_tool(run(driver, f"-print-prog-name={name}")))
        else:
            flags += ["-stdlib=libstdc++"]
        linker = _tool(run(cxx, "-print-prog-name=ld.bfd"))
        tools["ld.bfd"] = _identity(linker)
        cflags = [*_COMMON, "-std=c17"]
        profiles[cc] = {
            "tools": tools,
            "version": run(cxx, "--version").splitlines()[0],
            "linker": run(str(linker), "--version").splitlines()[0],
            "c_flags": cflags,
            "cxx_flags": flags,
            "link_flags": _LINK,
        }
        run(cc, *cflags, "-c", "pair.c", "-o", "pair.o")
        run(
            cxx,
            *flags,
            *_LINK,
            "-shared",
            "-Wl,-soname,libprofile.so",
            "pair.o",
            "raise.cc",
            "-o",
            "libprofile.so",
        )
        run(
            cxx,
            *flags,
            *_LINK,
            "main.cc",
            "-L.",
            "-lprofile",
            "-Wl,-rpath,$ORIGIN",
            "-o",
            f"caller-{cc}",
        )
        (root / "libprofile.so").rename(root / f"{cc}.so")

    observations = {}
    for provider in profiles:
        lib = root / "libprofile.so"
        lib.symlink_to(f"{provider}.so")
        for caller in profiles:
            first, *names = run(f"./caller-{caller}").splitlines()
            abi, glibc = first.split()
            runtime = {
                Path(p).name: _identity(Path(p))
                for p in names
                if Path(p).name != lib.name
            }
            required = {
                "libc.so.6",
                "libgcc_s.so.1",
                "libstdc++.so.6",
                "ld-linux-x86-64.so.2",
            }
            if not required <= runtime.keys() or str(lib) not in names:
                raise ValueError(f"unexpected load set: {names}")
            observations[f"{caller}/{provider}"] = {
                "provider_gxx_abi": int(abi),
                "glibc": glibc,
                "runtime": runtime,
            }
        lib.unlink()
    return {"profiles": profiles, "caller/provider": observations}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(measure(Path(directory)), indent=2, sort_keys=True))
