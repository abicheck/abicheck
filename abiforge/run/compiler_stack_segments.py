"""Replay GCC split-stack and stack-limit profiles through GNU ELF and AbiCheck."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_stack_segments import (
    FLOORS,
    REGISTER,
    SPLIT,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import (
    LIBRARY,
    SYMBOL,
    check_layout,
    inspect_provider,
    link_diagnostic_lines,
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

static __attribute__((noinline, noclone)) unsigned snapshot(
    volatile unsigned char *cell, unsigned value
) {
    *cell = (unsigned char)(value + 11);
    return *cell;
}

unsigned frame_static(unsigned value) {
    volatile unsigned char cells[4096];
    return snapshot(&cells[value & 4095], value);
}

unsigned frame_dynamic(unsigned value) {
    unsigned size = (value & 2047) + 1;
    volatile unsigned char cells[size];
    return snapshot(&cells[size - 1], value);
}

unsigned no_frame_probe(unsigned value) {
    return value + 5;
}

__attribute__((no_split_stack))
unsigned fixed_convention(unsigned value) {
    volatile unsigned char cells[4096];
    return snapshot(&cells[value & 4095], value);
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

unsigned bounded_static(unsigned);
unsigned bounded_dynamic(unsigned);
unsigned bounded_fixed(unsigned);
unsigned no_frame_probe(unsigned);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %u %u %u %u\\n", mode_score(&packet), bounded_static(11),
        bounded_dynamic(17), no_frame_probe(3), bounded_fixed(19));
    return 0;
}
"""
_BOUND_CALLS = r"""
.text
.macro BOUNDED wrapper, target
.globl \wrapper
.type \wrapper, @function
\wrapper:
    pushq %r14
    pushq %r15
    subq $8, %rsp
    leaq -65536(%rsp), %r14
    leaq -65536(%rsp), %r15
    call \target@PLT
    addq $8, %rsp
    popq %r15
    popq %r14
    ret
.size \wrapper, .-\wrapper
.endm
BOUNDED bounded_static, frame_static
BOUNDED bounded_dynamic, frame_dynamic
BOUNDED bounded_fixed, fixed_convention
.section .note.GNU-stack,"",@progbits
"""
_DEEP_CLIENT = """\
#define _GNU_SOURCE
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>

static __attribute__((noinline, noipa)) unsigned bounded_frames(
    unsigned frames, uintptr_t initial_base, size_t initial_size, unsigned *outside
) {
    volatile unsigned char scratch[65536];
    uintptr_t address = (uintptr_t)&scratch[0];
    scratch[0] = (unsigned char)frames;
    scratch[sizeof(scratch) - 1] = (unsigned char)frames;
    if (address < initial_base || address - initial_base >= initial_size)
        ++*outside;
    unsigned rest = frames > 1 ? bounded_frames(frames - 1, initial_base, initial_size, outside) : 0;
    return rest + scratch[0] + scratch[sizeof(scratch) - 1];
}

int main(int argc, char **argv) {
    pthread_attr_t attributes;
    void *initial_base;
    size_t initial_size;
    if (argc != 2 || (strcmp(argv[1], "6") && strcmp(argv[1], "24")))
        return 1;
    unsigned frames = strcmp(argv[1], "6") ? 24 : 6;
    if (pthread_getattr_np(pthread_self(), &attributes) != 0)
        return 2;
    int result = pthread_attr_getstack(&attributes, &initial_base, &initial_size);
    pthread_attr_destroy(&attributes);
    if (result != 0)
        return 3;
    unsigned outside = 0;
    uintptr_t init = (uintptr_t)initial_base;
    uintptr_t caller = (uintptr_t)&outside;
    if (caller < init || caller - init >= initial_size)
        return 4;
    struct rlimit stack_limit;
    if (getrlimit(RLIMIT_STACK, &stack_limit) != 0)
        return 5;
    unsigned sum = bounded_frames(frames, init, initial_size, &outside);
    printf("%u %u %" PRIuMAX "\\n", sum, outside, (uintmax_t)stack_limit.rlim_cur);
    return 0;
}
"""
_PROBES = ("frame_static", "frame_dynamic", "no_frame_probe", "fixed_convention")
_FUNCTIONS = ("snapshot", *_PROBES, SYMBOL)
_MORESTACK = "__morestack"
_ALLOCATE = "__morestack_allocate_stack_space"
_HELPERS = {_MORESTACK, _ALLOCATE}
_SPLIT_NOTES = {".note.GNU-no-split-stack", ".note.GNU-split-stack"}
_BARE_LIMIT_ERROR = "cc1: error: unrecognized command-line option '-fstack-limit'"
_UNDEFINED = re.compile(r"undefined reference to \x60([a-zA-Z_][a-zA-Z_0-9]*)'")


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
        "-fno-stack-clash-protection",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/stack-segments",
        *profile.flags,
    ]


