# SPDX-License-Identifier: Apache-2.0
"""Build and scan Clang providers once per side, then compare directed upgrades."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shlex
import tempfile
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import snapshot, verify_release_evidence
from abiforge.model.clang_routes import ROUTES, Route, schedule
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import _run, loader
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.linux_calibration import release_sections


def prepare(root: Path) -> None:
    for i, name in enumerate(("small", "large")):
        s = root / name
        s.mkdir()
        (s / "map").write_text(
            "{ global: probe; " + ("" if i else "plugin;") + " local: *; };\n"
        )
        (s / "seed").write_text("d" if i else "a")
        (s / "config.h").write_text(
            "#define LARGE_PACKET 1\n" if i else "#undef LARGE_PACKET\n"
        )
        (s / "driver_shape.h").write_text(
            "typedef " + ("long" if i else "int") + " Word;\n"
        )
    (root / "private.map").write_text("{ global: probe; square; local: *; };\n")


def control(name: str, ir: str) -> str:
    indicators = {
        "vfe": '!"Virtual Function Elim", i32 1',
        "stack-align": '!"override-stack-alignment", i32 32',
        "realign": '"stackrealign"',
        "tune": '"tune-cpu"="haswell"',
        "split": '"split-stack"',
    }
    if "@square(" not in ir or "attributes #" not in ir:
        raise ValueError("missing private function IR")
    return "on" if indicators[name] in ir else "off"


def witness(route: Route, client: Path, library: Path, ir: str) -> str:
    cwd = library.parent
    exports = {
        line.split()[-1]
        for line in _run(["nm", "-D", "--defined-only", str(library)], cwd).splitlines()
        if line.split()
    }
    if "probe" not in exports:
        raise ValueError("missing probe")

    def lookup(symbol: str) -> str:
        value = _run([str(client), str(library), symbol, "lookup"], cwd).strip()
        if (symbol in exports) != (value == "present"):
            raise ValueError("loader and dynamic exports disagree")
        return value

    if route.probe == "private":
        if lookup(route.subject) != "present":
            raise ValueError("lost private control API")
        return control(route.name, ir)
    if route.probe == "export":
        return lookup(route.subject)
    if route.probe == "stdlib":
        names = [e for e in exports if e.startswith("_Z6accept")]
        if len(names) != 1 or lookup(names[0]) != "present":
            raise ValueError("missing standard library entry")
        if names[0] == route.subject:
            return "gnu"
        if names[0].startswith("_Z6acceptPKNSt3__112basic_string"):
            return "llvm"
        raise ValueError("unrecognized C++ library")
    return _run([str(client), str(library), "probe", "size"], cwd).strip()


def build(
    root: Path, cc: str, linker: str, client: Path, route: Route, index: int, side: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    work = root / route.name / (side + str(index))
    work.mkdir(parents=True)
    header = work / "api.h"
    linkage = 'extern "C" ' if route.cxx else ""
    header.write_text(
        route.header
        + "\n"
        + linkage
        + '__attribute__((visibility("default"))) unsigned probe(void);\n'
    )
    expr = {
        "size": "sizeof(struct Packet)",
        "offset": "__builtin_offsetof(struct Packet,a)",
    }.get(route.probe, "7")
    source = work / ("provider.cpp" if route.cxx else "provider.c")
    private = (
        "static __attribute__((used)) int revision(void){return 29;}"
        if side == "new"
        else ""
    )
    source.write_text(
        '#include "api.h"\n'
        + route.body
        + "\nunsigned probe(void){return "
        + expr
        + ";}\n"
        + private
        + "\n"
    )
    base = ["-std=c++17" if route.cxx else "-std=c17", "-O2"]
    flags = [t.replace("@/", str(root) + "/") for t in route.choices[index].split()]
    opts = base + ([] if route.name == "link-map" else flags)
    command = [cc, *opts, "-g0", "-fPIC", "-Werror", source.name]
    lto = route.name in {"full-lto", "thin-lto", "vfe"}
    link = [cc]
    if lto:
        _run([*command, "-c", "-o", "provider.o"], work)
        if (work / "provider.o").read_bytes()[:4] != b"BC\xc0\xde":
            raise ValueError("expected LLVM bitcode")
        link.extend(["--ld-path=" + linker, "provider.o"])
    else:
        link = command.copy()
    if route.name == "link-map":
        link.extend(flags)
    if route.name == "split":
        link.extend(["-Xlinker", "--version-script=" + str(root / "private.map")])
    library = work / "libroute.so"
    _run([*link, "-shared", "-s", "-Wl,-soname,libroute.so", "-o", str(library)], work)
    release_sections(_run(["readelf", "-SW", str(library)], work))
    ir = (
        _run([*command, "-S", "-emit-llvm", "-o", "-"], work)
        if route.probe == "private"
        else ""
    )
    value = witness(route, client, library, ir)
    if value != route.values[index % 2]:
        raise ValueError(f"{route.name}/{index}: unexpected witness {value}")
    scans = {}
    for channel, tokens in (("matched", opts), ("default", base)):
        snap = snapshot(
            library,
            [header],
            version=side,
            is_cxx=route.cxx,
            backend="clang",
            gcc_options=shlex.join(tokens),
            compiler=cc,
            public_dump=True,
        )
        verify_release_evidence(snap, "clang")
        scans[channel] = snap
    return {
        "choice": route.choices[index],
        "witness": value,
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
    }, scans


def replay(
    root: Path,
    cc: str,
    linker: str,
    client: Path,
    route: Route,
    cells: tuple[tuple[int, int], ...],
) -> dict[str, Any]:
    providers = {}
    scans = {}
    for n, side in enumerate(("old", "new")):
        for i in sorted({cell[n] for cell in cells}):
            key = side + str(i)
            providers[key], scans[key] = build(root, cc, linker, client, route, i, side)
    rows = {
        f"{i}{j}": {
            c: _judge(scans["old" + str(i)][c], scans["new" + str(j)][c])
            for c in ("matched", "default")
        }
        for i, j in cells
    }
    return {"providers": providers, "rows": rows}


def audit(root: Path, cc: str, *, full: bool = False) -> dict[str, Any]:
    driver = which(cc)
    linker = which("ld.lld-19")
    if (
        not driver
        or not linker
        or (platform.system(), platform.machine()) != ("Linux", "x86_64")
    ):
        raise ValueError("requires native Clang and LLD 19 on Linux AMD64")
    inv = option_inventory(driver)
    check_target(inv["compiler"], inv["target"])
    version = _run([linker, "--version"], root).strip()
    if "LLD 19." not in version:
        raise ValueError("requires LLD 19")
    root = root.resolve()
    prepare(root)
    client = loader(root, driver)
    results = {}
    for route in ROUTES:
        results[route.name] = replay(
            root, driver, linker, client, route, schedule(route, full)
        )
        print(f"measured {route.name}", flush=True)
    return {
        "compiler": inv["compiler"],
        "target": inv["target"],
        "linker": version,
        "help_options": inv["options"],
        "full": full,
        "routes": results,
    }


def main() -> None:
    from abiforge.run.clang_routes_verify import summarize

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang-19")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = audit(Path(temp), args.cc, full=args.full)
    report["summary"] = summarize(report)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(report["summary"]["outcomes"])


if __name__ == "__main__":
    main()
