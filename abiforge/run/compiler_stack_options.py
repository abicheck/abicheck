"""Verify GCC x86-64 stack choices using disassembly and an aligned frozen client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Protocol, TypeVar

from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_stack_options import (
    INCOMING,
    PREFERRED,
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
from abiforge.run.single_factors import run

_PROVIDER = """\
#include "packet.h"
typedef unsigned int vector4 __attribute__((vector_size(16)));
int stack_leaf(unsigned index) {
    volatile unsigned char scratch[80];
    unsigned i = index & 63;
    scratch[i] = (unsigned char)index;
    return scratch[i] + 9;
}
int stack_vector(unsigned index) {
    volatile vector4 values = {11, 23, 37, 49};
    return values[index & 3];
}
extern unsigned stack_mark(unsigned, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned);
unsigned stack_report(unsigned value) {
    volatile unsigned offset = 3;
    return stack_mark(1, 2, 3, 4, 5, 6, value) + offset;
}
int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_MARK = """\
.text
.globl stack_mark
.hidden stack_mark
.type stack_mark, @function
stack_mark:
    movl 8(%rsp), %eax
    shll $12, %eax
    leaq 8(%rsp), %rdx
    andl $4095, %edx
    orl %edx, %eax
    ret
.size stack_mark, .-stack_mark
.section .note.GNU-stack,"",@progbits
"""
_CLIENT_ENTRY = r"""
.text
.macro CALL_ALIGNED wrapper, target
.globl \wrapper
.type \wrapper, @function
\wrapper:
    pushq %rbp
    movq %rsp, %rbp
    andq $-4096, %rsp
    call \target@PLT
    leave
    ret
.size \wrapper, .-\wrapper
.endm
CALL_ALIGNED call_score, mode_score
CALL_ALIGNED call_stack_leaf, stack_leaf
CALL_ALIGNED call_stack_vector, stack_vector
CALL_ALIGNED call_stack_report, stack_report
.section .note.GNU-stack,"",@progbits
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"
int call_score(const struct ModePacket *);
int call_stack_leaf(unsigned);
int call_stack_vector(unsigned);
unsigned call_stack_report(unsigned);
int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d %d %u\\n",
        call_score(&packet), call_stack_leaf(7), call_stack_vector(7), call_stack_report(17));
    return 0;
}
"""
_PROBES = ("stack_leaf", "stack_vector", "stack_report")
_LABEL = re.compile(r"^[0-9a-f]+ <([^>]+)>:$")
_INSTRUCTION = re.compile(r"^\s*[0-9a-f]+:\s+(\S.*)$")
_ALLOCATION = re.compile(r"^sub\s+\$(0x[0-9a-f]+),%rsp$")
_ALIGNMENT = re.compile(r"^and\s+\$(0x[0-9a-f]+),%rsp$")
_BELOW_RSP = re.compile(r"-0x[0-9a-f]+\(%rsp(?:[,)])")


def _compiler_flags(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        "-m64",
        "-fno-stack-protector",
        *profile.flags,
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/stack",
    ]


