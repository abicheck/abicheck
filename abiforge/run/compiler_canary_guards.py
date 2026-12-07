"""Replay x86-64 GCC canary addresses, guard dependencies and client outcomes."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_canary_guards import (
    GLOBAL_SYMBOL,
    GUARD,
    OFFSET,
    REGISTER,
    SYMBOL as GUARD_SYMBOL,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_multilib import MODES
from abiforge.model.compiler_stack_canaries import STRONG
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

_AddressInspections = dict[bytes, tuple[dict[str, list[str]], list[tuple[str, str]]]]

_PROVIDER = """\
#include "packet.h"

unsigned guard_probe(unsigned value) {
    volatile unsigned char bytes[8];
    unsigned i = value & 7;
    bytes[i] = (unsigned char)(value + 7);
    return bytes[i];
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_GUARD_INIT = """\
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/random.h>

__attribute__((visibility("hidden"))) uintptr_t __stack_chk_guard;

static __attribute__((constructor)) void initialize_stack_guard(void) {
    ssize_t result;
    do {
        result = getrandom(&__stack_chk_guard, sizeof(__stack_chk_guard), 0);
    } while (result == -1 && errno == EINTR);
    if (result != sizeof(__stack_chk_guard))
        abort();
}
"""
_CLIENT = """\
#define _GNU_SOURCE
#include <asm/prctl.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/random.h>
#include <sys/syscall.h>
#include <unistd.h>
#include "packet.h"

unsigned guard_probe(unsigned);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    uint64_t guard_slots[12];
    uintptr_t original_gs;
    ssize_t result;
    do {
        result = getrandom(guard_slots, sizeof(guard_slots), 0);
    } while (result == -1 && errno == EINTR);
    if (result != sizeof(guard_slots) || syscall(SYS_arch_prctl, ARCH_GET_GS, &original_gs) != 0)
        return 2;
    if (syscall(SYS_arch_prctl, ARCH_SET_GS, &guard_slots[2]) != 0)
        return 3;
    int score = mode_score(&packet);
    unsigned before = guard_probe(7);
    unsigned after = guard_probe(17);
    if (syscall(SYS_arch_prctl, ARCH_SET_GS, original_gs) != 0)
        return 4;
    printf("%d %u %u\\n", score, before, after);
    return 0;
}
"""
_PROBE = "guard_probe"
_FAIL_SYMBOL = "__stack_chk_fail"
_SEGMENT_OPERAND = re.compile(r"%(fs|gs):(0x[0-9a-f]+|\(%[a-z0-9]+\)),")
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
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        "-fno-ident",
        f"-fdebug-prefix-map={work}=/abiforge/canary-guards",
        *profile.flags,
    ]


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            *_command(work, cc, profile),
            "-Q",
            "--help=target",
            "--help=optimizers",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "int witness;\n",
    )
    expected = profile.compiler_settings
    settings = {}
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in expected:
            settings[fields[0]] = fields[1].strip() if len(fields) == 2 else ""
    if result.stderr or settings != expected:
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {settings}, {result.stderr!r}"
        )
    return settings


def _operand_value(operand: str) -> int | str:
    if operand.startswith("("):
        return "register"
    value = int(operand, 16)
    return value if value < (1 << 63) else value - (1 << 64)


def _address_inputs(
    path: Path, inspections: _AddressInspections
) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    key = path.read_bytes()
    if key not in inspections:
        functions = disassembled_functions(path, (_PROBE, SYMBOL))
        readelf = run(["readelf", "-rW", path], path.parent)
        if readelf.stderr:
            raise ValueError(
                f"{path}: unexpected relocation diagnostics {readelf.stderr}"
            )
        relocations = [
            (fields[2], fields[4].split("@", 1)[0])
            for line in readelf.stdout.splitlines()
            if len(fields := line.split()) >= 5 and fields[2].startswith("R_X86_64_")
        ]
        inspections[key] = functions, relocations
    return inspections[key]


