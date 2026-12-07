"""Verify GCC branch hardening with exact ELF, safe callbacks and ABI findings."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from abiforge.model.compiler_branch_hardening import (
    CS,
    INDIRECT,
    KINDS,
    RETURN,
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

typedef int (*operation)(int);

static __attribute__((noinline, noclone)) int fixture_callback(int value) {
    return value + 11;
}

operation selected_operation = fixture_callback;

int invoke(operation callback, int value) {
    return callback(value) + 1;
}

int invoke_selected(int value) {
    return selected_operation(value) + 2;
}

int invoke_extended(operation callback, int value) {
    register operation pinned __asm__("r12") = callback;
    __asm__ volatile("" : "+r"(pinned));
    return pinned(value) + 3;
}

int finish(int value) {
    return value + 4;
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"

int invoke(int (*)(int), int);
int invoke_selected(int);
int invoke_extended(int (*)(int), int);
int finish(int);

static int add_seven(int value) {
    return value + 7;
}

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d %d %d %d\\n", mode_score(&packet), invoke(add_seven, 5),
        invoke_selected(5), invoke_extended(add_seven, 5), finish(5));
    return 0;
}
"""
_CALLBACKS = ("invoke", "invoke_selected", "invoke_extended")
_FUNCTIONS = ("fixture_callback", *_CALLBACKS, "finish", SYMBOL)
_EXPORTS = {*_CALLBACKS, "finish", SYMBOL, "selected_operation"}
_INDIRECT_THUNKS = {"__x86_indirect_thunk_rax", "__x86_indirect_thunk_r12"}
_RETURN_THUNK = "__x86_return_thunk"
_THUNKS = {*_INDIRECT_THUNKS, _RETURN_THUNK}
_CONFLICT = re.compile(r"error: '([^']+)' and '([^']+)' are not compatible")
_UNDEFINED = re.compile(r"undefined reference to \x60([a-zA-Z_][a-zA-Z_0-9]*)'")
_PROPERTY = re.compile(r"Properties: x86 feature: ([A-Z0-9_, ]+)")
_INDIRECT_CALL = re.compile(r"^call\s+\*(.+)")
_PREFIXED_CALL = re.compile(r"^cs\s+call\b")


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
        "-fcf-protection=none",
        f"-fdebug-prefix-map={work}=/abiforge/branch-hardening",
        *profile.flags,
    ]


