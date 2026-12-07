"""Replay GCC stack probes with exact ELF, a frozen client and ABI findings."""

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
from abiforge.model.compiler_page_probes import (
    CHECK,
    CLASH,
    FRAME_SIZES,
    GUARD,
    GUARD_VALUES,
    INTERVAL,
    INTERVAL_VALUES,
    NO_CLASH,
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
static __attribute__((noinline, noclone)) unsigned char spill(
    volatile unsigned char *slot, unsigned value
) {
    *slot = (unsigned char)(value + 7);
    return *slot;
}

unsigned page_frame(unsigned value) {
    volatile unsigned char scratch[PAGE_FRAME_SIZE];
    return spill(&scratch[value & (sizeof(scratch) - 1)], value);
}

unsigned large_page_frame(unsigned value) {
    volatile unsigned char scratch[LARGE_PAGE_FRAME_SIZE];
    return spill(&scratch[value & (sizeof(scratch) - 1)], value);
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"
unsigned page_frame(unsigned);
unsigned large_page_frame(unsigned);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %u %u %u %u\\n", mode_score(&packet), page_frame(4095),
           page_frame(16384), large_page_frame(65538), large_page_frame(131071));
    return 0;
}
"""
_FRAMES = ("page_frame", "large_page_frame")
_DECREMENT = re.compile(r"sub\s+\$(0x[0-9a-f]+),%rsp$")
_TOUCH = re.compile(r"orq\s+\$0x0,\(%rsp\)$")
_WARN = (
    "cc1: warning: '-fstack-check=' and '-fstack-clash-protection' are mutually "
    "exclusive; disabling '-fstack-check='"
)


def _command(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        "-m64",
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-fcf-protection=none",
        "-fno-stack-protector",
        NO_CLASH,
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/page-probes",
        *profile.flags,
    ]


def _compiler_settings(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            *_command(work, cc, profile),
            "-Q",
            "--help=common",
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
        CHECK: f"{CHECK}=specific",
        f"{CHECK}=[no|generic|specific]": "",
        CLASH: "[enabled]" if profile.clash_enabled else "[disabled]",
        f"{INTERVAL}<10,16>": str(profile.interval),
        f"{GUARD}<12,30>": str(profile.guard),
    }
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


def _page_operations(path: Path, profile: Profile) -> dict[str, Any]:
    functions = disassembled_functions(path, _FRAMES)
    result = {}
    for name, size in zip(_FRAMES, FRAME_SIZES, strict=True):
        body = functions[name]
        decrements = [int(op[1], 16) for line in body if (op := _DECREMENT.match(line))]
        touches = sum(_TOUCH.match(line) is not None for line in body)
        expected_step = profile.clash_probe_step(size)
        if profile.clash_enabled:
            if bool(touches) != bool(expected_step) or (
                expected_step and expected_step not in decrements
            ):
                raise ValueError(
                    f"{path}: unexpected stack-clash probes for {name}: {body}"
                )
        elif bool(touches) != (profile.check_mode != "no"):
            raise ValueError(f"{path}: unexpected stack checks for {name}: {body}")
        result[name] = {
            "stack_decrements": decrements,
            "probe_write_instructions": touches,
            "uses_frame_pointer": any(
                re.fullmatch(r"mov\s+%rsp,%rbp", line) for line in body
            ),
            "first_instruction": body[0],
        }
    return result


def _build(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any], list[str]]:
    directory.mkdir(parents=True)
    obj, library = directory / "provider.o", directory / LIBRARY
    result = run(
        [
            *_command(work, cc, profile),
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    warnings = result.stderr.splitlines()
    expected = [_WARN] if profile.warns_about_check else []
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj.name, "-o", library.name],
        directory,
    )
    if result.stdout or warnings != expected or linked.stdout or linked.stderr:
        raise ValueError(
            f"{profile.name}: unexpected build diagnostics {warnings}, {linked.stderr!r}"
        )
    if set(dynamic_symbols(library, "--defined-only")) != {SYMBOL, *_FRAMES}:
        raise ValueError(f"{library}: unexpected exports")
    artifacts = {}
    for key, path, kind in (("object", obj, "ET_REL"), ("library", library, "ET_DYN")):
        artifacts[key] = {
            **inspect_provider(
                path, MODES["-m64"], kind, language="c", swapped=swapped
            ),
            "page_operations": _page_operations(path, profile),
        }
    return library, artifacts, warnings


def _exercise(client: Path, library: Path, score: int) -> dict[str, Any]:
    executed = subprocess.run(
        [client],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    fields = executed.stdout.split()
    if (
        executed.returncode
        or executed.stderr
        or len(fields) != 5
        or not all(value.isdecimal() for value in fields)
    ):
        raise ValueError(f"{library}: unexpected client execution {executed}")
    actual, *page_results = map(int, fields)
    if (actual, page_results) != (score, [6, 7, 9, 6]):
        raise ValueError(f"{library}: unexpected frozen-client results {fields}")
    return {"score": actual, "page_results": page_results}


def _prepare(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    prepare_fixture(work)
    frame, large = FRAME_SIZES
    (work / "provider.c").write_text(
        f"#define PAGE_FRAME_SIZE {frame}\n#define LARGE_PAGE_FRAME_SIZE {large}\n"
        + _PROVIDER
    )
    (work / "client.c").write_text(_CLIENT)
    library, _, _ = _build(work, cc, Profile(), work / "baseline", swapped=False)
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
            library,
            "-o",
            client,
        ],
        work,
    )
    if not {SYMBOL, *_FRAMES} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing frozen provider imports")
    return client, {
        "sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        "baseline": _exercise(client, library, 24),
    }


def _invalid_parameters(work: Path, cc: str) -> dict[str, Any]:
    outcomes: dict[str, Any] = {}
    for prefix, values in ((INTERVAL, INTERVAL_VALUES), (GUARD, GUARD_VALUES)):
        for value in (values.start - 1, values.stop):
            flag = f"{prefix}{value}"
            obj = work / "invalid.o"
            result = run(
                [
                    *_command(work, cc, Profile((CLASH, flag))),
                    "-c",
                    "provider.c",
                    "-o",
                    obj,
                ],
                work,
                check=False,
            )
            diagnostic = f"{Path(cc).name}: error: argument to '{prefix}' is not between {values.start} and {values.stop - 1}"
            if (
                result.returncode != 1
                or result.stdout
                or result.stderr.splitlines() != [diagnostic]
                or obj.exists()
            ):
                raise ValueError(
                    f"{flag}: unexpected invalid parameter result {result}"
                )
            outcomes[flag] = {"exit": result.returncode, "diagnostic": diagnostic}
    return outcomes


def _observe(work: Path, cc: str, profile: Profile, client: Path) -> dict[str, Any]:
    settings = _compiler_settings(work, cc, profile)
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
        },
        "checker": check_layout(old, new),
    }
    return {
        "flags": profile.flags,
        "observation": {
            "compiler_settings": settings,
            "compiler_warnings": {"original": before, "swapped": after},
            **artifacts,
        },
        "artifact_observation": artifacts,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    baseline = library(Profile())
    generic = library(Profile((f"{CHECK}=generic",)))
    clash = Profile((CLASH,))
    return public_controls(
        work,
        (
            ("same_layout_with_generic_checks", baseline, generic),
            ("same_layout_with_stack_clash_probes", baseline, library(clash)),
            (
                "reordered_layout_with_stack_clash_probes",
                library(clash),
                library(clash, "swapped"),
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
            "invalid_parameters": _invalid_parameters(work, cc),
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
