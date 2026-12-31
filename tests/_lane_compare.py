# SPDX-License-Identifier: Apache-2.0
"""Build two versions of one library and compare them through the CLI in the
three evidence lanes a user has: a stripped library with its header (castxml
or clang), and a library with DWARF and no header."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command

LANES = ("castxml", "clang", "dwarf")
HEADER_LANES = LANES[:2]

#: Marks for a module that builds ELF libraries and runs both header backends.
MARKS = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
    pytest.mark.skipif(
        not all(shutil.which(tool) for tool in ("gcc", "castxml", "clang", "strip")),
        reason="needs gcc, castxml, clang and strip",
    ),
]


@dataclass(frozen=True)
class LaneResult:
    returncode: int
    verdict: str
    changes: tuple[tuple[str, str, str], ...]  # kind, symbol, severity

    @property
    def kinds(self) -> set[str]:
        return {kind for kind, _symbol, _severity in self.changes}


def run(*argv: object, cwd: Path | None = None) -> str:
    done = subprocess.run(
        [str(a) for a in argv], capture_output=True, text=True, cwd=cwd, timeout=120
    )
    assert done.returncode == 0, f"{argv}\n{done.stdout}\n{done.stderr}"
    return done.stdout


def build_side(
    directory: Path,
    header: str,
    source: str,
    *,
    cxx: bool = False,
    link: tuple[str, ...] = (),
) -> Path:
    directory.mkdir(parents=True)
    (directory / "lib.h").write_text(header + "\n", encoding="utf-8")
    unit = directory / ("lib.cpp" if cxx else "lib.c")
    unit.write_text(source + "\n", encoding="utf-8")
    library = directory / "liblib.so"
    driver = "g++" if cxx else "gcc"
    # A client records the library's own name, so the loader takes either side's
    # library. Mach-O spells it as an install name.
    mach_o = sys.platform == "darwin"
    identity = "-install_name,@rpath/" if mach_o else "-soname,"
    flags = ("-g", "-shared", "-fPIC", "-w", f"-Wl,{identity}liblib.so")
    run(driver, *flags, unit, *link, "-o", library)
    strip = "-x" if mach_o else "--strip-unneeded"
    run("strip", strip, "-o", directory / "stripped.so", library)
    return directory


def compare_sides(old: Path, new: Path, lane: str, *, cxx: bool = False) -> LaneResult:
    out = new / f"{lane}.json"
    binary = "liblib.so" if lane == "dwarf" else "stripped.so"
    argv: list[object] = ["compare", old / binary, new / binary, "-o", f"json={out}"]
    if lane != "dwarf":
        argv += [
            "--header",
            f"old={old / 'lib.h'}",
            "--header",
            f"new={new / 'lib.h'}",
            "--set",
            f"compile.lang={'c++' if cxx else 'c'}",
            "--set",
            f"compile.frontend={lane}",
        ]
    done = subprocess.run(
        abicheck_command(*(str(a) for a in argv)),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert out.exists(), done.stdout + done.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    return LaneResult(
        done.returncode,
        report["verdict"],
        tuple((c["kind"], c["symbol"], c["severity"]) for c in report["changes"]),
    )


def client_output(sides: tuple[Path, Path], source: str, work: Path) -> list[str]:
    """What a client built against the old side prints with each side's library;
    ``"unresolved"`` when it no longer loads or binds."""
    old, new = sides
    unit = work / "client.c"
    unit.write_text(source + "\n", encoding="utf-8")
    client = work / "client"
    run("gcc", "-w", f"-I{old}", unit, old / "liblib.so", "-o", client)
    # Both loaders look a library up by its file name in these directories.
    mach_o = sys.platform == "darwin"
    path = "DYLD_LIBRARY_PATH" if mach_o else "LD_LIBRARY_PATH"
    bind = "DYLD_BIND_AT_LAUNCH" if mach_o else "LD_BIND_NOW"
    missing = "Symbol not found" if mach_o else "symbol lookup error"
    output = []
    for side in (old, new):
        env = {path: str(side), bind: "1"}
        if sys.platform == "win32":
            # The Windows loader searches PATH for the imported DLL name.
            env = {**os.environ, "PATH": str(side) + os.pathsep + os.environ["PATH"]}
        loaded = subprocess.run(
            [str(client)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        # STATUS_ENTRYPOINT_NOT_FOUND, distinct from a missing DLL.
        unresolved = (
            (loaded.returncode & 0xFFFFFFFF == 0xC0000139)
            if sys.platform == "win32"
            else missing in loaded.stderr
        )
        # A client that failed for any other reason shows nothing about the library.
        assert unresolved or loaded.returncode == 0, loaded.stderr
        output.append("unresolved" if unresolved else loaded.stdout.strip())
    return output
