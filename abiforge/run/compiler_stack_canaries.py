"""Verify GCC canary policy with diagnostics, ELF and a frozen layout client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_stack_canaries import (
    ALL,
    EXPLICIT,
    EXPORTS,
    FUNCTIONS,
    REGULAR,
    REJECTED_NEGATIVES,
    STRONG,
    THRESHOLD,
    WARN,
    Profile,
    minimum_cover,
)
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

_PROVIDER = """\
#include "packet.h"

static __attribute__((noinline, noclone)) unsigned char touch(
    volatile unsigned char *location, unsigned value
) {
    *location = (unsigned char)value;
    return *location;
}

unsigned plain_scalar(unsigned value) {
    return value + 7;
}

unsigned escaped_scalar(unsigned value) {
    volatile unsigned char scalar;
    return touch(&scalar, value);
}

unsigned fixed_seven(unsigned value) {
    volatile unsigned char buffer[7];
    return touch(&buffer[value % 7], value);
}

unsigned fixed_eight(unsigned value) {
    volatile unsigned char buffer[8];
    return touch(&buffer[value % 8], value);
}

unsigned dynamic_buffer(unsigned value) {
    unsigned size = (value & 15) + 1;
    volatile unsigned char buffer[size];
    return touch(&buffer[size - 1], value);
}

__attribute__((stack_protect))
unsigned requested_protection(unsigned value) {
    return value + 11;
}

