# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Change kinds that need a target other than the host's native library.

clang and lld link for every target they know, so one Linux host builds the
AArch64, RISC-V, MIPS, FreeBSD, Windows and macOS files these kinds are about.
Nothing here runs the result: abicheck reads it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests._real_builds import Pair, Tree, case, check, compare_pair, ld64

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="cross-builds from Linux"),
]

_F = "int f(int x) { return x; }\n"
_LLD = ("clang", "ld.lld")


def _elf(flags: str) -> Tree:
    link = "-shared -fPIC -nostdlib -fuse-ld=lld"
    return Tree({"a.c": _F}, (f"clang {link} {flags} a.c -o l.so",))


_AARCH64 = "--target=aarch64-linux-gnu"
_BTI = f"{_AARCH64} -mbranch-protection=standard"
_RISCV = "--target=riscv64-linux-gnu -march=rv64gc"


def _pie(loader: str) -> Tree:
    flags = "-fPIE -pie -nostdlib -fuse-ld=lld -Wl,-e,f"
    return Tree(
        {"a.c": _F}, (f"clang {flags} -Wl,--dynamic-linker,{loader} a.c -o l.so",)
    )


def _abi_tag(major: int, minor: int) -> Tree:
    note = '.section .note.ABI-tag,"a",@note\n.long 4,16,1\n.asciz "GNU"\n'
    body = f"{note}.long 0,{major},{minor},0\n.text\n.globl f\nf: ret\n"
    return Tree({"a.s": body}, ("clang -shared -nostdlib -fuse-ld=lld a.s -o l.so",))


ELF = [
    case(
        "branch_protection_weakened",
        old=_elf(_BTI),
        new=_elf(_AARCH64),
        needs=_LLD,
    ),
    case(
        "branch_protection_improved",
        old=_elf(_AARCH64),
        new=_elf(_BTI),
        needs=_LLD,
    ),
    case(
        "elf_endianness_changed",
        old=_elf("--target=mips-linux-gnu"),
        new=_elf("--target=mipsel-linux-gnu"),
        needs=_LLD,
    ),
    case(
        "elf_abi_flags_changed",
        old=_elf(f"{_RISCV} -mabi=lp64"),
        new=_elf(f"{_RISCV} -mabi=lp64d"),
        needs=_LLD,
    ),
    case(
        "elf_osabi_changed",
        old=_elf("--target=x86_64-linux-gnu"),
        new=_elf("--target=x86_64-unknown-freebsd"),
        needs=_LLD,
    ),
    case(
        "interpreter_changed",
        old=_pie("/lib64/ld-linux-x86-64.so.2"),
        new=_pie("/lib/ld-musl-x86_64.so.1"),
        needs=_LLD,
    ),
    case(
        "os_deployment_floor_raised",
        old=_abi_tag(3, 2),
        new=_abi_tag(5, 4),
        needs=_LLD,
        id="linux_kernel_floor",
    ),
]

_ENTRY = "int DllMain(void *a, unsigned b, void *c) { return 1; }\n"
_PE_F = "__declspec(dllexport) int f(int x) { return x; }\n" + _ENTRY
_PE_TOOLS = ("clang", "lld-link", "llvm-lib")


def _dll(link: str = "", arch: str = "x86_64", source: str = _PE_F) -> Tree:
    return Tree(
        {"a.c": source, "dep.def": "LIBRARY dep.dll\nEXPORTS\nd\n"},
        (
            "llvm-lib /def:dep.def /machine:x64 /out:dep.lib",
            f"clang --target={arch}-pc-windows-msvc -c a.c -o a.obj",
            "lld-link /dll /nodefaultlib /entry:DllMain /out:l.dll a.obj " + link,
        ),
    )


_IMPORTER = (
    "__declspec(dllimport) int d(void);\n"
    "__declspec(dllexport) int f(int x) { return d(); }\n"
    "int __delayLoadHelper2(void *a, void *b) { return 0; }\n" + _ENTRY
)