def _query(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    proc = run(
        [
            *_command(work, cc, profile),
            "-Q",
            "--help=common",
            "--help=optimizers",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "int witness;\n",
        check=False,
    )
    expected = profile.compiler_settings
    settings = {}
    for line in proc.stdout.splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in expected:
            settings[fields[0]] = fields[1].strip() if len(fields) == 2 else ""
    diagnostics = proc.stderr.splitlines()
    if (
        proc.returncode != int(profile.rejected)
        or settings != expected
        or diagnostics != ([_BARE_LIMIT_ERROR] if profile.rejected else [])
    ):
        raise ValueError(
            f"{profile.name}: unexpected GCC query {settings}, {diagnostics}"
        )
    return {"exit": proc.returncode, "settings": settings, "diagnostics": diagnostics}


def _symbols(path: Path, *, defined: bool) -> set[str]:
    selected = "--defined-only" if defined else "--undefined-only"
    proc = run(["nm", selected, "--format=posix", path], path.parent)
    if proc.stderr:
        raise ValueError(f"{path}: unexpected nm diagnostics {proc.stderr!r}")
    return {line.split()[0] for line in proc.stdout.splitlines() if line}


def _limit_instructions(
    path: Path,
    profile: Profile,
    name: str,
    body: list[str],
    *,
    expects_limit_frame: bool,
) -> tuple[int, list[str]]:
    traps = sum(line == "ud2" for line in body)
    subtraction = [
        match[1] for line in body if (match := re.match(r"sub\s+%(r1[45]),%", line))
    ]
    expects_limit = bool(profile.limit) and expects_limit_frame
    if traps != int(expects_limit) or (
        profile.limit in ("r14", "r15")
        and subtraction != ([profile.limit] if expects_limit else [])
    ):
        raise ValueError(
            f"{path}: unexpected stack-limit instructions for {name}: {body}"
        )
    return traps, subtraction


def _frame_evidence(
    path: Path,
    profile: Profile,
    name: str,
    body: list[str],
    *,
    expects_limit_frame: bool,
) -> dict[str, Any]:
    guards = sum("%fs:0x70," in line for line in body)
    traps, subtraction = _limit_instructions(
        path, profile, name, body, expects_limit_frame=expects_limit_frame
    )
    if (not profile.split and guards) or (
        profile.split and name != "fixed_convention" and not guards
    ):
        raise ValueError(
            f"{path}: unexpected split-stack guard checks for {name}: {body}"
        )
    return {
        "segment_guard_checks": guards,
        "limit_traps": traps,
        "limit_register_subtractions": subtraction,
        "split_helper_calls": [
            match[1]
            for line in body
            if (
                match := re.fullmatch(
                    r"call\s+[0-9a-f]+ <(__morestack(?:_allocate_stack_space)?)>",
                    line,
                )
            )
        ],
    }


def _stack_relocations(
    path: Path, profile: Profile, *, linked: bool
) -> tuple[list[tuple[str, str]], set[str]]:
    relocations = run(["readelf", "-rW", path], path.parent)
    if relocations.stderr:
        raise ValueError(
            f"{path}: unexpected readelf diagnostics {relocations.stderr!r}"
        )
    relevant = [
        (fields[2], fields[4])
        for line in relocations.stdout.splitlines()
        if len(fields := line.split()) >= 5
        and fields[2].startswith("R_X86_64_")
        and fields[4] in {*_HELPERS, *FLOORS}
    ]
    if linked:
        resolution = _symbols(path, defined=True) & _HELPERS
        if relevant or resolution != (_HELPERS if profile.split else set()):
            raise ValueError(
                f"{path}: unexpected resolved split helpers {resolution}, {relevant}"
            )
    else:
        resolution = set()
        expected = (_HELPERS if profile.split else set()) | (
            {profile.link_dependency} if profile.link_dependency else set()
        )
        if {name for _, name in relevant} != expected:
            raise ValueError(
                f"{path}: unexpected split helper or limit relocations {relevant}"
            )
        undefined = _symbols(path, defined=False) - {"_GLOBAL_OFFSET_TABLE_"}
        if undefined != expected:
            raise ValueError(f"{path}: unexpected object imports {undefined}")
    return relevant, resolution


def _stack_evidence(path: Path, profile: Profile, *, linked: bool) -> dict[str, Any]:
    with path.open("rb") as stream:
        notes = {
            section.name for section in ELFFile(stream).iter_sections()
        } & _SPLIT_NOTES
    expected_notes = _SPLIT_NOTES if profile.split and not linked else set()
    if notes != expected_notes:
        raise ValueError(f"{path}: unexpected split-stack notes {notes}")
    bodies = disassembled_functions(path, _FUNCTIONS)
    frames = {}
    expected_limit_frames = (
        {"frame_static", "frame_dynamic", "fixed_convention"}
        if profile.check_mode == "generic"
        else {"frame_dynamic"}
    )
    for name, body in bodies.items():
        frames[name] = _frame_evidence(
            path, profile, name, body, expects_limit_frame=name in expected_limit_frames
        )
    relevant, resolution = _stack_relocations(path, profile, linked=linked)
    return {
        "split_notes": sorted(notes),
        "frames": frames,
        "helper_and_limit_relocations": relevant,
        "resolved_split_helpers": sorted(resolution),
    }


def _strict_link_evidence(
    work: Path, cc: str, obj: Path, library: Path, dependency: str | None
) -> dict[str, Any]:
    linked = _link_provider(work, cc, obj, library, ("-lgcc", "-lgcc_s"))
    messages = link_diagnostic_lines(linked.stderr)
    undefined = [symbol for line in messages for symbol in _UNDEFINED.findall(line)]
    if dependency:
        valid = (
            linked.returncode == 1
            and not library.exists()
            and set(undefined) == {dependency}
            and messages[-1] == "collect2: error: ld returned 1 exit status"
        )
    else:
        valid = not linked.returncode and library.exists() and not messages
    if linked.stdout or not valid:
        raise ValueError(f"{obj}: unexpected strict link outcome {linked}")
    return {
        "exit": linked.returncode,
        "undefined_limits": undefined,
        "diagnostics": messages,
    }


def _build(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path | None, dict[str, Any]]:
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
    diagnostics = compiled.stderr.splitlines()
    if (
        compiled.returncode != int(profile.rejected)
        or obj.exists() == profile.rejected
        or compiled.stdout
        or diagnostics != ([_BARE_LIMIT_ERROR] if profile.rejected else [])
    ):
        raise ValueError(f"{profile.name}: unexpected compiler outcome {compiled}")
    result: dict[str, Any] = {
        "compile": {"exit": compiled.returncode, "diagnostics": diagnostics},
        "object": None,
        "link": None,
        "library": None,
    }
    if profile.rejected:
        return None, result
    mode = MODES["-m64"]
    result["object"] = {
        **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
        **_stack_evidence(obj, profile, linked=False),
    }
    dependency = profile.link_dependency
    result["link"] = _strict_link_evidence(work, cc, obj, library, dependency)
    if dependency:
        return None, result
    exports = dynamic_symbols(library, "--defined-only")
    if set(exports) != {*_PROBES, SYMBOL}:
        raise ValueError(f"{library}: unexpected dynamic exports {exports}")
    result["library"] = {
        **inspect_provider(library, mode, "ET_DYN", language="c", swapped=swapped),
        **_stack_evidence(library, profile, linked=True),
        "imports": sorted(dynamic_symbols(library, "--undefined-only")),
    }
    return library, result


def _link_provider(
    work: Path, cc: str, obj: Path, library: Path, runtime: tuple[str, ...]
) -> subprocess.CompletedProcess[str]:
    return run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-Wl,-z,defs",
            "-Xlinker",
            "--version-script",
            "-Xlinker",
            work / "exports.map",
            obj.name,
            "-Wl,--as-needed",
            *runtime,
            "-lc",
            "-o",
            library.name,
        ],
        obj.parent,
        check=False,
    )


