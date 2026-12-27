# SPDX-License-Identifier: Apache-2.0
"""Independent Clang witnesses. Never call across incompatible signatures."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from abiforge.model.clang_abi import Axis, Pair, flags
from abiforge.run.linux_calibration import release_sections

_LOADER = """
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    if (argc != 4) return 2;
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fputs(dlerror(), stderr); return 3; }
    void *symbol = dlsym(lib, argv[2]);
    if (!strcmp(argv[3], "size")) {
        if (!symbol) return 4;
        printf("%u\\n", ((unsigned (*)(void))symbol)());
    } else {
        puts(symbol ? "present" : "absent");
    }
    return dlclose(lib);
}
"""


def _run(args: list[str], cwd: Path) -> str:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=90)
    if proc.returncode:
        raise ValueError(f"{args} failed ({proc.returncode}): {proc.stderr[:600]}")
    return proc.stdout


def loader(root: Path, cc: str) -> Path:
    source = root / "client.c"
    source.write_text(_LOADER, encoding="utf-8")
    client = root / "client"
    _run([cc, "-std=c17", "-O2", "-g0", str(source), "-ldl", "-o", str(client)], root)
    return client


def _operand(ir: str, symbol: str) -> str:
    """Read a unary definition, independently of ABIcheck's declaration probes."""
    (line,) = [
        s for s in ir.splitlines() if s.startswith("define ") and f"@{symbol}(" in s
    ]
    arg = line.split(f"@{symbol}(", 1)[1].split("%0", 1)[0]
    if "byval(" in arg:
        return "byval"
    for extension in ("signext", "zeroext"):
        if extension in arg.split():
            return extension
    if arg.startswith("<"):
        return arg.split(">", 1)[0] + ">"
    return arg.split()[0]


def _measure(
    axis: Axis, ir: str, symbols: dict[str, int], library: Path, client: Path
) -> str:
    symbol = axis.subject
    if axis.kind is None:
        if symbol not in symbols or "attributes #" not in ir:
            raise ValueError(f"missing control evidence for {symbol}")
        if axis.probe == "common":
            (line,) = [
                s
                for s in ir.splitlines()
                if s.startswith("@ticket = ") and "global i32" in s
            ]
            return "common" if "common" in line.split() else "global"
        if axis.probe == "plt" and "@puts(" in ir:
            return "nonlazybind" if "nonlazybind" in ir else "plt"
        if axis.probe == "frame":
            return "all" if '"frame-pointer"="all"' in ir else "omit"
        if axis.probe == "red-zone":
            return "disabled" if "noredzone" in ir else "enabled"
        raise ValueError(axis.probe)
    if axis.probe == "ir":
        symbol = "decode" if symbol == "<char>" else symbol
        if symbol not in symbols:
            raise ValueError(f"missing exported function {symbol}")
        return _operand(ir, symbol)
    if axis.probe == "elf-size":
        return str(symbols[symbol])
    size = axis.probe in ("sizeof", "enum")
    if size:
        symbol = "measure_" + symbol
    value = _run(
        [str(client), str(library), symbol, "size" if size else "lookup"],
        library.parent,
    ).strip()
    if not size and ((symbol in symbols) != (value == "present")):
        raise ValueError(f"loader disagrees with .dynsym for {symbol}")
    return value


def build(
    root: Path,
    cc: str,
    client: Path,
    pair: Pair,
    cell: tuple[int, int],
    *,
    released: bool = False,
    compile_database: bool = False,
) -> tuple[Path, Path, tuple[str, str]]:
    root.mkdir()
    header = root / "api.h"
    declarations = [axis.header for axis in pair.axes]
    if pair.cxx:
        declarations.append('extern "C" {')
    declarations.append('__attribute__((visibility("default"))) int release_id(void);')
    declarations.extend(
        f"unsigned measure_{a.subject}(void);"
        for a in pair.axes
        if a.probe in ("sizeof", "enum")
    )
    if pair.cxx:
        declarations.append("}")
    header.write_text("\n".join(declarations) + "\n", encoding="utf-8")
    impl = ['#include "api.h"', *(axis.body for axis in pair.axes)]
    # An invariant public C API keeps the provider loadable and nonempty
    # even when both optional entry points disappear.
    if pair.cxx:
        impl.append('extern "C" {')
    impl.append(
        '__attribute__((visibility("default"))) int release_id(void){return 1;}'
    )
    for axis in pair.axes:
        if axis.probe in ("sizeof", "enum"):
            tag = "struct" if axis.probe == "sizeof" else "enum"
            impl.append(
                f"unsigned measure_{axis.subject}(void) {{return sizeof({tag} {axis.subject});}}"
            )
    if pair.cxx:
        impl.append("}")
    if not released:
        impl.append(
            "static __attribute__((used)) int private_revision(void){return 29;}"
        )
    source = root / ("provider.cpp" if pair.cxx else "provider.c")
    source.write_text("\n".join(impl) + "\n", encoding="utf-8")
    library = root / "libprobe.so"
    cmd = [cc, *flags(pair, cell), "-fPIC", "-g0", "-Werror", source.name]
    if compile_database:
        (root / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "directory": str(root),
                        "file": source.name,
                        "arguments": [*cmd, "-c", "-o", "provider.o"],
                    }
                ]
            )
            + "\n",
            encoding="utf-8",
        )
    _run(
        [
            *cmd,
            "-shared",
            "-s",
            "-Wl,-soname,libprobe.so",
            "-o",
            str(library),
            *(["-lstdc++"] if pair.cxx else []),
        ],
        root,
    )
    release_sections(_run(["readelf", "-SW", str(library)], root))
    symbols = {
        match[2]: int(match[1], 16)
        for match in re.finditer(
            r"^\w+\s+([0-9a-fA-F]+)\s+\w\s+(\S+)$",
            _run(["nm", "-DS", "--defined-only", str(library)], root),
            re.M,
        )
    }
    if not symbols.get("release_id"):
        raise ValueError("missing stable entry point")
    ir = (
        _run([*cmd, "-S", "-emit-llvm", "-o", "-"], root)
        if any(axis.probe == "ir" or axis.kind is None for axis in pair.axes)
        else ""
    )
    a, b = (_measure(axis, ir, symbols, library, client) for axis in pair.axes)
    return library, header, (a, b)