def _address_evidence(
    path: Path, profile: Profile, inspections: _AddressInspections, *, linked: bool
) -> dict[str, Any]:
    functions, relocations = _address_inputs(path, inspections)
    operands = {
        function: [
            (reg, _operand_value(value))
            for reg, value in _SEGMENT_OPERAND.findall("\n".join(body))
        ]
        for function, body in functions.items()
    }
    wanted: list[tuple[str, int | str]] = []
    if profile.protected and profile.guard == "tls":
        value = "register" if profile.dependency else profile.offset
        wanted = [(profile.register, value)] * 2
    probe = functions[_PROBE]
    calls = [line for line in probe if line.startswith("call") and _FAIL_SYMBOL in line]
    resolved_global = any(f"<{GLOBAL_SYMBOL}>" in line for line in probe)
    observed = [
        (kind, symbol)
        for kind, symbol in relocations
        if symbol in {_FAIL_SYMBOL, profile.dependency}
    ]
    if linked:
        expected = [("R_X86_64_JUMP_SLOT", _FAIL_SYMBOL)] if profile.protected else []
    else:
        expected = [("R_X86_64_PLT32", _FAIL_SYMBOL)] if profile.protected else []
        if profile.dependency:
            expected.append(("R_X86_64_REX_GOTPCRELX", profile.dependency))
    if (
        operands != {_PROBE: wanted, SYMBOL: []}
        or len(calls) != int(linked and profile.protected)
        or resolved_global != (linked and profile.dependency == GLOBAL_SYMBOL)
        or sorted(observed) != sorted(expected)
    ):
        raise ValueError(
            f"{path}: unexpected guard evidence {operands}, {calls}, {resolved_global}, {observed}"
        )
    return {
        "segment_operands": operands,
        "linked_failure_calls": len(calls),
        "resolved_global_guard": resolved_global,
        "guard_and_failure_relocations": observed,
    }


def _link(
    cc: str, obj: Path, library: Path, *, initializer: Path | None = None
) -> subprocess.CompletedProcess[str]:
    extra = [initializer] if initializer is not None else []
    return run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-Wl,-z,defs",
            obj.name,
            *extra,
            "-lc",
            "-o",
            library.name,
        ],
        obj.parent,
        check=False,
    )


def _strict_link(cc: str, obj: Path, library: Path, dependency: str) -> dict[str, Any]:
    linked = _link(cc, obj, library)
    diagnostics = link_diagnostic_lines(linked.stderr)
    missing = [symbol for line in diagnostics for symbol in _UNDEFINED.findall(line)]
    if dependency:
        valid = (
            linked.returncode == 1
            and not library.exists()
            and bool(missing)
            and set(missing) == {dependency}
            and diagnostics[-1] == "collect2: error: ld returned 1 exit status"
        )
    else:
        valid = not linked.returncode and library.exists() and not diagnostics
    if linked.stdout or not valid:
        raise ValueError(f"{obj}: unexpected strict link diagnostics {diagnostics}")
    return {
        "exit": linked.returncode,
        "diagnostics": [
            line.replace(str(obj.parent) + "/", "") for line in diagnostics
        ],
        "undefined_guards": missing,
    }


def _build(
    work: Path,
    cc: str,
    profile: Profile,
    directory: Path,
    initializer: Path,
    inspections: _AddressInspections,
    *,
    swapped: bool,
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
    )
    if compiled.stdout or compiled.stderr:
        raise ValueError(f"{obj}: unexpected provider diagnostics {compiled.stderr!r}")
    mode = MODES["-m64"]
    artifact = {
        "object": {
            **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
            **_address_evidence(obj, profile, inspections, linked=False),
        },
        "strict_link": _strict_link(cc, obj, library, profile.dependency),
        "link_with_global_initializer": None,
        "library": None,
    }
    if profile.dependency == GLOBAL_SYMBOL:
        fixed = _link(cc, obj, library, initializer=initializer)
        if fixed.returncode or fixed.stdout or fixed.stderr or not library.exists():
            raise ValueError(f"{obj}: initialized guard failed strict linking: {fixed}")
        artifact["link_with_global_initializer"] = {"exit": fixed.returncode}
    if not library.exists():
        return None, artifact
    exports = dynamic_symbols(library, "--defined-only")
    imports = sorted(dynamic_symbols(library, "--undefined-only"))
    required = {f"{_FAIL_SYMBOL}@GLIBC_2.4"} if profile.protected else set()
    if profile.dependency == GLOBAL_SYMBOL:
        required.update(
            {
                "abort@GLIBC_2.2.5",
                "getrandom@GLIBC_2.25",
                "__errno_location@GLIBC_2.2.5",
            }
        )
    if set(exports) != {SYMBOL, _PROBE} or set(imports) != required:
        raise ValueError(
            f"{library}: unexpected exports {exports} or imports {imports}"
        )
    artifact["library"] = {
        **inspect_provider(library, mode, "ET_DYN", language="c", swapped=swapped),
        **_address_evidence(library, profile, inspections, linked=True),
        "imports": imports,
    }
    return library, artifact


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
        or len(fields) != 3
        or not all(field.isdecimal() for field in fields)
    ):
        raise ValueError(f"{library}: unexpected frozen client result {result}")
    value, *results = map(int, fields)
    if (value, results) != (score, [14, 24]):
        raise ValueError(f"{library}: unexpected client results {fields}")
    return {"score": value, "guard_probe_results": results}