__attribute__((no_stack_protector))
unsigned excluded_protection(unsigned value) {
    volatile unsigned char buffer[32];
    return touch(&buffer[value % 32], value);
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"
unsigned plain_scalar(unsigned);
unsigned escaped_scalar(unsigned);
unsigned fixed_seven(unsigned);
unsigned fixed_eight(unsigned);
unsigned dynamic_buffer(unsigned);
unsigned requested_protection(unsigned);
unsigned excluded_protection(unsigned);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %u %u %u %u %u %u %u\\n",
        mode_score(&packet), plain_scalar(2), escaped_scalar(5), fixed_seven(8), fixed_eight(9),
        dynamic_buffer(31), requested_protection(3), excluded_protection(36));
    return 0;
}
"""
_CONTEXT = re.compile(r"provider\.c: In function '([^']+)':")
_DIAGNOSTIC = re.compile(
    r"provider\.c:(\d+):(\d+): (warning|error): (.+) \[(-W(?:error=)?stack-protector)\]"
)
_TLS_CANARY = re.compile(r"%fs:0x28,")
_FAIL_SYMBOL = "__stack_chk_fail"


def _command(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        "-m64",
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-fno-stack-protector",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        "-fno-diagnostics-show-caret",
        f"-fdebug-prefix-map={work}=/abiforge/stack-canaries",
        *profile.flags,
    ]


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            *_command(work, cc, profile),
            "-Q",
            "--help=common",
            "--help=warnings",
            "--help=params",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "int identity(int value) { return value; }\n",
    )
    expected = {
        flag: "[enabled]" if flag == profile.mode else "[disabled]"
        for flag in (REGULAR, STRONG, ALL, EXPLICIT)
    }
    expected[WARN] = "[enabled]" if profile.warning_enabled else "[disabled]"
    expected[f"{THRESHOLD}<1,65536>"] = str(profile.threshold)
    actual = {}
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in expected:
            actual[fields[0]] = fields[1].strip() if len(fields) == 2 else ""
    if result.stderr or actual != expected:
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {actual}, {result.stderr!r}"
        )
    return actual


def _diagnostics(stderr: str, profile: Profile) -> dict[str, Any]:
    lines = stderr.splitlines()
    summary = ""
    if lines and lines[-1].startswith("cc1:"):
        summary = lines.pop()
    if summary != profile.diagnostics_summary or len(lines) % 2:
        raise ValueError(f"{profile.name}: unexpected diagnostic structure: {stderr}")
    observed = []
    for context_line, message_line in zip(lines[::2], lines[1::2], strict=True):
        context = _CONTEXT.fullmatch(context_line)
        diagnostic = _DIAGNOSTIC.fullmatch(message_line)
        if context is None or diagnostic is None:
            raise ValueError(f"{profile.name}: malformed diagnostic: {stderr}")
        line, column, severity, message, option = diagnostic.groups()
        observed.append(
            {
                "function": context[1],
                "line": int(line),
                "column": int(column),
                "severity": severity,
                "message": message,
                "warning_option": option,
            }
        )
    expected = [
        (function, message, "error", "-Werror=stack-protector")
        if profile.rejected
        else (function, message, "warning", WARN)
        for function, message in profile.diagnostic_messages
    ]
    if [
        (row["function"], row["message"], row["severity"], row["warning_option"])
        for row in observed
    ] != expected:
        raise ValueError(f"{profile.name}: unexpected diagnostics: {stderr}")
    return {"messages": observed, "summary": summary}


def _instrumentation(path: Path, profile: Profile, *, linked: bool) -> dict[str, Any]:
    functions = disassembled_functions(path, (*FUNCTIONS, SYMBOL))
    tls_reads = {
        name: sum(_TLS_CANARY.search(line) is not None for line in body)
        for name, body in functions.items()
    }
    failure_calls = {
        name: sum(_FAIL_SYMBOL in line and line.startswith("call") for line in body)
        for name, body in functions.items()
    }
    protected = (
        (*profile.protected_functions, SYMBOL)
        if profile.mode == ALL
        else profile.protected_functions
    )
    expected_reads = {name: 2 if name in protected else 0 for name in functions}
    expected_calls = {name: int(linked and name in protected) for name in functions}
    relocations = run(["readelf", "-rW", path], path.parent)
    failure_relocations = [
        fields[2]
        for line in relocations.stdout.splitlines()
        if _FAIL_SYMBOL in line and len(fields := line.split()) >= 5
    ]
    expected_relocations = (
        (["R_X86_64_JUMP_SLOT"] if protected else [])
        if linked
        else ["R_X86_64_PLT32"] * len(protected)
    )
    if (
        tls_reads != expected_reads
        or failure_calls != expected_calls
        or failure_relocations != expected_relocations
        or relocations.stderr
    ):
        raise ValueError(
            f"{path}: unexpected canary evidence {tls_reads}, {failure_calls}, {failure_relocations}"
        )
    return {
        "tls_reads_by_function": tls_reads,
        "failure_calls_by_function": failure_calls,
        "failure_relocations": failure_relocations,
    }


def _build(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path | None, dict[str, Any], dict[str, Any]]:
    directory.mkdir(parents=True)
    obj, library = directory / "provider.o", directory / LIBRARY
    compiled = run(
        [
            *_command(work, cc, profile),
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    if (
        compiled.stdout
        or compiled.returncode != int(profile.rejected)
        or obj.exists() == profile.rejected
    ):
        raise ValueError(f"{profile.name}: unexpected compiler outcome {compiled}")
    diagnostics = _diagnostics(compiled.stderr, profile)
    if profile.rejected:
        return (
            None,
            {"compile_exit": compiled.returncode, "object": None, "library": None},
            diagnostics,
        )
    linked = run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-Wl,-z,defs",
            obj.name,
            "-lc",
            "-o",
            library.name,
        ],
        directory,
    )
    if (
        linked.stdout
        or linked.stderr
        or set(dynamic_symbols(library, "--defined-only")) != {SYMBOL, *EXPORTS}
    ):
        raise ValueError(
            f"{library}: unexpected glibc link or exports: {linked.stderr!r}"
        )
    imports = sorted(dynamic_symbols(library, "--undefined-only"))
    expected_imports = (
        [f"{_FAIL_SYMBOL}@GLIBC_2.4"] if profile.protected_functions else []
    )
    if imports != expected_imports:
        raise ValueError(f"{library}: unexpected imports {imports}")
    mode = MODES["-m64"]
    return (
        library,
        {
            "compile_exit": compiled.returncode,
            "object": {
                **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
                **_instrumentation(obj, profile, linked=False),
            },
            "library": {
                **inspect_provider(
                    library, mode, "ET_DYN", language="c", swapped=swapped
                ),
                **_instrumentation(library, profile, linked=True),
                "imports": imports,
            },
        },
        diagnostics,
    )


def _exercise(client: Path, library: Path, score: int) -> dict[str, Any]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    fields = result.stdout.split()
    if (
        result.returncode
        or result.stderr
        or len(fields) != 8
        or not all(value.isdecimal() for value in fields)
    ):
        raise ValueError(f"{library}: unexpected frozen-client output {result}")
    value, *calls = map(int, fields)
    if (value, calls) != (score, [9, 5, 8, 9, 31, 14, 36]):
        raise ValueError(f"{library}: unexpected client results {fields}")
    return {"score": value, "function_results": dict(zip(EXPORTS, calls, strict=True))}


def _prepare(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)
    baseline, _, _ = _build(work, cc, Profile(), work / "baseline", swapped=False)
    if baseline is None:
        raise ValueError("no provider to freeze the client against")
    client = work / "client"
    run(
        [
            cc,
            "-m64",
            "-O2",
            "-Wl,-z,now",
            "-Wl,--build-id=none",
            "-x",
            "c",
            "client.c",
            "-x",
            "none",
            baseline,
            "-o",
            client,
        ],
        work,
    )
    if not {SYMBOL, *EXPORTS} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing frozen fixture imports")
    return client, {
        "sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        "baseline": _exercise(client, baseline, 24),
    }


def _invalid_controls(work: Path, cc: str) -> dict[str, Any]:
    invalid = {
        f"{THRESHOLD}{value}": f"argument to '{THRESHOLD}' is not between 1 and 65536"
        for value in (0, 65537)
    }
    for negative, flag in REJECTED_NEGATIVES.items():
        invalid[negative] = (
            f"unrecognized command-line option '{negative}'; did you mean '{flag}'?"
        )
    observations = {}
    for flag, diagnostic in invalid.items():
        obj = work / "invalid.o"
        result = run(
            [*_command(work, cc, Profile((flag,))), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        expected = f"{Path(cc).name}: error: {diagnostic}"
        if (
            result.returncode != 1
            or obj.exists()
            or result.stdout
            or result.stderr.splitlines() != [expected]
        ):
            raise ValueError(f"{flag}: unexpected driver refusal: {result}")
        observations[flag] = {"exit": result.returncode, "diagnostic": diagnostic}
    return observations


def _observe(work: Path, cc: str, profile: Profile, client: Path) -> dict[str, Any]:
    compiler_settings = _query(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, original, before = _build(
        work, cc, profile, directory / "original", swapped=False
    )
    new, swapped, after = _build(work, cc, profile, directory / "swapped", swapped=True)
    artifacts = {
        "original": original,
        "swapped": swapped,
        "client": {
            "original": _exercise(client, old, 24),
            "swapped": _exercise(client, new, 34),
        }
        if old is not None and new is not None
        else None,
        "checker": check_layout(old, new)
        if old is not None and new is not None
        else None,
    }
    return {
        "flags": profile.flags,
        "observation": {
            "compiler_settings": compiler_settings,
            "diagnostics": {"original": before, "swapped": after},
            **artifacts,
        },
        "artifact_observation": artifacts,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    fallback = Profile()
    hardened = Profile((STRONG,))
    return public_controls(
        work,
        (
            ("same_layout_with_canaries", library(fallback), library(hardened)),
            (
                "reordered_layout_with_canaries",
                library(hardened),
                library(hardened, "swapped"),
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, baseline = _prepare(work, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {profile.name: _observe(work, cc, profile, client) for profile in profiles}
    if not artifacts_only:
        check_observation_cover(rows, joint, "observation")
    check_observation_cover(rows, artifacts, "artifact_observation")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "client": baseline,
            "invalid_options": _invalid_controls(work, cc),
            "public_comparisons": _public_checks(work, artifacts),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifacts.items()
            },
            "minimum_artifact_replacements": len(set(artifacts.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, compact=args.compact, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