def _observe_settings(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    query = run(
        [
            *_compiler_flags(work, cc, profile),
            "-Q",
            "--help=target",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "",
    )
    expected = {
        "-mred-zone": "[enabled]" if profile.red_zone_enabled else "[disabled]",
        "-mno-red-zone": "[disabled]" if profile.red_zone_enabled else "[enabled]",
        "-mstackrealign": "[enabled]" if profile.realign_enabled else "[disabled]",
        PREFERRED: str(profile.preferred_option),
        INCOMING: str(profile.incoming_option),
    }
    settings = {
        fields[0]: fields[1]
        for line in query.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    if query.stderr or settings != expected:
        raise ValueError(
            f"{profile.name}: unexpected GCC stack settings {settings}, {query.stderr!r}"
        )
    return settings


def disassembled_functions(path: Path, names: tuple[str, ...]) -> dict[str, list[str]]:
    dump = run(["objdump", "-d", "--no-show-raw-insn", path], path.parent)
    bodies: dict[str, list[str]] = {name: [] for name in names}
    current: list[str] | None = None
    for line in dump.stdout.splitlines():
        if label := _LABEL.fullmatch(line):
            current = bodies.get(label[1])
        elif current is not None and (instruction := _INSTRUCTION.match(line)):
            current.append(instruction[1].strip())
    if dump.stderr or not all(bodies.values()):
        raise ValueError(f"{path}: incomplete disassembly for {names}")
    return bodies


def _frame_operations(path: Path, profile: Profile) -> dict[str, dict[str, Any]]:
    frames = {}
    for name, body in disassembled_functions(path, _PROBES).items():
        allocations = [
            int(op[1], 16) for line in body if (op := _ALLOCATION.match(line))
        ]
        alignments = [
            (1 << 64) - int(op[1], 16)
            for line in body
            if (op := _ALIGNMENT.match(line))
        ]
        below_rsp = sum(bool(_BELOW_RSP.search(line)) for line in body)
        if not profile.red_zone_enabled and below_rsp:
            raise ValueError(f"{path}: unexpected stack instructions in {name}")
        frames[name] = {
            "stack_allocations": allocations,
            "stack_alignments": alignments,
            "references_below_rsp": below_rsp,
        }
    return frames


def _build(
    work: Path, cc: str, profile: Profile, mark: Path, directory: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj, library = directory / "provider.o", directory / LIBRARY
    compiled = run(
        [
            *_compiler_flags(work, cc, profile),
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    linked = run(
        [cc, *shared_flags(("-m64",)), obj.name, mark, "-o", library.name], directory
    )
    if compiled.stdout or compiled.stderr or linked.stdout or linked.stderr:
        raise ValueError(
            f"{profile.name}: unexpected build diagnostics {compiled.stderr!r}, {linked.stderr!r}"
        )
    if dynamic_symbols(library, "--defined-only").keys() != {SYMBOL, *_PROBES}:
        raise ValueError(f"{library}: unexpected exports")
    mode = MODES["-m64"]
    return library, {
        "object": {
            **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
            "frames": _frame_operations(obj, profile),
        },
        "library": {
            **inspect_provider(library, mode, "ET_DYN", language="c", swapped=swapped),
            "frames": _frame_operations(library, profile),
        },
    }


def _exercise(
    client: Path, library: Path, profile: Profile, expected_score: int
) -> dict[str, int]:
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
        or len(fields) != 4
        or not all(field.isdecimal() for field in fields)
    ):
        raise ValueError(f"{profile.name}: unexpected client output {result}")
    score, leaf, vector, tagged = map(int, fields)
    argument, residue = divmod(tagged - 3, 4096)
    if (score, leaf, vector, argument) != (expected_score, 16, 49, 17) or residue % (
        1 << profile.preferred_bits
    ):
        raise ValueError(
            f"{profile.name}: unexpected client results or call alignment {result.stdout}"
        )
    return {
        "score": score,
        "leaf": leaf,
        "vector": vector,
        "seventh_argument": argument,
        "pre_call_rsp_mod_4096": residue,
    }


def _prepare(work: Path, cc: str) -> tuple[Path, Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "mark.S").write_text(_MARK)
    (work / "client.c").write_text(_CLIENT)
    (work / "client_entry.S").write_text(_CLIENT_ENTRY)
    mark = work / "mark.o"
    run([cc, "-m64", "-c", "mark.S", "-o", mark], work)
    baseline, _ = _build(work, cc, Profile(), mark, work / "baseline", swapped=False)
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
            "client_entry.S",
            baseline,
            "-o",
            client,
        ],
        work,
    )
    imports = dynamic_symbols(client, "--undefined-only")
    if not {SYMBOL, *_PROBES} <= imports.keys():
        raise ValueError(f"{client}: missing frozen fixture imports")
    return (
        mark,
        client,
        {
            "sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
            "baseline": _exercise(client, baseline, Profile(), 24),
        },
    )


def _invalid_bounds(work: Path, cc: str) -> dict[str, Any]:
    outcomes = {}
    for prefix in (PREFERRED, INCOMING):
        for bound in (2, 13):
            flag = f"{prefix}{bound}"
            obj = work / "invalid.o"
            result = run(
                [cc, "-m64", flag, "-x", "c", "-c", "-", "-o", obj],
                work,
                "",
                check=False,
            )
            expected = f"cc1: error: '{flag}' is not between 3 and 12"
            if (
                result.returncode != 1
                or result.stdout
                or result.stderr.splitlines() != [expected]
                or obj.exists()
            ):
                raise ValueError(f"{flag}: unexpected invalid-boundary result {result}")
            outcomes[flag] = {"exit": result.returncode, "diagnostic": expected}
    return outcomes


def _observe(
    work: Path, cc: str, profile: Profile, mark: Path, client: Path
) -> dict[str, Any]:
    compiler = _observe_settings(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build(work, cc, profile, mark, directory / "original", swapped=False)
    new, after = _build(work, cc, profile, mark, directory / "swapped", swapped=True)
    artifacts = {
        "original": before,
        "swapped": after,
        "client": {
            "original": _exercise(client, old, profile, 24),
            "swapped": _exercise(client, new, profile, 34),
        },
        "checker": check_layout(old, new),
    }
    return {
        "flags": profile.flags,
        "observation": {"compiler_settings": compiler, **artifacts},
        "artifact_observation": artifacts,
    }


class _NamedProfile(Protocol):
    @property
    def name(self) -> str: ...


_Profile = TypeVar("_Profile", bound=_NamedProfile)


def check_observation_cover(
    rows: dict[str, Any], cover: dict[_Profile, _Profile], key: str
) -> None:
    for profile, representative in cover.items():
        if (
            profile.name in rows
            and rows[profile.name][key] != rows[representative.name][key]
        ):
            raise ValueError(
                f"{profile.name}: observations differ from {representative.name}"
            )
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str) -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    baseline = Profile()
    no_red_zone = Profile(red_zone=("-mno-red-zone",))
    realigned = Profile(realign=("-mstackrealign",))
    return public_controls(
        work,
        (
            (
                "same_layout_without_red_zone",
                library(baseline, "original"),
                library(no_red_zone, "original"),
            ),
            (
                "same_layout_with_realignment",
                library(baseline, "original"),
                library(realigned, "original"),
            ),
            (
                "reordered_layout_with_realignment",
                library(realigned, "original"),
                library(realigned, "swapped"),
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    mark, client, control = _prepare(work, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(work, cc, profile, mark, client) for profile in profiles
    }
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
            "client": control,
            "invalid_boundaries": _invalid_bounds(work, cc),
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