def _ordinals(first: str, second: str) -> Tree:
    """A DLL whose two exports take ordinals 1 and 2, and an app importing #1."""
    target = "clang --target=x86_64-pc-windows-msvc -c"
    return Tree(
        {
            "a.c": _F + "int g(int x) { return x + 1; }\n" + _ENTRY,
            "l.def": f"LIBRARY l\nEXPORTS\n{first} @1\n{second} @2\n",
            "i.def": f"LIBRARY l.dll\nEXPORTS\n{first} @1 NONAME\n",
            "m.c": f"__declspec(dllimport) int {first}(int);\n"
            f"int start(void) {{ return {first}(1); }}\n",
        },
        (
            f"{target} a.c -o a.obj",
            "lld-link /dll /nodefaultlib /entry:DllMain /out:l.dll /def:l.def a.obj",
            "llvm-lib /def:i.def /machine:x64 /out:i.lib",
            f"{target} m.c -o m.obj",
            "lld-link /nodefaultlib /entry:start /subsystem:console /out:app.exe"
            " m.obj i.lib",
        ),
    )


PE = [
    case(
        "pe_machine_changed",
        old=_dll(),
        new=_dll(arch="aarch64"),
        artifact="l.dll",
        needs=_PE_TOOLS,
    ),
    case(
        "pe_hardening_weakened",
        old=_dll(),
        new=_dll("/dynamicbase:no"),
        artifact="l.dll",
        needs=_PE_TOOLS,
    ),
    case(
        "pe_hardening_improved",
        old=_dll("/dynamicbase:no"),
        new=_dll(),
        artifact="l.dll",
        needs=_PE_TOOLS,
    ),
    case(
        "pe_forwarder_changed",
        old=_dll("/export:g=A.g"),
        new=_dll("/export:g=B.g"),
        artifact="l.dll",
        needs=_PE_TOOLS,
    ),
    case(
        "pe_import_load_mode_changed",
        old=_dll("dep.lib", source=_IMPORTER),
        new=_dll("dep.lib /delayload:dep.dll", source=_IMPORTER),
        artifact="l.dll",
        needs=_PE_TOOLS,
    ),
    case(
        "pe_ordinal_retargeted",
        old=_ordinals("f", "g"),
        new=_ordinals("g", "f"),
        artifact="l.dll",
        args=("--used-by", "{old}/app.exe"),
        needs=_PE_TOOLS,
    ),
    case(
        "os_deployment_floor_raised",
        old=_dll("/subsystem:windows,6.0"),
        new=_dll("/subsystem:windows,10.0"),
        artifact="l.dll",
        needs=_PE_TOOLS,
        id="windows_floor",
    ),
]

_MACHO = ("clang", ld64())


def _tbd(name: str) -> str:
    return (
        "--- !tapi-tbd\ntbd-version: 4\ntargets: [ x86_64-macos ]\n"
        f"install-name: /lib{name}.dylib\nexports:\n"
        f"  - targets: [ x86_64-macos ]\n    symbols: [ _{name} ]\n...\n"
    )


def _dylib(
    flags: str = "", arch: str = "x86_64", floor: str = "11.0", kind: str = "-dylib"
) -> Tree:
    config = 'deployment:\n  runtime_floors:\n    MACOS_DEPLOYMENT_TARGET: "11.0"\n'
    return Tree(
        {"a.c": _F, "A.tbd": _tbd("A"), "B.tbd": _tbd("B"), "c.yml": config},
        (
            f"clang --target={arch}-apple-macos{floor} -c a.c -o a.o",
            f"{ld64()} {kind} -arch {arch} -platform_version macos {floor} {floor}"
            f" -undefined dynamic_lookup {flags} -o l.dylib a.o",
        ),
    )