def _query(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    command = _command(work, cc, profile)
    settings = run(
        [*command, "-Q", "--help=target", "-c", "-", "-o", "/dev/null"],
        work,
        "int witness;\n",
    )
    expected = profile.target_settings
    actual = {
        fields[0]: fields[1]
        for line in settings.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    macro_query = run([*command, "-dM", "-E", "-"], work, "")
    model = "__code_model_large__" if profile.large else "__code_model_small__"
    expected_macros = {model: "1"}
    if profile.cet:
        expected_macros["__CET__"] = str(profile.cet)
    macros = {
        fields[1]: fields[2]
        for line in macro_query.stdout.splitlines()
        if len(fields := line.split(maxsplit=2)) == 3
        and (fields[1].startswith("__code_model_") or fields[1] == "__CET__")
    }
    if (
        settings.stderr
        or macro_query.stderr
        or actual != expected
        or macros != expected_macros
    ):
        raise ValueError(f"{profile.name}: unexpected GCC settings {actual}, {macros}")
    return {"target_options": actual, "macros": macros}


def _thunk_symbols(path: Path, *, defined: bool) -> set[str]:
    selection = "--defined-only" if defined else "--undefined-only"
    result = run(["nm", selection, "--format=posix", path], path.parent)
    if result.stderr:
        raise ValueError(f"{path}: unexpected nm output {result.stderr!r}")
    return {
        fields[0]
        for line in result.stdout.splitlines()
        if (fields := line.split()) and fields[0] in _THUNKS
    }


def _frame_evidence(path: Path, profile: Profile) -> dict[str, Any]:
    evidence = {}
    for function, body in disassembled_functions(path, _FUNCTIONS).items():
        calls = [m[1] for line in body if (m := _INDIRECT_CALL.match(line))]
        if len(calls) != int(function in _CALLBACKS and profile.indirect == "keep"):
            raise ValueError(
                f"{path}: unexpected indirect calls in {function}: {calls}"
            )
        if (
            function == "invoke_selected"
            and calls
            and (calls[0].startswith("%") != profile.effective_register)
        ):
            raise ValueError(
                f"{path}: unexpected operand for the selected callback: {calls}"
            )
        prefixes = sum(_PREFIXED_CALL.search(line) is not None for line in body)
        if prefixes != int(function == "invoke_extended" and profile.effective_cs):
            raise ValueError(f"{path}: unexpected CS prefixes in {function}: {body}")
        fences = sum(line == "lfence" for line in body)
        expected_fences = int(profile.returned == "thunk-inline") + int(
            function in _CALLBACKS and profile.indirect == "thunk-inline"
        )
        if fences != expected_fences or (body[0] == "endbr64") != bool(profile.cet & 1):
            raise ValueError(
                f"{path}: unexpected hardening instructions in {function}: {body}"
            )
        evidence[function] = {
            "indirect_call_operands": calls,
            "cs_prefixed_calls": prefixes,
            "inline_fences": fences,
            "landing_pad": body[0] == "endbr64",
        }
    return evidence


def _elf(
    path: Path, profile: Profile, *, swapped: bool, linked: bool
) -> dict[str, Any]:
    evidence = inspect_provider(
        path,
        MODES["-m64"],
        "ET_DYN" if linked else "ET_REL",
        language="c",
        swapped=swapped,
    )
    imported, emitted = (
        _thunk_symbols(path, defined=False),
        _thunk_symbols(path, defined=True),
    )
    wanted_emitted = set(_INDIRECT_THUNKS) if profile.indirect == "thunk" else set()
    if profile.returned == "thunk":
        wanted_emitted.add(_RETURN_THUNK)
    if (
        imported != (set() if linked else set(profile.undefined_thunks))
        or emitted != wanted_emitted
    ):
        raise ValueError(
            f"{path}: unexpected thunk imports {imported} or definitions {emitted}"
        )
    readelf = run(["readelf", "-nWr", path], path.parent)
    properties = [
        name
        for line in readelf.stdout.splitlines()
        for match in _PROPERTY.finditer(line)
        for name in match[1].strip().split(", ")
    ]
    expected = [name for bit, name in ((1, "IBT"), (2, "SHSTK")) if profile.cet & bit]
    recognized = _THUNKS | {"selected_operation"}
    relocs = [
        (fields[2], fields[4])
        for line in readelf.stdout.splitlines()
        if len(fields := line.split()) >= 5
        and fields[2].startswith("R_X86_64_")
        and fields[4] in recognized
    ]
    if readelf.stderr or properties != expected:
        raise ValueError(f"{path}: unexpected CET properties {properties}")
    if (
        not linked
        and {symbol for _, symbol in relocs if symbol in _THUNKS} != imported | emitted
    ):
        raise ValueError(f"{path}: unexpected thunk relocations {relocs}")
    return {
        **evidence,
        "gnu_x86_features": properties,
        "functions": _frame_evidence(path, profile),
        "defined_thunks": sorted(emitted),
        "undefined_thunks": sorted(imported),
        "thunk_and_callback_relocations": relocs,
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
    errors = _CONFLICT.findall(compiled.stderr)
    wanted = Counter(dict.fromkeys(profile.conflicts, len(_FUNCTIONS)))
    if (
        compiled.returncode != int(bool(profile.conflicts))
        or compiled.stdout
        or obj.exists() == bool(profile.conflicts)
        or Counter(errors) != wanted
        or any(
            "error:" in line and _CONFLICT.search(line) is None for line in diagnostics
        )
        or any("warning:" in line for line in diagnostics)
    ):
        raise ValueError(f"{profile.name}: unexpected GCC outcome {compiled}")
    result: dict[str, Any] = {
        "compile": {"exit": compiled.returncode, "diagnostics": diagnostics},
        "object": None,
        "link": None,
        "library": None,
    }
    if compiled.returncode:
        return None, result
    result["object"] = _elf(obj, profile, swapped=swapped, linked=False)
    linked = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj.name, "-o", library.name],
        directory,
        check=False,
    )
    messages = link_diagnostic_lines(linked.stderr)
    missing = [symbol for line in messages for symbol in _UNDEFINED.findall(line)]
    if profile.undefined_thunks:
        valid = (
            linked.returncode == 1
            and not library.exists()
            and set(missing) == set(profile.undefined_thunks)
            and messages[-1] == "collect2: error: ld returned 1 exit status"
        )
    else:
        valid = not linked.returncode and library.exists() and not messages
    if linked.stdout or not valid:
        raise ValueError(f"{profile.name}: unexpected strict link outcome {linked}")
    result["link"] = {
        "exit": linked.returncode,
        "undefined_thunks": missing,
        "diagnostics": messages,
    }
    if linked.returncode:
        return None, result
    exports = dynamic_symbols(library, "--defined-only")
    if set(exports) != _EXPORTS:
        raise ValueError(f"{library}: unexpected public symbols {exports}")
    result["library"] = _elf(library, profile, swapped=swapped, linked=True)
    return library, result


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
        or len(fields) != 5
        or not all(field.isdecimal() for field in fields)
    ):
        raise ValueError(f"{library}: unexpected frozen client outcome {result}")
    value, *calls = map(int, fields)
    if (value, calls) != (score, [13, 18, 15, 9]):
        raise ValueError(f"{library}: unexpected call results {fields}")
    return {
        "score": value,
        "calls": dict(zip((*_CALLBACKS, "finish"), calls, strict=True)),
    }


