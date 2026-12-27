"""Observe GCC SysV/MS argument routing with one frozen assembly caller."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.machine_abi_options import (
    BASELINE,
    PROFILES,
    MachineProfile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libroute.so"
_PROVIDER = """
__attribute__((noipa)) static int frame(int a, int b, int c, int d, int fifth, int sixth, int seventh) {
    return a * 1000 + b * 100 + c * 10 + d + fifth + sixth + seventh;
}
int route(int a, int b, int c, int d) { return frame(a, b, c, d, 5, 6, 7) - 18; }
int release_id(void) { return RELEASE_ID; }
"""
_CALLER = """
.text
.globl route_probe
.type route_probe,@function
route_probe:
    subq $40, %rsp
    movl $1, %edi
    movl $2, %esi
    movl $3, %edx
    movl $4, %ecx
    movl $5, %r8d
    movl $6, %r9d
    call route@PLT
    addq $40, %rsp
    ret
.size route_probe, .-route_probe
.section .note.GNU-stack,"",@progbits
"""
_CLIENT = """
#include <stdio.h>
int route_probe(void);
int release_id(void);
int main(void) { printf("%d %d\\n", release_id(), route_probe()); }
"""


def _build(
    directory: Path, source: Path, cc: str, profile: MachineProfile, release_id: int
) -> tuple[Path, Path]:
    directory.mkdir(parents=True)
    library, obj, commands = (
        directory / n for n in (_LIBRARY, "provider.o", "compile_commands.json")
    )
    arguments = [
        cc,
        "-x",
        "c",
        "-std=c17",
        *profile.flags(),
        "-fPIC",
        f"-DRELEASE_ID={release_id}",
        "-c",
        str(source),
        "-o",
        str(obj),
    ]
    run(arguments, directory)
    commands.write_text(
        json.dumps(
            [{"directory": str(directory), "file": str(source), "arguments": arguments}]
        )
    )
    run([cc, "-shared", "-s", f"-Wl,-soname,{_LIBRARY}", obj, "-o", library], directory)
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != {"release_id", "route"}:
        raise ValueError(
            f"{profile.name}: unexpected dynamic exports {sorted(exports)}"
        )
    return library, commands


def _freeze(cc: str, baseline: Path) -> Path:
    directory = baseline.parent
    client, caller = directory / "client", directory / "caller.o"
    # Align the stack for both conventions and reserve the MS shadow area.
    run([cc, "-x", "assembler", "-c", "-", "-o", caller], directory, _CALLER)
    run(
        [cc, "-std=c17", "-x", "c", "-", "-x", "none", caller, baseline, "-o", client],
        directory,
        _CLIENT,
    )
    if "route" not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client does not import route")
    return client


def _call(client: Path, library: Path, profile: MachineProfile, release_id: int) -> int:
    output = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
        library.parent,
    ).stdout
    observed_release, value = map(int, output.split())
    if (observed_release, value) != (release_id, profile.register_result()):
        raise ValueError(f"{profile.name}: frozen client measured {output.strip()!r}")
    return value


def _snapshot(library: Path, version: str, commands: Path | None = None) -> AbiSnapshot:
    return snapshot(
        library,
        [],
        version=version,
        is_cxx=False,
        backend="castxml",
        gcc_options=None,
        build_info=commands,
    )


def _build_judgement(
    old: AbiSnapshot, new: AbiSnapshot, profile: MachineProfile
) -> dict[str, Any]:
    changes: list[tuple[str, str, str | None, str | None]] = []
    verdict = "NO_CHANGE"
    if profile.abi != BASELINE.abi:
        risk = "ABI_RELEVANT_BUILD_FLAG_CHANGED"
        changes.append((risk, "build-option:-mabi", "-mabi=sysv", "-mabi=ms"))
    # The frozen client measures the same result with either frame and at either
    # optimization level, so these are recorded and are no risk.
    if profile.optimization != BASELINE.optimization:
        levels = f"-{BASELINE.optimization}", f"-{profile.optimization}"
        changes.append(("BUILD_CONTEXT_CHANGED", "build-option:optimization", *levels))
    if profile.accumulate != BASELINE.accumulate:
        changes.extend(
            [
                (
                    "BUILD_CONTEXT_CHANGED",
                    "build-option:-maccumulate-outgoing-args",
                    "-maccumulate-outgoing-args",
                    None,
                ),
                (
                    "BUILD_CONTEXT_CHANGED",
                    "build-option:-mno-accumulate-outgoing-args",
                    None,
                    "-mno-accumulate-outgoing-args",
                ),
            ]
        )
    if changes:
        verdict = "COMPATIBLE"
    if profile.abi != BASELINE.abi:
        verdict = "COMPATIBLE_WITH_RISK"
    expected = sorted(changes)
    judgement = CHECKER.judge(old, new)
    observed = sorted(
        (f.kind, f.symbol, f.old_value, f.new_value) for f in judgement.findings
    )
    if observed != expected or judgement.verdict != verdict:
        raise ValueError(
            f"{profile.name}: expected {verdict} {expected}, got {judgement.verdict} {observed}"
        )
    return {"verdict": judgement.verdict, "findings": observed}


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, runtime_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    source = work / "provider.c"
    source.write_text(_PROVIDER)
    runtime_cover = minimum_cover(runtime_only=True)
    joint_cover = minimum_cover(runtime_only=False)
    cover = runtime_cover if runtime_only else joint_cover
    baselib, basedb = _build(work / "baseline", source, cc, BASELINE, 17)
    client = _freeze(cc, baselib)
    control = _call(client, baselib, BASELINE, 17)
    baseline = _snapshot(baselib, "old")
    build_baseline = None if runtime_only else _snapshot(baselib, "old", basedb)
    rows: dict[str, dict[str, Any]] = {}
    for profile in dict.fromkeys(cover.values()) if compact else PROFILES:
        library, commands = _build(work / profile.name, source, cc, profile, 73)
        value = _call(client, library, profile, 73)
        result = CHECKER.judge(baseline, _snapshot(library, "new"))
        if result.verdict != "NO_CHANGE" or result.findings:
            raise ValueError(f"{profile.name}: unexpected stripped ELF result {result}")
        observation: dict[str, Any] = {
            "register_result": value,
            "binary_verdict": result.verdict,
        }
        if build_baseline is not None:
            observation["build_checker"] = _build_judgement(
                build_baseline, _snapshot(library, "new", commands), profile
            )
        rows[profile.name] = {"flags": profile.flags(), "observation": observation}

    for profile in cover:
        if profile.name not in rows:
            continue
        runtime_rep = rows[runtime_cover[profile].name]["observation"]
        original = rows[profile.name]["observation"]
        if (original["register_result"], original["binary_verdict"]) != (
            runtime_rep["register_result"],
            runtime_rep["binary_verdict"],
        ):
            raise ValueError(
                f"{profile.name}: runtime projection differs from its representative"
            )
        if original != rows[cover[profile].name]["observation"]:
            raise ValueError(
                f"{profile.name}: joint projection differs from its representative"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c17",
        "mode": "compact" if compact else "reference",
        "runtime_only": runtime_only,
        "control": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(set(cover.values())),
            "runtime_minimum_replacements": len(set(runtime_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--compact-runtime", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = replay(
            Path(tmp),
            args.cc,
            compact=args.compact or args.compact_runtime,
            runtime_only=args.compact_runtime,
        )
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