def _exercise(client: Path, library: Path, score: int) -> dict[str, Any]:
    proc = subprocess.run(
        [client],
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
        or len(fields) != 5
        or not all(field.isdecimal() for field in fields)
    ):
        raise ValueError(f"{library}: unexpected frozen-client output {proc}")
    value, *calls = map(int, fields)
    if (value, calls) != (score, [22, 28, 8, 30]):
        raise ValueError(f"{library}: unexpected client results {fields}")
    return {"score": value, "frame_results": dict(zip(_PROBES, calls, strict=True))}


def _prepare(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)
    (work / "bounded-calls.S").write_text(_BOUND_CALLS)
    (work / "deep-client.c").write_text(_DEEP_CLIENT)
    exports = " ".join(f"{name};" for name in (*_PROBES, SYMBOL))
    (work / "exports.map").write_text(f"{{ global: {exports} local: *; }};\n")
    baseline, _ = _build(work, cc, Profile(), work / "baseline", swapped=False)
    if baseline is None:
        raise ValueError("no baseline provider for the frozen client")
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
            "bounded-calls.S",
            baseline,
            "-o",
            client,
        ],
        work,
    )
    if not {*_PROBES, SYMBOL} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing frozen fixture imports")
    return client, {
        "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        "baseline": _exercise(client, baseline, 24),
    }