MACHO = [
    case(
        "macho_cpu_type_changed",
        old=_dylib(),
        new=_dylib(arch="arm64"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "macho_filetype_changed",
        old=_dylib(),
        new=_dylib(kind="-bundle"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "macho_linkage_flags_changed",
        old=_dylib(),
        new=_dylib("-flat_namespace"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "macho_reexport_changed",
        old=_dylib("-reexport_library A.tbd"),
        new=_dylib("-reexport_library B.tbd"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "compat_version_changed",
        old=_dylib("-compatibility_version 1.0"),
        new=_dylib("-compatibility_version 2.0"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "library_version_downgraded",
        old=_dylib("-current_version 2.0"),
        new=_dylib("-current_version 1.0"),
        artifact="l.dylib",
        needs=_MACHO,
    ),
    case(
        "macos_deployment_target_raised",
        old=_dylib(),
        new=_dylib(floor="13.0"),
        artifact="l.dylib",
        args=("--config", "{new}/c.yml"),
        needs=_MACHO,
    ),
]


def _symvers(*exports: tuple[str, str]) -> Tree:
    rows = (
        f"0x{crc:08x}\t{name}\tvmlinux\t{export}\t\n"
        for crc, (name, export) in enumerate(exports, 1)
    )
    return Tree({"Module.symvers": "".join(rows)})


KERNEL = [
    case(
        "kabi_symbol_added",
        old=_symvers(("a", "EXPORT_SYMBOL")),
        new=_symvers(("a", "EXPORT_SYMBOL"), ("b", "EXPORT_SYMBOL")),
        artifact="Module.symvers",
    ),
    case(
        "kabi_symbol_removed",
        old=_symvers(("a", "EXPORT_SYMBOL"), ("b", "EXPORT_SYMBOL")),
        new=_symvers(("a", "EXPORT_SYMBOL")),
        artifact="Module.symvers",
    ),
    case(
        "kabi_export_type_changed",
        old=_symvers(("a", "EXPORT_SYMBOL")),
        new=_symvers(("a", "EXPORT_SYMBOL_GPL")),
        artifact="Module.symvers",
    ),
]


def _sycl(*plugins: tuple[str, str], runtime: str = "libsycl.so") -> Tree:
    """A SYCL runtime with its ``name -> C source`` plugin libraries."""
    files = {"src/s.c": _F}
    commands = [f"gcc -shared -fPIC src/s.c -o {runtime}"]
    for i, (name, source) in enumerate(plugins):
        files[f"src/p{i}.cpp"] = source
        folder = Path(name).parent
        commands += [
            f"mkdir -p {folder}",
            f"g++ -shared -fPIC src/p{i}.cpp -o {name}",
        ]
    commands += [f"cp {runtime} l.so", "rm -r src"]
    return Tree(files, tuple(commands))


_PI = (
    'extern "C" int piPluginInit() { return 1; }\n'
    'extern "C" int piEnqueueKernelLaunch() { return 1; }\n'
)
_PI_MORE = _PI + 'extern "C" int piextFoo() { return 1; }\n'
_ZERO = "libpi_level_zero.so"
_OPENCL = "libpi_opencl.so"
_GXX = ("gcc", "g++")


def _pi_version(version: str) -> str:
    return (
        f'{_PI}static const char SupportedVersion[] = "{version}";\n'
        'extern "C" const char *version() { return SupportedVersion; }\n'
    )


SYCL = [
    case(
        "sycl_plugin_added",
        old=_sycl((_ZERO, _PI)),
        new=_sycl((_ZERO, _PI), (_OPENCL, _PI)),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_plugin_removed",
        old=_sycl((_ZERO, _PI), (_OPENCL, _PI)),
        new=_sycl((_ZERO, _PI)),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_pi_entrypoint_added",
        old=_sycl((_ZERO, _PI)),
        new=_sycl((_ZERO, _PI_MORE)),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_pi_entrypoint_removed",
        old=_sycl((_ZERO, _PI_MORE)),
        new=_sycl((_ZERO, _PI)),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_pi_version_changed",
        old=_sycl((_ZERO, _pi_version("14.37.1"))),
        new=_sycl((_ZERO, _pi_version("15.40.2"))),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_plugin_search_path_changed",
        old=_sycl((_ZERO, _PI)),
        new=_sycl((_ZERO, _PI), (f"sycl/{_OPENCL}", _PI)),
        artifact="libsycl.so",
        needs=_GXX,
    ),
    case(
        "sycl_implementation_changed",
        old=_sycl((_ZERO, _PI)),
        new=_sycl((_ZERO, _PI), runtime="libacpp-rt.so"),
        artifact="l.so",
        needs=_GXX,
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), [*ELF, *PE, *MACHO, *KERNEL, *SYCL])
def test_a_built_file_produces_and_explains_the_kind(
    kinds: tuple[str, ...], pair: Pair, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)
