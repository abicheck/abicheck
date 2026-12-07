"""Replay GCC floating evaluation and x87 return behavior on Linux x86-64."""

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

from abiforge.model.compiler_fp_evaluation import (
    MATH,
    MATH_VALUES,
    PRECISION,
    PRECISION_VALUES,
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

double expression(double big, double increment) {
    return (big + increment) - big;
}

double assignment(double big, double increment) {
    double rounded = big + increment;
    return rounded - big;
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_EXTENDED = """\
long double extended_add(long double first, long double second) {
    return first + second;
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

double expression(double, double);
double assignment(double, double);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %a %a\\n", mode_score(&packet),
        expression(10000000000000000., 1.), assignment(10000000000000000., 1.));
    return 0;
}
"""
_EXTENDED_CLIENT = """\
#include <stdio.h>

long double extended_add(long double, long double);

int main(void) {
    printf("%La\\n", extended_add(4.25L, 1.5L));
    return 0;
}
"""
_NARROW = ("expression", "assignment")
_WIDE = "extended_add"
_SOFTWARE = {"__adddf3", "__subdf3"}
_PRECISION_ERROR = "'-fexcess-precision=16' is not compatible with '-mfpmath=387'"
_RETURN_ERROR = "x87 register return with x87 disabled"
_UNDEFINED = re.compile(r"undefined reference to \x60([a-zA-Z_][a-zA-Z_0-9]*)'")
_HEX_FLOAT = re.compile(r"0x[0-9a-f]+(?:\.[0-9a-f]+)?p[+-]\d+")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _command(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        "-m64",
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        "-fno-diagnostics-show-caret",
        f"-fdebug-prefix-map={work}=/abiforge/fp-evaluation",
        *profile.flags,
    ]


def _diagnostics(stderr: str, warning: str, errors: set[str]) -> list[str]:
    lines = stderr.splitlines()
    observed = {line.split("error: ", 1)[1] for line in lines if "error: " in line}
    warnings = [line for line in lines if "warning:" in line]
    if (
        observed != errors
        or warnings != ([warning] if warning else [])
        or any(
            "error: " not in line
            and "warning:" not in line
            and not re.fullmatch(
                r"(?:provider|extended)\.c: In function '[^']+':", line
            )
            for line in lines
        )
    ):
        raise ValueError(
            f"unexpected floating diagnostics {stderr!r}, expected {errors}, {warning!r}"
        )
    return lines


def _query(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    command = _command(work, cc, profile)
    opts = run(
        [
            *command,
            "-Q",
            "--help=target",
            "--help=common",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "int witness;\n",
    )
    expected = profile.compiler_settings
    actual = {
        fields[0]: fields[1]
        for line in opts.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    macro_probe = run([*command, "-dM", "-E", "-"], work, "", check=False)
    expected_macros = {
        "__FLT_EVAL_METHOD__": profile.evaluation_method,
        "__LDBL_MANT_DIG__": "64",
    }
    if profile.effective_math != "387":
        expected_macros.update({"__SSE_MATH__": "1", "__SSE2_MATH__": "1"})
    tracked = {
        "__FLT_EVAL_METHOD__",
        "__LDBL_MANT_DIG__",
        "__SSE_MATH__",
        "__SSE2_MATH__",
    }
    macros = {
        fields[1]: fields[2]
        for line in macro_probe.stdout.splitlines()
        if len(fields := line.split(maxsplit=2)) == 3 and fields[1] in tracked
    }
    if (
        actual != expected
        or macros != expected_macros
        or macro_probe.returncode != int(profile.precision_refused)
    ):
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {actual}, {macros}, {macro_probe.returncode}"
        )
    return {
        "target_options": actual,
        "macros": macros,
        "target_diagnostics": _diagnostics(
            opts.stderr, profile.fallback_warning, set()
        ),
        "macro_probe": {
            "exit": macro_probe.returncode,
            "diagnostics": _diagnostics(
                macro_probe.stderr,
                profile.fallback_warning,
                {_PRECISION_ERROR} if profile.precision_refused else set(),
            ),
        },
    }


def _compile(
    work: Path,
    cc: str,
    profile: Profile,
    obj: Path,
    *,
    extended: bool,
    swapped: bool = False,
) -> dict[str, Any]:
    source = "extended.c" if extended else "provider.c"
    proc = run(
        [
            *_command(work, cc, profile),
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            source,
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    errors = {_PRECISION_ERROR} if profile.precision_refused else set()
    if extended and not (profile.hardware and profile.x87_return):
        errors.add(_RETURN_ERROR)
    if (
        proc.stdout
        or proc.returncode != int(bool(errors))
        or obj.exists() == bool(errors)
    ):
        raise ValueError(f"{profile.name}/{source}: unexpected build outcome {proc}")
    return {
        "exit": proc.returncode,
        "diagnostics": _diagnostics(proc.stderr, profile.fallback_warning, errors),
    }


def _link(
    cc: str, obj: Path, library: Path, *, software: bool = False
) -> dict[str, Any]:
    proc = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj.name, "-o", library.name],
        obj.parent,
        check=False,
    )
    messages = link_diagnostic_lines(proc.stderr)
    missing = [symbol for line in messages for symbol in _UNDEFINED.findall(line)]
    if software:
        valid = (
            proc.returncode == 1
            and not library.exists()
            and set(missing) == _SOFTWARE
            and messages[-1] == "collect2: error: ld returned 1 exit status"
        )
    else:
        valid = not proc.returncode and library.exists() and not messages
    if not valid or proc.stdout:
        raise ValueError(f"{obj}: unexpected strict link outcome {proc}")
    return {
        "exit": proc.returncode,
        "diagnostics": messages,
        "undefined_helpers": missing,
    }


def _narrow_elf(
    path: Path, profile: Profile, *, swapped: bool, linked: bool
) -> dict[str, Any]:
    evidence = inspect_provider(
        path,
        MODES["-m64"],
        "ET_DYN" if linked else "ET_REL",
        language="c",
        swapped=swapped,
    )
    bodies = disassembled_functions(path, _NARROW)
    instructions = {}
    for name, body in bodies.items():
        ops = [line.split(maxsplit=1)[0] for line in body]
        x87 = sum(op.startswith(("fadd", "fsub")) for op in ops)
        sse = sum(op in ("addsd", "subsd") for op in ops)
        want_x87 = profile.math == "387" and profile.hardware
        want_sse = profile.effective_math != "387"
        if (bool(x87), bool(sse)) != (want_x87, want_sse):
            raise ValueError(
                f"{path}: unexpected arithmetic instructions in {name}: {body}"
            )
        instructions[name] = {
            "x87_add_sub_count": x87,
            "sse_add_sub_count": sse,
            "stack_operand_instructions": sum("(%rsp)" in line for line in body),
        }
    output = run(["readelf", "-rW", path], path.parent)
    relocations = [
        (fields[2], fields[4])
        for line in output.stdout.splitlines()
        if len(fields := line.split()) >= 5
        and fields[2].startswith("R_X86_64_")
        and fields[4] in _SOFTWARE
    ]
    expected = _SOFTWARE if profile.software_helpers else set()
    if output.stderr or {symbol for _, symbol in relocations} != expected:
        raise ValueError(
            f"{path}: unexpected float arithmetic helper relocations {relocations}"
        )
    return {
        **evidence,
        "instructions": instructions,
        "arithmetic_relocations": relocations,
    }


def _build_narrow(
    work: Path, cc: str, profile: Profile, out: Path, *, swapped: bool
) -> tuple[Path | None, dict[str, Any]]:
    out.mkdir(parents=True)
    obj, library = out / "provider.o", out / LIBRARY
    compiled = _compile(work, cc, profile, obj, extended=False, swapped=swapped)
    result: dict[str, Any] = {
        "compile": compiled,
        "object": None,
        "link": None,
        "library": None,
    }
    if compiled["exit"]:
        return None, result
    result["object"] = _narrow_elf(obj, profile, swapped=swapped, linked=False)
    result["link"] = _link(cc, obj, library, software=profile.software_helpers)
    if result["link"]["exit"]:
        return None, result
    if set(dynamic_symbols(library, "--defined-only")) != {*_NARROW, SYMBOL}:
        raise ValueError(f"{library}: unexpected double fixture exports")
    result["library"] = _narrow_elf(library, profile, swapped=swapped, linked=True)
    return library, result


def _extended_elf(path: Path, kind: str) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sizes = [
            size.value
            for cu in elf.get_dwarf_info().iter_CUs()
            for die in cu.iter_DIEs()
            if die.tag == "DW_TAG_base_type"
            and (name := die.attributes.get("DW_AT_name"))
            and name.value == b"long double"
            and (size := die.attributes.get("DW_AT_byte_size"))
        ]
        if (elf.elfclass, elf["e_machine"], elf["e_type"]) != (
            64,
            "EM_X86_64",
            kind,
        ) or sizes != [16]:
            raise ValueError(
                f"{path}: unexpected ELF or DWARF long-double type {sizes}"
            )
    body = disassembled_functions(path, (_WIDE,))[_WIDE]
    ops = [line.split(maxsplit=1)[0] for line in body]
    if not any(op.startswith("fadd") for op in ops) or not any(
        op.startswith("fld") for op in ops
    ):
        raise ValueError(f"{path}: no observed x87 long-double addition")
    return {"sha256": _digest(path), "long_double_size": sizes[0], "instructions": ops}


def _build_extended(
    work: Path, cc: str, profile: Profile, out: Path
) -> tuple[Path | None, dict[str, Any]]:
    out.mkdir(parents=True)
    obj, library = out / "extended.o", out / LIBRARY
    compiled = _compile(work, cc, profile, obj, extended=True)
    if compiled["exit"]:
        return None, {
            "compile": compiled,
            "object": None,
            "link": None,
            "library": None,
        }
    linked = _link(cc, obj, library)
    if set(dynamic_symbols(library, "--defined-only")) != {_WIDE}:
        raise ValueError(f"{library}: unexpected extended fixture exports")
    return library, {
        "compile": compiled,
        "object": _extended_elf(obj, "ET_REL"),
        "link": linked,
        "library": _extended_elf(library, "ET_DYN"),
    }


def _run_client(client: Path, library: Path) -> list[str]:
    proc = subprocess.run(
        [client],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode or proc.stderr:
        raise ValueError(f"{library}: unexpected client outcome {proc}")
    return proc.stdout.split()


def _exercise_narrow(
    client: Path, library: Path, profile: Profile, expected_score: int
) -> dict[str, Any]:
    fields = _run_client(client, library)
    if (
        len(fields) != 3
        or not fields[0].isdecimal()
        or not all(_HEX_FLOAT.fullmatch(value) for value in fields[1:])
    ):
        raise ValueError(f"{library}: unexpected floating client values {fields}")
    score = int(fields[0])
    calculated = tuple(float.fromhex(value) for value in fields[1:])
    if score != expected_score or calculated != profile.client_results:
        raise ValueError(
            f"{library}: client observed {score}, {calculated} for {profile.name}"
        )
    return {"score": score, "expression": fields[1], "assignment": fields[2]}


def _exercise_extended(client: Path, library: Path) -> str:
    fields = _run_client(client, library)
    if (
        len(fields) != 1
        or not _HEX_FLOAT.fullmatch(fields[0])
        or float.fromhex(fields[0]) != 5.75
    ):
        raise ValueError(f"{library}: unexpected extended client value {fields}")
    return fields[0]


def _prepare(work: Path, cc: str) -> tuple[Path, Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "extended.c").write_text(_EXTENDED)
    (work / "client.c").write_text(_CLIENT)
    (work / "extended-client.c").write_text(_EXTENDED_CLIENT)
    baseline, _ = _build_narrow(work, cc, Profile(), work / "baseline", swapped=False)
    wide, _ = _build_extended(work, cc, Profile(), work / "extended-baseline")
    if baseline is None or wide is None:
        raise ValueError("missing baseline floating provider")
    client, wide_client = work / "client", work / "extended-client"
    for name, binary, library, expected in (
        ("client.c", client, baseline, {*_NARROW, SYMBOL}),
        ("extended-client.c", wide_client, wide, {_WIDE}),
    ):
        run(
            [
                cc,
                "-m64",
                "-O2",
                "-Wl,-z,now",
                "-Wl,--build-id=none",
                "-x",
                "c",
                name,
                "-x",
                "none",
                library,
                "-o",
                binary,
            ],
            work,
        )
        if not expected <= dynamic_symbols(binary, "--undefined-only").keys():
            raise ValueError(f"{binary}: missing frozen floating imports")
    return (
        client,
        wide_client,
        {
            "narrow_sha256": _digest(client),
            "extended_sha256": _digest(wide_client),
            "narrow_baseline": _exercise_narrow(client, baseline, Profile(), 24),
            "extended_baseline": _exercise_extended(wide_client, wide),
        },
    )


def _invalid_options(work: Path, cc: str) -> dict[str, Any]:
    outcome = {}
    for flag, why, values, prefix in (
        (
            MATH + "bogus",
            f"unrecognized argument in option '{MATH}bogus'",
            MATH_VALUES,
            MATH,
        ),
        (
            PRECISION + "bogus",
            "unknown excess precision style 'bogus'",
            PRECISION_VALUES,
            PRECISION,
        ),
    ):
        obj = work / "invalid.o"
        result = run(
            [*_command(work, cc, Profile((flag,))), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        messages = [
            f"{Path(cc).name}: error: {why}",
            f"{Path(cc).name}: note: valid arguments to '{prefix}' are: {' '.join(sorted(values))}",
        ]
        if (
            result.returncode != 1
            or result.stdout
            or result.stderr.splitlines() != messages
            or obj.exists()
        ):
            raise ValueError(f"{flag}: unexpected floating driver refusal {result}")
        outcome[flag] = {"exit": result.returncode, "diagnostics": messages}
    return outcome


def _observe(
    work: Path, cc: str, profile: Profile, client: Path, wide_client: Path
) -> dict[str, Any]:
    settings = _query(work, cc, profile)
    out = work / "profiles" / profile.name
    old, normal = _build_narrow(work, cc, profile, out / "original", swapped=False)
    new, swapped = _build_narrow(work, cc, profile, out / "swapped", swapped=True)
    wide, extended = _build_extended(work, cc, profile, out / "extended")
    if (old is None) != (new is None):
        raise ValueError(f"{profile.name}: asymmetric floating provider result")
    artifact = {
        "original": normal,
        "swapped": swapped,
        "narrow_client": {
            "original": _exercise_narrow(client, old, profile, 24),
            "swapped": _exercise_narrow(client, new, profile, 34),
        }
        if old is not None and new is not None
        else None,
        "checker": check_layout(old, new)
        if old is not None and new is not None
        else None,
        "extended": {
            **extended,
            "client_value": _exercise_extended(wide_client, wide)
            if wide is not None
            else None,
        },
    }
    return {
        "flags": profile.flags,
        "observation": {"compiler_settings": settings, **artifact},
        "artifact_observation": artifact,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    baseline, x87 = Profile(), Profile((MATH + "387",))
    return public_controls(
        work,
        (
            ("same_layout_with_x87_evaluation", library(baseline), library(x87)),
            (
                "reordered_layout_with_x87_evaluation",
                library(x87),
                library(x87, "swapped"),
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, wide_client, baseline = _prepare(work, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(work, cc, profile, client, wide_client)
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
            "invalid_options": _invalid_options(work, cc),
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
            Path(tmp),
            args.cc,
            compact=args.compact,
            artifacts_only=args.artifacts,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