def _prepare(
    work: Path, cc: str, inspections: _AddressInspections
) -> tuple[Path, Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)
    (work / "guard-init.c").write_text(_GUARD_INIT)
    initializer = work / "guard-init.o"
    run(
        [
            cc,
            "-m64",
            "-x",
            "c",
            "-std=c11",
            "-O2",
            "-fPIC",
            "-fno-ident",
            "-fno-stack-protector",
            "-c",
            "guard-init.c",
            "-o",
            initializer,
        ],
        work,
    )
    baseline, _ = _build(
        work,
        cc,
        Profile((STRONG,)),
        work / "baseline",
        initializer,
        inspections,
        swapped=False,
    )
    if baseline is None:
        raise ValueError("no provider for the frozen client")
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
    if not {SYMBOL, _PROBE} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing frozen provider imports")
    return (
        initializer,
        client,
        {
            "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
            "global_initializer_sha256": hashlib.sha256(
                initializer.read_bytes()
            ).hexdigest(),
            "baseline": _exercise(client, baseline, 24),
        },
    )


def _invalid_controls(work: Path, cc: str) -> dict[str, Any]:
    invalid = [
        (
            (STRONG, f"{GUARD}unknown_guard"),
            [
                f"{Path(cc).name}: error: unrecognized argument in option '{GUARD}unknown_guard'",
                f"{Path(cc).name}: note: valid arguments to '{GUARD}' are: global tls",
            ],
        ),
        (
            (STRONG, GUARD_SYMBOL),
            [f"{Path(cc).name}: error: missing argument to '{GUARD_SYMBOL}'"],
        ),
    ]
    for mode in ((), (f"{GUARD}global",)):
        for reg in ("rax", "ds"):
            invalid.append(
                (
                    (STRONG, *mode, f"{REGISTER}{reg}"),
                    [
                        f"cc1: error: '{reg}' is not a valid base register in '{REGISTER}'"
                    ],
                )
            )
        for value, kind in (
            ("2147483648", "offset"),
            ("-2147483649", "offset"),
            ("not_number", "number"),
        ):
            invalid.append(
                (
                    (STRONG, *mode, f"{OFFSET}{value}"),
                    [f"cc1: error: '{value}' is not a valid {kind} in '{OFFSET}'"],
                )
            )
    outcomes = {}
    for flags, expected in invalid:
        profile = Profile(flags)
        obj = work / "invalid.o"
        result = run(
            [*_command(work, cc, profile), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        diagnostics = result.stderr.splitlines()
        if (
            result.returncode != 1
            or obj.exists()
            or result.stdout
            or diagnostics != expected
        ):
            raise ValueError(
                f"{profile.name}: unexpected invalid guard outcome {result}"
            )
        outcomes[profile.name] = {
            "exit": result.returncode,
            "diagnostics": diagnostics,
            "stage": "frontend" if diagnostics[0].startswith("cc1:") else "driver",
        }
    return outcomes


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    initializer: Path,
    client: Path,
    inspections: _AddressInspections,
    comparisons: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    settings = _query(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, original = _build(
        work,
        cc,
        profile,
        directory / "original",
        initializer,
        inspections,
        swapped=False,
    )
    new, swapped = _build(
        work, cc, profile, directory / "swapped", initializer, inspections, swapped=True
    )
    if (old is None) != (new is None):
        raise ValueError(f"{profile.name}: providers differed in link outcome")
    runtime: dict[str, Any]
    if old is None or new is None:
        runtime = {"status": "link_refused"}
        checker = None
    else:
        # Independently built providers can share the same exact ELF pair.
        key = (original["library"]["sha256"], swapped["library"]["sha256"])
        if key not in comparisons:
            comparisons[key] = check_layout(old, new)
        checker = comparisons[key]
        runtime = (
            {
                "status": "executed",
                "original": _exercise(client, old, 24),
                "swapped": _exercise(client, new, 34),
            }
            if profile.runtime_available
            else {"status": "guard_slot_unconfigured"}
        )
    artifacts = {
        "original": original,
        "swapped": swapped,
        "client": runtime,
        "checker": checker,
    }
    return {
        "flags": profile.flags,
        "observation": {"compiler_settings": settings, **artifacts},
        "artifact_observation": artifacts,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    tls = Profile((STRONG,))
    gs = Profile((STRONG, f"{REGISTER}gs", f"{OFFSET}48"))
    global_guard = Profile((STRONG, f"{GUARD}global"))
    return public_controls(
        work,
        (
            ("same_layout_with_configured_gs", library(tls), library(gs)),
            (
                "same_layout_with_global_initializer",
                library(tls),
                library(global_guard),
            ),
            (
                "reordered_layout_with_global_initializer",
                library(global_guard),
                library(global_guard, "swapped"),
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    inspections: _AddressInspections = {}
    initializer, client, baseline = _prepare(work, cc, inspections)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    comparisons: dict[tuple[str, str], dict[str, Any]] = {}
    rows = {
        profile.name: _observe(
            work, cc, profile, initializer, client, inspections, comparisons
        )
        for profile in profiles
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
