# SPDX-License-Identifier: Apache-2.0
"""Run frozen clients for ELF release pairs and compare them at L2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import snapshot, verify_release_evidence
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import _run

AARCH64 = "aarch64-linux-gnu"
AMD64 = "x86_64-linux-gnu"


@dataclass(frozen=True)
class VersionedImport:
    symbol: str
    version: str
    source: str


@dataclass(frozen=True)
class Probe:
    soname: str
    header: str
    header_version: Callable[[Path], str]
    input_headers: Callable[[Path], tuple[Path, ...]]
    runtime_version: str
    source: str
    checks: tuple[str, ...]
    imports: tuple[str, ...]
    versioned_import: VersionedImport | None = None

    def main_source(self) -> str:
        declarations = "\n".join(f"int {check}(void);" for check in self.checks)
        calls = "\n".join(
            f'    if ((status = {check}())) {{ fprintf(stderr, "{check}: %d\\n", status); return 1; }}\n'
            f'    puts("{check}");'
            for check in self.checks
        )
        return (
            f"#include <stdio.h>\n#include <{self.header}>\n"
            f"{declarations}\nint main(void) {{\n"
            f"    int status;\n    puts({self.runtime_version});\n{calls}\n    return 0;\n}}\n"
        )


@dataclass(frozen=True)
class ArmRuntime:
    sysroot: Path
    gcc_toolchain: Path
    linker: str
    emulator: str

    @property
    def compiler_flags(self) -> tuple[str, ...]:
        return (
            f"--target={AARCH64}",
            f"--sysroot={self.sysroot}",
            f"--gcc-toolchain={self.gcc_toolchain}",
        )


def _require_elf(path: Path, machine: str) -> None:
    with path.open("rb") as file:
        elf = ELFFile(file)
        if elf["e_machine"] != machine or elf.elfclass != 64 or not elf.little_endian:
            raise ValueError(f"{path}: expected a 64-bit little-endian {machine} ELF")


@dataclass(frozen=True)
class Release:
    header: Path
    library: Path

    def verify(self, machine: str, soname: str) -> None:
        _require_elf(self.library, machine)
        if not (self.library.parent / soname).samefile(self.library):
            raise ValueError(f"{soname} must resolve to the supplied library")
        dynamic = _run(["readelf", "-d", str(self.library)], self.library.parent)
        if not any(
            "(SONAME)" in line and f"[{soname}]" in line
            for line in dynamic.splitlines()
        ):
            raise ValueError(f"expected {soname} SONAME")


def _execute(
    client: Path, release: Release, arm: ArmRuntime | None
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "LC_ALL": "C"}
    loader_path = f"LD_LIBRARY_PATH={release.library.parent}"
    if arm:
        command = [arm.emulator, "-L", str(arm.sysroot), "-E", loader_path, str(client)]
    else:
        command = [str(client)]
        env["LD_LIBRARY_PATH"] = str(release.library.parent)
    return subprocess.run(
        command,
        cwd=client.parent,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def _run_client(
    client: Path, release: Release, arm: ArmRuntime | None, probe: Probe
) -> str:
    native = _execute(client, release, arm)
    if native.returncode:
        raise ValueError(
            f"{client.name}: exit {native.returncode}: {native.stderr.strip()}"
        )
    version = probe.header_version(release.header)
    actual = native.stdout.splitlines()
    if actual != [version, *probe.checks]:
        raise ValueError(
            f"{client.name}: expected {version} and all checks, got {actual}"
        )
    return actual[0]


def _client(
    work: Path,
    compiler: str,
    optimization: str,
    old: Release,
    new: Release,
    arm: ArmRuntime | None,
    probe: Probe,
) -> dict[str, Any]:
    work.mkdir()
    target_flags = arm.compiler_flags if arm else ()
    for filename, source in (
        ("main.c", probe.main_source()),
        ("checks.c", probe.source),
    ):
        (work / filename).write_text(source, encoding="utf-8")
        _run(
            [
                compiler,
                *target_flags,
                "-std=c17",
                optimization,
                "-Wall",
                "-Werror",
                "-I",
                str(old.header.parent),
                "-c",
                filename,
                "-o",
                filename + ".o",
            ],
            work,
        )
    client = work / "client"
    _run(
        [
            compiler,
            *target_flags,
            *([f"--ld-path={arm.linker}"] if arm else []),
            "main.c.o",
            "checks.c.o",
            str(old.library),
            "-Wl,-z,now",
            "-o",
            "client",
        ],
        work,
    )
    _require_elf(client, "EM_AARCH64" if arm else "EM_X86_64")
    dynamic = _run(["readelf", "-d", "client"], work)
    if not any(
        "(NEEDED)" in line and f"[{probe.soname}]" in line
        for line in dynamic.splitlines()
    ):
        raise ValueError(f"the executable has no dependency on {probe.soname}")
    undefined = _run(["nm", "-D", "--undefined-only", "client"], work)
    imports = {
        line.split()[-1].partition("@")[0]
        for line in undefined.splitlines()
        if line.split()
    }
    missing = set(probe.imports) - imports
    if missing:
        raise ValueError(f"the frozen client is missing imports: {sorted(missing)}")
    return {
        "compiler": _run([compiler, "--version"], work).splitlines()[0],
        "optimization": optimization,
        "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        "loaded_versions": [
            _run_client(client, old, arm, probe),
            _run_client(client, new, arm, probe),
        ],
        "checks_passed": list(probe.checks),
        "verified_imports": sorted(probe.imports),
    }


def _versioned_import(
    root: Path,
    clang: str,
    old: Release,
    new: Release,
    arm: ArmRuntime | None,
    check: VersionedImport,
    l2: dict[str, Any],
) -> dict[str, str] | None:
    exported = _run(["nm", "-D", "--defined-only", str(old.library)], root)
    versions = _run(["readelf", "--version-info", str(new.library)], root)
    if f"{check.symbol}@@{check.version}" not in exported.split() or re.search(
        rf"\bName: {re.escape(check.version)}(?:\s|$)", versions
    ):
        return None
    findings = {(row[0], row[1]) for row in l2["findings"]}
    if ("SYMBOL_VERSION_NODE_REMOVED", check.version) not in findings:
        raise ValueError(f"L2 did not report the missing version node {check.version}")
    if ("FUNC_REMOVED_ELF_ONLY", check.symbol) not in findings:
        raise ValueError(f"L2 did not report the missing export {check.symbol}")

    work = root / "versioned-import"
    work.mkdir()
    (work / "client.c").write_text(check.source, encoding="utf-8")
    client = work / "client"
    _run(
        [
            clang,
            *(arm.compiler_flags if arm else ()),
            *([f"--ld-path={arm.linker}"] if arm else []),
            "-std=c17",
            "-O2",
            "-Wall",
            "-Werror",
            "-I",
            str(old.header.parent),
            "client.c",
            str(old.library),
            "-Wl,-z,now",
            "-o",
            str(client),
        ],
        work,
    )
    _require_elf(client, "EM_AARCH64" if arm else "EM_X86_64")
    imports = _run(["nm", "-D", "--undefined-only", str(client)], work)
    binding = f"{check.symbol}@{check.version}"
    if binding not in imports.split():
        raise ValueError(f"frozen client is missing {binding}")
    supported = _execute(client, old, arm)
    if supported.returncode != 0:
        raise ValueError(f"released versioned client failed: {supported.stderr}")
    replacement = _execute(client, new, arm)
    if replacement.returncode != 1 or not re.search(
        rf"version [`']{re.escape(check.version)}' not found", replacement.stderr
    ):
        raise ValueError(
            f"expected loader rejection for {binding}, got "
            f"{replacement.returncode}: {replacement.stderr}"
        )
    return {
        "import": binding,
        "released": "executed",
        "replacement": "version-not-found",
        "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
    }


def _arm_features(release: Release) -> list[str]:
    notes = _run(["readelf", "-n", str(release.library)], release.library.parent)
    return sorted(
        {
            feature.strip()
            for line in notes.splitlines()
            if "AArch64 feature:" in line
            for feature in line.partition("AArch64 feature:")[2].split(",")
            if feature.strip() in {"BTI", "PAC"}
        }
    )


def _verify_arm_features(
    old: Release, new: Release, l2: dict[str, Any]
) -> dict[str, list[str]]:
    before, after = _arm_features(old), _arm_features(new)
    findings = [
        (row[0], row[1], row[4], row[5])
        for row in l2["findings"]
        if row[0].startswith("BRANCH_PROTECTION_")
    ]
    expected = []
    if before != after:
        kind = "WEAKENED" if set(before) - set(after) else "IMPROVED"
        expected.append(
            (
                f"BRANCH_PROTECTION_{kind}",
                ".note.gnu.property",
                ", ".join(before) or "(none)",
                ", ".join(after) or "(none)",
            )
        )
    if findings != expected:
        raise ValueError(f"L2 branch protection differs from readelf: {findings}")
    return {"old": before, "new": after}


def replay(
    root: Path,
    old: Release,
    new: Release,
    clang: str,
    gcc: str | None,
    probe: Probe,
    *,
    arm: ArmRuntime | None = None,
) -> dict[str, Any]:
    machine = "EM_AARCH64" if arm else "EM_X86_64"
    old.verify(machine, probe.soname)
    new.verify(machine, probe.soname)
    if any(release.header.name != probe.header for release in (old, new)):
        raise ValueError(f"expected {probe.header} for both releases")
    if arm is None and gcc is None:
        raise ValueError("GCC is required for the native client profiles")
    target_flags = arm.compiler_flags if arm else ()
    if probe.header_version(old.header) == probe.header_version(new.header):
        raise ValueError("the frozen client test requires different library versions")
    snapshots = []
    for side, release in (("old", old), ("new", new)):
        snap = snapshot(
            release.library,
            [release.header],
            version=side,
            is_cxx=False,
            backend="clang",
            compiler=clang,
            public_dump=True,
            gcc_options=shlex.join(
                [*target_flags, "-std=c17", "-I", str(release.header.parent)]
            ),
        )
        verify_release_evidence(snap, "clang")
        snapshots.append(snap)
    profiles = (
        (("clang-O2", clang, "-O2"), ("clang-O0", clang, "-O0"))
        if arm
        else (("clang", clang, "-O2"), ("gcc", gcc, "-O0"))
    )
    clients = {}
    for name, compiler, opt in profiles:
        assert compiler is not None
        clients[name] = _client(root / name, compiler, opt, old, new, arm, probe)
    l2 = _judge(*snapshots)
    removed_import = (
        _versioned_import(root, clang, old, new, arm, probe.versioned_import, l2)
        if probe.versioned_import
        else None
    )
    return {
        "soname": probe.soname,
        "target": AARCH64 if arm else AMD64,
        "execution": _run([arm.emulator, "--version"], root).splitlines()[0]
        if arm
        else "native",
        "headers": [
            {
                "version": probe.header_version(release.header),
                "sha256": {
                    header.relative_to(
                        release.header.parent
                    ).as_posix(): hashlib.sha256(header.read_bytes()).hexdigest()
                    for header in probe.input_headers(release.header)
                },
            }
            for release in (old, new)
        ],
        "libraries": [
            hashlib.sha256(release.library.read_bytes()).hexdigest()
            for release in (old, new)
        ],
        "clients": clients,
        "l2": l2,
        **({"versioned_import_probe": removed_import} if removed_import else {}),
        **(
            {"arm_branch_protection": _verify_arm_features(old, new, l2)} if arm else {}
        ),
    }


def main(probe: Probe) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("old-header", "old-library", "new-header", "new-library"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target", choices=(AMD64, AARCH64), default=AMD64)
    parser.add_argument("--sysroot", type=Path, help="target sysroot for AArch64")
    parser.add_argument(
        "--gcc-toolchain", type=Path, help="prefix for target startup files"
    )
    parser.add_argument("--qemu", default="qemu-aarch64")
    args = parser.parse_args()
    clang = which("clang-19")
    if not clang:
        parser.error("Clang 19 is required")
    arm = None
    gcc = None
    if args.target == AARCH64:
        linker, emulator = which("ld.lld-19"), which(args.qemu)
        if args.sysroot is None or not linker or not emulator:
            parser.error("AArch64 requires --sysroot, LLD 19 and qemu-aarch64")
        sysroot = args.sysroot.resolve()
        gcc_toolchain = args.gcc_toolchain or sysroot / "usr"
        arm = ArmRuntime(sysroot, gcc_toolchain.resolve(), linker, emulator)
    else:
        if args.sysroot or args.gcc_toolchain:
            parser.error("--sysroot and --gcc-toolchain apply to AArch64")
        gcc = which("gcc")
        if not gcc:
            parser.error("GCC is required for the native client profiles")
    old = Release(args.old_header.resolve(), args.old_library.resolve())
    new = Release(args.new_header.resolve(), args.new_library.resolve())
    with tempfile.TemporaryDirectory() as tmp:
        result = replay(Path(tmp).resolve(), old, new, clang, gcc, probe, arm=arm)
    args.output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
