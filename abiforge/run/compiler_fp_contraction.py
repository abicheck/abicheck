"""Replay GCC x86-64 FMA3, contraction policy and frozen-client results."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import StringTableSection

from abiforge.model.compiler_fp_contraction import (
    CONTRACT,
    CONTRACT_VALUES,
    FMA,
    FUNCTIONS,
    QUERY_MACROS,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_multilib import MODES
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import (
    LIBRARY,
    SYMBOL,
    check_layout,
    inspect_provider,
    prepare_fixture,
    shared_flags,
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.compiler_stack_options import (
    check_observation_cover,
    disassembled_functions,
)
from abiforge.run.single_factors import run

_PROVIDER_ADDITION = """\

double in_expression(double a, double b, double c) { return a * b + c; }
double in_two_statements(double a, double b, double c) {
    double product = a * b;
    return product + c;
}
double after_volatile(double a, double b, double c) {
    volatile double product = a * b;
    return product + c;
}
double explicit_fma(double a, double b, double c) { return __builtin_fma(a, b, c); }
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

double in_expression(double, double, double);
double in_two_statements(double, double, double);
double after_volatile(double, double, double);
double explicit_fma(double, double, double);

int main(int argc, char **argv) {
    if (argc > 1) {
        return !(__builtin_cpu_supports("avx") && __builtin_cpu_supports("fma"));
    }
    static const struct ModePacket packet = {2, 7, 11, 0};
    const double a = 0x1.0000002p+0;
    const double b = 0x1.ffffffcp-1;
    const double c = -1.0;
    printf("%d %a %a %a %a\\n", mode_score(&packet), in_expression(a, b, c),
        in_two_statements(a, b, c), after_volatile(a, b, c), explicit_fma(a, b, c));
    return 0;
}
"""
_EXPORTS = {SYMBOL, *FUNCTIONS}
_FMA = re.compile(r"^vfmadd(?:132|213|231)sd(?:\s|$)")


def _command(cc: str, profile: Profile) -> list[str]:
    return [cc, "-m64", "-march=x86-64", "-x", "c", *profile.flags]


def _query(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    command = _command(cc, profile)
    report = run(
        [*command, "-Q", "--help=optimizers", "-c", "-", "-o", "/dev/null"],
        work,
        "int witness;\n",
    )
    settings = [
        parts[1]
        for line in report.stdout.splitlines()
        if len(parts := line.split()) == 2 and parts[0].startswith(CONTRACT)
    ]
    probed = run([*command, "-dM", "-E", "-"], work, "")
    macros = {
        parts[1]: parts[2]
        for line in probed.stdout.splitlines()
        if len(parts := line.split()) == 3 and parts[1] in QUERY_MACROS
    }
    if (
        report.stderr
        or probed.stderr
        or settings != [profile.reported_contraction]
        or macros != profile.compiler_macros
    ):
        raise ValueError(f"{profile.name}: unexpected settings {settings}, {macros}")
    return {"reported_contraction": settings[0], "macros": macros}


def _build(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiler = run(
        [
            *_command(cc, profile),
            "-fPIC",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/fp-contraction",
            *(("-DREORDER_FIELDS",) if swapped else ()),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    if compiler.stdout or compiler.stderr:
        raise ValueError(f"{profile.name}: unexpected compilation output {compiler}")
    instructions = disassembled_functions(obj, FUNCTIONS)
    fused = tuple(
        any(_FMA.match(line) for line in instructions[name]) for name in FUNCTIONS
    )
    if fused != profile.fused_instructions:
        raise ValueError(
            f"{profile.name}: unexpected fused instructions {instructions}"
        )
    output = directory / LIBRARY
    linker = run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-fuse-ld=bfd",
            "-Wl,-z,defs",
            "-Wl,--build-id=none",
            obj,
            "-lm",
            "-o",
            output,
        ],
        directory,
    )
    if linker.stdout or linker.stderr:
        raise ValueError(f"{profile.name}: unexpected link output {linker}")
    exports = dynamic_symbols(output, "--defined-only")
    imports = dynamic_symbols(output, "--undefined-only")
    fma_import = sorted(
        symbol for symbol in imports if symbol.partition("@")[0] == "fma"
    )
    with output.open("rb") as stream:
        elf = ELFFile(stream)
        dynamic = elf.get_section_by_name(".dynamic")
        if not isinstance(dynamic, DynamicSection):
            raise ValueError(f"{output}: missing dynamic section")
        strings = elf.get_section(dynamic["sh_link"])
        if not isinstance(strings, StringTableSection):
            raise ValueError(f"{output}: missing dynamic string table")
        needed = sorted(
            strings.get_string(tag["d_val"]) for tag in dynamic.iter_tags("DT_NEEDED")
        )
    expected_needed = [] if profile.vector_features[1] else ["libm.so.6"]
    if (
        set(exports) != _EXPORTS
        or bool(fma_import) != bool(needed)
        or needed != expected_needed
    ):
        raise ValueError(
            f"{output}: unexpected exports or libm dependency: {exports}, {imports}, {needed}"
        )
    mode = MODES["-m64"]
    return output, {
        "object": inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
        "library": inspect_provider(
            output, mode, "ET_DYN", language="c", swapped=swapped
        ),
        "instructions": instructions,
        "fma_import": fma_import,
        "needed": needed,
    }


def _freeze(work: Path, cc: str, baseline: Path) -> Path:
    (work / "client.c").write_text(_CLIENT)
    client = work / "client"
    linked = run(
        [
            cc,
            "-m64",
            "-march=x86-64",
            "-O2",
            "-x",
            "c",
            "-std=c11",
            "client.c",
            "-x",
            "none",
            baseline,
            "-Wl,-z,now",
            "-Wl,--build-id=none",
            "-o",
            client,
        ],
        work,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if linked.stdout or linked.stderr or not _EXPORTS <= imports.keys():
        raise ValueError(
            f"{client}: unexpected frozen imports or diagnostics {linked}, {imports}"
        )
    probe = _run_client(client, baseline, "--check-fma")
    if probe.returncode or probe.stdout or probe.stderr:
        raise ValueError("frozen-client execution requires native AVX and FMA3 support")
    return client


def _run_client(
    client: Path, provider: Path, *flags: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [client, *flags],
        cwd=provider.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(provider.parent)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _exercise(
    client: Path, provider: Path, profile: Profile, score: int
) -> dict[str, Any]:
    proc = _run_client(client, provider)
    fields = proc.stdout.split()
    if (
        proc.returncode
        or proc.stderr
        or tuple(fields) != (str(score), *profile.client_values)
    ):
        raise ValueError(f"{profile.name}: unexpected frozen-client result {proc}")
    return {
        "score": int(fields[0]),
        "arithmetic": dict(zip(FUNCTIONS, fields[1:], strict=True)),
    }


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    client: Path,
    cache: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    settings = _query(work, cc, profile)
    old, original = _build(work, cc, profile, directory / "original", swapped=False)
    new, swapped = _build(work, cc, profile, directory / "swapped", swapped=True)
    key = (original["library"]["sha256"], swapped["library"]["sha256"])
    if key not in cache:
        cache[key] = check_layout(old, new)
    runtime = {
        "client": {
            "original": _exercise(client, old, profile, 24),
            "swapped": _exercise(client, new, profile, 34),
        },
        "checker": cache[key],
    }
    artifact = {"original": original, "swapped": swapped, **runtime}
    return {
        "flags": profile.flags,
        "observation": {"settings": settings, **artifact},
        "artifact_observation": artifact,
        "runtime_observation": runtime,
    }


def _controls(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    (
        baseline,
        _,
    ) = _build(work, cc, Profile(), work / "baseline", swapped=False)
    fused = Profile(isa=(FMA,), contraction=(CONTRACT + "on",))
    tuned, _ = _build(work, cc, fused, work / "tuned", swapped=False)
    changed, _ = _build(work, cc, fused, work / "reordered", swapped=True)
    return _freeze(work, cc, baseline), public_controls(
        work,
        (
            ("same_layout_with_fma", baseline, tuned),
            ("reordered_layout_with_fma", tuned, changed),
        ),
    )


def _invalid_contraction(work: Path, cc: str) -> dict[str, Any]:
    result = run(
        [
            *_command(cc, Profile(contraction=(CONTRACT + "bogus",))),
            "-c",
            "-",
            "-o",
            "invalid.o",
        ],
        work,
        "int witness;\n",
        check=False,
    )
    diagnostics = result.stderr.splitlines()
    if (
        result.returncode != 1
        or result.stdout
        or (work / "invalid.o").exists()
        or len(diagnostics) != 2
        or ": error: unknown floating point contraction style 'bogus'"
        not in diagnostics[0]
        or CONTRACT not in diagnostics[1]
        or set(diagnostics[1].partition(" are: ")[2].split()) != set(CONTRACT_VALUES)
    ):
        raise ValueError(f"unexpected invalid contraction diagnostic {result}")
    return {"exit": result.returncode, "diagnostics": diagnostics}


def replay(
    work: Path,
    cc: str = "g++",
    *,
    compact: bool = False,
    artifacts_only: bool = False,
    runtime_only: bool = False,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    provider_source = work / "provider.c"
    provider_source.write_text(provider_source.read_text() + _PROVIDER_ADDITION)
    client, public = _controls(work, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    runtime = minimum_cover(runtime_only=True)
    cover = runtime if runtime_only else artifacts if artifacts_only else joint
    profiles = (
        dict.fromkeys(cover.values())
        if compact or artifacts_only or runtime_only
        else cover
    )
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    rows = {
        profile.name: _observe(work, cc, profile, client, cache) for profile in profiles
    }
    if not runtime_only:
        if not artifacts_only:
            check_observation_cover(rows, joint, "observation")
        check_observation_cover(rows, artifacts, "artifact_observation")
    check_observation_cover(rows, runtime, "runtime_observation")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "runtime"
        if runtime_only
        else "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "frozen_client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
            "invalid_contraction": _invalid_contraction(work, cc),
            "public_comparisons": public,
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifacts.items()
            },
            "minimum_artifact_replacements": len(set(artifacts.values())),
            "runtime_profile_to_representative": {
                p.name: r.name for p, r in runtime.items()
            },
            "minimum_runtime_replacements": len(set(runtime.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    modes.add_argument("--runtime", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp),
            args.cc,
            compact=args.compact,
            artifacts_only=args.artifacts,
            runtime_only=args.runtime,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