def _runtime_transition(work: Path, cc: str) -> dict[str, Any]:
    images = {}
    for split, flags in ((False, ()), (True, (SPLIT,))):
        image = work / ("split-client" if split else "contiguous-client")
        run(
            [
                cc,
                "-m64",
                "-O2",
                "-pthread",
                "-fuse-ld=bfd",
                "-Wl,--build-id=none",
                *flags,
                "-x",
                "c",
                "deep-client.c",
                "-o",
                image,
            ],
            work,
        )
        images[split] = image
    observations = {}
    for kind, split, frames, budget in (
        ("shallow_contiguous", False, 6, 1 << 20),
        ("deep_contiguous", False, 24, 8 << 20),
        ("deep_split", True, 24, 1 << 20),
    ):
        image = images[split]
        measured = run(
            ["prlimit", f"--stack={budget}:", "--", image, str(frames)], work
        )
        fields = measured.stdout.split()
        if (
            measured.stderr
            or len(fields) != 3
            or not all(field.isdecimal() for field in fields)
        ):
            raise ValueError(f"{image}: unexpected sustained stack result {measured}")
        total, outside, stack_limit = map(int, fields)
        if (
            total != frames * (frames + 1)
            or stack_limit != budget
            or (not split and outside != 0)
            or (split and not 0 < outside <= frames)
        ):
            raise ValueError(
                f"{image}: inconsistent stack segment observation {measured.stdout}"
            )
        observations[kind] = {
            "frames": frames,
            "soft_stack_limit_bytes": stack_limit,
            "sum": total,
            "observed_additional_segment": outside > 0,
            "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
        }
    return observations


def _runtime_dependencies(work: Path, cc: str) -> dict[str, Any]:
    directory = work / "link-runtime-controls"
    directory.mkdir()
    obj, library = directory / "provider.o", directory / LIBRARY
    run(
        [*_command(work, cc, Profile((SPLIT,))), "-c", "provider.c", "-o", obj],
        work,
    )
    observations = {}
    for label, runtime, expected in (
        ("no_gcc_runtime", (), _HELPERS),
        ("static_gcc_runtime", ("-lgcc",), {"_Unwind_Resume", "__gcc_personality_v0"}),
    ):
        linked = _link_provider(work, cc, obj, library, runtime)
        messages = link_diagnostic_lines(linked.stderr)
        undefined = sorted(
            {symbol for line in messages for symbol in _UNDEFINED.findall(line)}
        )
        if (
            linked.returncode != 1
            or linked.stdout
            or library.exists()
            or set(undefined) != expected
            or messages[-1] != "collect2: error: ld returned 1 exit status"
        ):
            raise ValueError(
                f"{label}: unexpected split-stack runtime link outcome {linked}"
            )
        observations[label] = {"exit": linked.returncode, "undefined": undefined}
    return observations


def _invalid_registers(work: Path, cc: str) -> dict[str, Any]:
    outcomes = {}
    for register in ("none", "r14d"):
        obj = work / "invalid.o"
        flag = REGISTER + register
        proc = run(
            [*_command(work, cc, Profile((flag,))), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        diagnostics = [f"cc1: error: unrecognized register name '{register}'"]
        if (
            proc.returncode != 1
            or obj.exists()
            or proc.stdout
            or proc.stderr.splitlines() != diagnostics
        ):
            raise ValueError(f"{flag}: unexpected compiler refusal {proc}")
        outcomes[flag] = {"exit": proc.returncode, "diagnostics": diagnostics}
    return outcomes


def _observe(work: Path, cc: str, profile: Profile, client: Path) -> dict[str, Any]:
    compiler = _query(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build(work, cc, profile, directory / "original", swapped=False)
    new, after = _build(work, cc, profile, directory / "swapped", swapped=True)
    if (old is None) != (new is None):
        raise ValueError(f"{profile.name}: asymmetric provider outcome")
    artifact = {
        "original": before,
        "swapped": after,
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
        "observation": {"compiler": compiler, **artifact},
        "artifact_observation": artifact,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    baseline = library(Profile())
    split = Profile((SPLIT,))
    limited = Profile((f"{REGISTER}r14",))
    return public_controls(
        work,
        (
            ("same_layout_with_split_stack", baseline, library(split)),
            ("same_layout_with_register_limit", baseline, library(limited)),
            ("reordered_split_stack_layout", library(split), library(split, "swapped")),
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
            "runtime_transition": _runtime_transition(work, cc),
            "runtime_dependencies": _runtime_dependencies(work, cc),
            "invalid_registers": _invalid_registers(work, cc),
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
