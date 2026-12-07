"""Verify GCC x87 precision and SSE denormal setup at native link and startup."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.compiler_fp_startup import (
    DAZ,
    NO_DAZ,
    NO_START,
    PRECISIONS,
    START_OBJECTS,
    UNSUPPORTED_NEGATIVES,
    Profile,
    driver_selectors,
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
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.compiler_stack_options import (
    check_observation_cover,
    disassembled_functions,
)
from abiforge.run.single_factors import run

_X87_SOURCE = """\
#include "packet.h"

double cancellation(double big, double increment) {
    return (big + increment) - big;
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_SSE_SOURCE = """\
double subnormal_sum(double first, double second) {
    return first + second;
}
"""
_CLIENT = """\
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "packet.h"

double cancellation(double, double);
double subnormal_sum(double, double);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    unsigned short control_word;
    unsigned int mxcsr;
    uint64_t bits;
    __asm__ volatile("fnstcw %0" : "=m"(control_word));
    __asm__ volatile("stmxcsr %0" : "=m"(mxcsr));
    double sum = subnormal_sum(0x1p-1074, 0x1p-1074);
    memcpy(&bits, &sum, sizeof(bits));
    printf("%d %u %u %u %a %a %" PRIu64 "\\n", mode_score(&packet),
        (control_word >> 8) & 3u, (mxcsr >> 6) & 1u, (mxcsr >> 15) & 1u,
        cancellation(0x1p24, 1.), cancellation(0x1p54, 1.), bits);
    return 0;
}
"""
_EXPORTS = {SYMBOL, "cancellation", "subnormal_sum"}
_HEX_FLOAT = re.compile(r"0x[0-9a-f]+(?:\.[0-9a-f]+)?p[+-]\d+")


@dataclass(frozen=True)
class Fixture:
    original: Path
    swapped: Path
    sse: Path
    client: Path


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _compile(
    work: Path,
    cc: str,
    name: str,
    obj: Path,
    flags: tuple[str, ...],
) -> None:
    result = run(
        [
            cc,
            "-m64",
            "-x",
            "c",
            "-std=c11",
            "-O2",
            "-fPIC",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/fp-startup",
            *flags,
            "-c",
            name,
            "-o",
            obj,
        ],
        work,
    )
    if result.stdout or result.stderr or not obj.is_file():
        raise ValueError(f"{obj}: unexpected object compilation {result}")


def _prepare(work: Path, cc: str) -> tuple[Fixture, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_X87_SOURCE)
    (work / "sse.c").write_text(_SSE_SOURCE)
    (work / "client.c").write_text(_CLIENT)
    original, swapped, sse, client = (
        work / f"{name}.o" for name in ("original", "swapped", "sse", "frozen-client")
    )
    fixed_x87 = ("-gdwarf-5", "-mfpmath=387", "-fexcess-precision=standard")
    _compile(work, cc, "provider.c", original, fixed_x87)
    _compile(work, cc, "provider.c", swapped, (*fixed_x87, "-DREORDER_FIELDS"))
    _compile(work, cc, "sse.c", sse, ("-mfpmath=sse",))
    _compile(work, cc, "client.c", client, ())
    x87_body = disassembled_functions(original, ("cancellation",))["cancellation"]
    sse_body = disassembled_functions(sse, ("subnormal_sum",))["subnormal_sum"]
    if not any(line.startswith("fadd") for line in x87_body) or not any(
        line.startswith("addsd") for line in sse_body
    ):
        raise ValueError(f"{work}: missing independent x87 and SSE instructions")
    return Fixture(original, swapped, sse, client), {
        "original_x87_sha256": _digest(original),
        "swapped_x87_sha256": _digest(swapped),
        "sse_sha256": _digest(sse),
        "frozen_client_sha256": _digest(client),
        "arithmetic_instructions": {"x87": x87_body, "sse": sse_body},
    }


def _link_command(
    cc: str,
    flags: tuple[str, ...],
    inputs: tuple[Path, ...],
    output: Path,
    *,
    shared: bool,
) -> list[str | Path]:
    kind = ("-shared", f"-Wl,-soname,{LIBRARY}") if shared else ("-pie", "-Wl,-z,now")
    return [
        cc,
        "-m64",
        "-fuse-ld=bfd",
        *kind,
        "-Wl,-z,defs",
        "-Wl,--build-id=none",
        *flags,
        *inputs,
        "-o",
        output,
    ]


def _trace(
    argv: list[str | Path],
    directory: Path,
    flags: tuple[str, ...],
    wanted: tuple[str, ...],
) -> dict[str, Any]:
    proc = run([argv[0], "-###", *argv[1:]], directory)
    lines = proc.stderr.splitlines()
    collector = []
    for line in lines:
        if line.startswith(" "):
            tokens = shlex.split(line)
            if tokens and Path(tokens[0]).name == "collect2":
                collector.append(tokens[1:])
    collects = [
        shlex.split(line.partition("=")[2])
        for line in lines
        if line.startswith("COLLECT_GCC_OPTIONS=")
    ]
    if (
        proc.stdout
        or len(collector) != 1
        or not collects
        or any("error:" in line or "warning:" in line for line in lines)
    ):
        raise ValueError(f"{directory}: unexpected GCC driver trace {proc}")
    observed = driver_selectors(tuple(collects[-1]))
    objects = tuple(
        Path(arg).name for arg in collector[0] if Path(arg).name in START_OBJECTS
    )
    if observed != driver_selectors(flags) or objects != wanted:
        raise ValueError(
            f"{directory}: unexpected GCC selections {observed}, {objects}"
        )
    return {"observed_selectors": observed, "ordered_startup_objects": objects}


def _link(argv: list[str | Path], output: Path, slots: int) -> dict[str, Any]:
    proc = run(argv, output.parent)
    if proc.stderr or proc.stdout or not output.is_file():
        raise ValueError(f"{output}: unexpected GCC link output {proc}")
    with output.open("rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name(".init_array")
        size = 0 if section is None else section.data_size
        if (
            elf.elfclass != 64
            or elf["e_type"] != "ET_DYN"
            or elf["e_machine"] != "EM_X86_64"
            or size != 8 * slots
        ):
            raise ValueError(
                f"{output}: unexpected ELF type or initializer array size {size}"
            )
    return {"sha256": _digest(output), "init_array_entries": size // 8}


def _provider(
    cc: str,
    fixture: Fixture,
    profile: Profile,
    directory: Path,
    *,
    swapped: bool,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    directory.mkdir(parents=True)
    output = directory / LIBRARY
    obj = fixture.swapped if swapped else fixture.original
    argv = _link_command(cc, profile.provider, (obj, fixture.sse), output, shared=True)
    trace = _trace(argv, directory, profile.provider, profile.provider_objects)
    evidence = _link(
        argv,
        output,
        int(NO_START not in profile.provider) + len(profile.provider_objects),
    )
    symbols = dynamic_symbols(output, "--defined-only")
    if set(symbols) != _EXPORTS:
        raise ValueError(f"{output}: unexpected provider exports {symbols}")
    layout = inspect_provider(
        output,
        MODES["-m64"],
        "ET_DYN",
        language="c",
        swapped=swapped,
        source_name="provider.c",
    )
    return output, {**layout, **evidence}, trace


def _exercise(
    executable: Path, library: Path, profile: Profile, score: int
) -> dict[str, Any]:
    proc = subprocess.run(
        [executable],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    fields = proc.stdout.split()
    if (
        proc.returncode
        or proc.stderr
        or len(fields) != 7
        or not all(value.isdecimal() for value in (*fields[:4], fields[6]))
        or not all(_HEX_FLOAT.fullmatch(value) for value in fields[4:6])
    ):
        raise ValueError(f"{library}: unexpected frozen startup output {proc}")
    actual, control, daz, ftz = map(int, fields[:4])
    precision, fastmath = profile.expected_state
    observed_gaps = tuple(float.fromhex(value) for value in fields[4:6])
    expected_gaps = {0: (0, 0), 2: (1, 0), 3: (1, 1)}
    expected_bits = 0 if fastmath else 2
    if (
        (actual, control, daz, ftz) != (score, precision, int(fastmath), int(fastmath))
        or observed_gaps != expected_gaps[precision]
        or int(fields[6]) != expected_bits
    ):
        raise ValueError(
            f"{library}: unexpected observed startup state for {profile.name}: {fields}"
        )
    return {
        "score": actual,
        "x87_precision_field": control,
        "daz": bool(daz),
        "ftz": bool(ftz),
        "cancellation_at_2_to_24": fields[4],
        "cancellation_at_2_to_54": fields[5],
        "subnormal_sum_bits": int(fields[6]),
    }


def _observe(
    work: Path,
    cc: str,
    fixture: Fixture,
    profile: Profile,
    checker_cache: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    old, before, trace = _provider(
        cc, fixture, profile, directory / "original", swapped=False
    )
    new, after, swapped_trace = _provider(
        cc, fixture, profile, directory / "swapped", swapped=True
    )
    if trace != swapped_trace:
        raise ValueError(
            f"{profile.name}: inconsistent startup selection for the layout pair"
        )
    executable = directory / "client"
    argv = _link_command(
        cc, profile.executable, (fixture.client, old), executable, shared=False
    )
    executable_trace = _trace(
        argv, directory, profile.executable, profile.executable_objects
    )
    executable_evidence = _link(argv, executable, 1 + len(profile.executable_objects))
    if not _EXPORTS <= dynamic_symbols(executable, "--undefined-only").keys():
        raise ValueError(f"{executable}: missing frozen client imports")
    cache_key = (before["sha256"], after["sha256"])
    if cache_key not in checker_cache:
        checker_cache[cache_key] = check_layout(old, new)
    observed_runtime = {
        "client": {
            "original": _exercise(executable, old, profile, 24),
            "swapped": _exercise(executable, new, profile, 34),
        },
        "checker": checker_cache[cache_key],
    }
    artifact = {
        "provider": {"original": before, "swapped": after},
        "executable": executable_evidence,
        **observed_runtime,
    }
    return {
        "flags": (*profile.provider, *profile.executable),
        "observation": {
            "driver": {"provider": trace, "executable": executable_trace},
            **artifact,
        },
        "artifact_observation": artifact,
        "runtime_observation": observed_runtime,
    }


def _compile_only(work: Path, cc: str, fixture: Fixture) -> dict[str, Any]:
    outcomes = {}
    for flags in (
        *((flag,) for flag in PRECISIONS),
        tuple(reversed(PRECISIONS)),
        (DAZ,),
        (NO_DAZ,),
    ):
        obj = work / "compile-only.o"
        _compile(
            work,
            cc,
            "provider.c",
            obj,
            ("-gdwarf-5", "-mfpmath=387", "-fexcess-precision=standard", *flags),
        )
        digest = _digest(obj)
        if digest != _digest(fixture.original):
            raise ValueError(
                f"{flags}: startup-only controls unexpectedly changed the compiler output"
            )
        outcomes["+".join(flags)] = digest
    return outcomes


def _invalid_options(work: Path, cc: str, fixture: Fixture) -> dict[str, Any]:
    observations = {}
    for flag in UNSUPPORTED_NEGATIVES:
        result = run(
            [cc, "-###", flag, fixture.client, "-o", work / "invalid"],
            work,
            check=False,
        )
        errors = [line for line in result.stderr.splitlines() if "error:" in line]
        reason = f"{Path(cc).name}: error: unrecognized command-line option '{flag}'"
        if (
            result.returncode != 1
            or result.stdout
            or len(errors) != 1
            or not errors[0].startswith(reason)
        ):
            raise ValueError(f"{flag}: unexpected startup driver control {result}")
        observations[flag] = {"exit": result.returncode, "diagnostics": errors}
    return observations


def _public_checks(work: Path, cc: str, fixture: Fixture) -> dict[str, Any]:
    library, _, _ = _provider(
        cc, fixture, Profile(), work / "public-baseline", swapped=False
    )
    tuned = Profile(("-mpc32", DAZ))
    tuned_old, _, _ = _provider(
        cc, fixture, tuned, work / "public-tuned", swapped=False
    )
    tuned_new, _, _ = _provider(
        cc, fixture, tuned, work / "public-reordered", swapped=True
    )
    return public_controls(
        work,
        (
            ("same_layout_with_fp_initializer", library, tuned_old),
            ("reordered_layout_with_fp_initializer", tuned_old, tuned_new),
        ),
    )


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
    fixture, compiled = _prepare(work, cc)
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
        profile.name: _observe(work, cc, fixture, profile, cache)
        for profile in profiles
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
            "frozen_objects": compiled,
            "compile_only": _compile_only(work, cc, fixture),
            "invalid_options": _invalid_options(work, cc, fixture),
            "public_comparisons": _public_checks(work, cc, fixture),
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