def _prepare(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)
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
            baseline,
            "-o",
            client,
        ],
        work,
    )
    if (
        not (_EXPORTS - {"selected_operation"})
        <= dynamic_symbols(client, "--undefined-only").keys()
    ):
        raise ValueError(f"{client}: missing frozen provider imports")
    return client, {
        "sha256": _digest(client),
        "baseline": _exercise(client, baseline, 24),
    }


def _invalid_controls(work: Path, cc: str) -> dict[str, Any]:
    outcomes = {}
    for prefix in (INDIRECT, RETURN):
        flag = f"{prefix}invalid_mode"
        obj = work / "invalid.o"
        compiled = run(
            [*_command(work, cc, Profile((flag,))), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        expected = [
            f"{Path(cc).name}: error: unrecognized argument in option '{flag}'",
            f"{Path(cc).name}: note: valid arguments to '{prefix}' are: {' '.join(sorted(KINDS))}",
        ]
        if (
            compiled.returncode != 1
            or obj.exists()
            or compiled.stdout
            or compiled.stderr.splitlines() != expected
        ):
            raise ValueError(f"{flag}: unexpected invalid mode outcome {compiled}")
        outcomes[flag] = {"exit": compiled.returncode, "diagnostics": expected}
    return outcomes


def _observe(work: Path, cc: str, profile: Profile, client: Path) -> dict[str, Any]:
    settings = _query(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build(work, cc, profile, directory / "original", swapped=False)
    new, after = _build(work, cc, profile, directory / "swapped", swapped=True)
    if (old is None) != (new is None):
        raise ValueError(f"{profile.name}: asymmetric GCC provider outcome")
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
        "observation": {"compiler_settings": settings, **artifact},
        "artifact_observation": artifact,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(profile: Profile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    hardened = Profile((INDIRECT + "thunk", RETURN + "thunk", CS))
    return public_controls(
        work,
        (
            ("same_layout_with_hidden_thunks", library(Profile()), library(hardened)),
            (
                "reordered_layout_with_hidden_thunks",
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
