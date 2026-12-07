"""Verify GCC x86-64 argument placement, register saves and stack probes."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_call_frames import PUSH, XLOGUES, Profile, minimum_cover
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
from abiforge.run.compiler_stack_options import disassembled_functions
from abiforge.run.single_factors import run

_PROVIDER = """\
#include "packet.h"
extern int outgoing(int, int, int, int, int, int, int, int, int);
extern int sysv_helper(int);
int call_frame(int seed) {
    int first = outgoing(1, 2, 3, 4, 5, 6, seed, 8, 9);
    return outgoing(9, 8, 7, 6, 5, 4, first, 2, 1) + first;
}
__attribute__((ms_abi)) int ms_bridge(int seed) {
    return sysv_helper(seed) + 1;
}
int leaf_frame(unsigned seed) {
    volatile unsigned char buffer[80];
    unsigned i = seed & 63;
    buffer[i] = (unsigned char)seed;
    return buffer[i] + 9;
}
int stack_pages(unsigned seed) {
    volatile unsigned char page[16384];
    unsigned i = seed & 16383;
    page[i] = (unsigned char)seed;
    return page[i];
}
int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CALLEE = """\
int outgoing(int a, int b, int c, int d, int e, int f, int g, int h, int i) {
    return a + b + c + d + e + f + 2 * g + 3 * h + 4 * i;
}
"""
_SYSV_HELPER = """\
.text
.globl sysv_helper
.hidden sysv_helper
.type sysv_helper, @function
sysv_helper:
    leal 1(%rdi,%rdi,4), %eax
    xorl %edi, %edi
    xorl %esi, %esi
    pxor %xmm6, %xmm6
    pxor %xmm15, %xmm15
    ret
.size sysv_helper, .-sysv_helper
.section .note.GNU-stack,"",@progbits
"""
_CLIENT_BRIDGE = """\
.text
.globl bridge_probe
.type bridge_probe, @function
bridge_probe:
    subq $40, %rsp
    movl %edi, %ecx
    movl $55, %edi
    movl $77, %esi
    pcmpeqd %xmm6, %xmm6
    movl $23456, %eax
    movd %eax, %xmm15
    pshufd $0, %xmm15, %xmm15
    call ms_bridge@PLT
    addq $40, %rsp
    cmpl $55, %edi
    jne .Lfailed
    cmpl $77, %esi
    jne .Lfailed
    pmovmskb %xmm6, %edx
    cmpl $65535, %edx
    jne .Lfailed
    movl $23456, %edx
    movd %edx, %xmm0
    pshufd $0, %xmm0, %xmm0
    pcmpeqd %xmm15, %xmm0
    pmovmskb %xmm0, %edx
    cmpl $65535, %edx
    jne .Lfailed
    ret
.Lfailed:
    movl $-1, %eax
    ret
.size bridge_probe, .-bridge_probe
.section .note.GNU-stack,"",@progbits
"""
_CLIENT = """\
#include <stdio.h>
#include "packet.h"
int call_frame(int seed);
int bridge_probe(int seed);
int leaf_frame(unsigned seed);
int stack_pages(unsigned seed);
int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d %d %d %d\\n", mode_score(&packet), call_frame(7),
        bridge_probe(7), leaf_frame(7), stack_pages(7));
    return 0;
}
"""
_FUNCTIONS = ("call_frame", "ms_bridge", "leaf_frame", "stack_pages")
_PROBE_WARNING = (
    "cc1: warning: stack probing requires '-maccumulate-outgoing-args' for correctness"
)
_PROBE_IMPORT = "___chkstk_ms"
_PROBE_REFERENCE = re.compile(
    r"/abiforge/call-frame/provider\.c:\d+:\(\.text\+0x[0-9a-f]+\): "
    r"undefined reference to `___chkstk_ms'"
)
_PUSH = re.compile(r"^push\s+(\S+)$")
_PRESERVED = frozenset(("%rbp", "%rbx", "%r12", "%r13", "%r14", "%r15"))
_ARGUMENT_STORE = re.compile(r"^mov[lq]?\s+[^,]+,(?:0x[0-9a-f]+)?\(%rsp\)$")
_SET_FRAME = re.compile(r"^mov\s+%rsp,%rbp$")


def _compiler_flags(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        "-m64",
        "-fno-stack-protector",
        "-fno-stack-clash-protection",
        *profile.flags,
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/call-frame",
    ]


def _warnings(profile: Profile) -> list[str]:
    return [_PROBE_WARNING] if profile.probe_warning else []


def _observe_compiler(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    query = run(
        [
            *_compiler_flags(work, cc, profile),
            "-Q",
            "--help=target",
            "--help=optimizers",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "",
    )
    expected = {
        flag: "[enabled]" if value else "[disabled]"
        for flag, value in profile.compiler_settings.items()
    }
    settings = {
        fields[0]: fields[1]
        for line in query.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    warnings = query.stderr.splitlines()
    if settings != expected or warnings != _warnings(profile):
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {settings}, {warnings}"
        )
    return {"settings": settings, "warnings": warnings}


def _xlogues(profile: Profile) -> tuple[str, ...]:
    if not profile.uses_xlogues:
        return ()
    frame = "" if profile.omits_general_frame else "f"
    return f"__sse_resms64{frame}x_12", f"__sse_savms64{frame}_12"


def _helper_symbols(path: Path, selection: str) -> set[str]:
    symbols = run(["nm", selection, path], path.parent)
    if symbols.stderr:
        raise ValueError(f"{path}: unexpected nm diagnostics {symbols.stderr}")
    return {
        fields[-1]
        for line in symbols.stdout.splitlines()
        if (fields := line.split())
        and (fields[-1].startswith("__sse_") or fields[-1] == _PROBE_IMPORT)
    }


def _frame_evidence(path: Path, profile: Profile) -> dict[str, Any]:
    bodies = disassembled_functions(path, _FUNCTIONS)
    outgoing = bodies["call_frame"]
    pushes = sum(
        (match := _PUSH.match(line)) is not None and match[1] not in _PRESERVED
        for line in outgoing
    )
    stores = sum(bool(_ARGUMENT_STORE.match(line)) for line in outgoing)
    uses_frame = {
        name: any(_SET_FRAME.match(line) for line in bodies[name])
        for name in ("call_frame", "leaf_frame")
    }
    inline_saves = tuple(
        register
        for register in ("%xmm6", "%xmm15")
        if sum(register in line for line in bodies["ms_bridge"]) >= 2
    )
    pushes_arguments = profile.pushes_arguments and not profile.accumulates_arguments
    if (
        (pushes, stores) != ((6, 0) if pushes_arguments else (0, 6))
        or uses_frame["call_frame"] == profile.omits_general_frame
        or uses_frame["leaf_frame"]
        == (profile.omits_general_frame or profile.omits_leaf_frame_only)
        or inline_saves != (() if profile.uses_xlogues else ("%xmm6", "%xmm15"))
    ):
        raise ValueError(
            f"{path}: unexpected call frame {pushes=}, {stores=}, {uses_frame=}, {inline_saves=}"
        )
    return {
        "outgoing_argument_pushes": pushes,
        "outgoing_argument_stores": stores,
        "frame_pointers": uses_frame,
        "inline_bridge_saves": inline_saves,
    }


def _matches_link_diagnostics(messages: list[str], profile: Profile) -> bool:
    if not profile.probes_stack:
        return not messages
    functions = ("call_frame", "ms_bridge", "stack_pages")
    return (
        len(messages) == 7
        and messages[-1] == "collect2: error: ld returned 1 exit status"
        and all(
            messages[index * 2] == f"provider.o: in function `{name}':"
            and _PROBE_REFERENCE.fullmatch(messages[index * 2 + 1])
            for index, name in enumerate(functions)
        )
    )


def _build(
    work: Path,
    cc: str,
    profile: Profile,
    helpers: tuple[Path, Path],
    directory: Path,
    *,
    swapped: bool,
) -> tuple[Path | None, dict[str, Any], list[str]]:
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
    warnings = compiled.stderr.splitlines()
    if compiled.stdout or warnings != _warnings(profile):
        raise ValueError(f"{profile.name}: unexpected compiler warnings {warnings}")
    undefined = _helper_symbols(obj, "--undefined-only")
    expected = set(_xlogues(profile))
    if profile.probes_stack:
        expected.add(_PROBE_IMPORT)
    if undefined != expected:
        raise ValueError(f"{obj}: unexpected helper imports {sorted(undefined)}")
    mode = MODES["-m64"]
    object_observation = {
        **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
        **_frame_evidence(obj, profile),
        "undefined_helpers": sorted(undefined),
    }
    linked = run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-Wl,-z,defs",
            "-Xlinker",
            "--version-script",
            "-Xlinker",
            work / "exports.map",
            obj.name,
            *helpers,
            "-lgcc",
            "-o",
            library.name,
        ],
        directory,
        check=False,
    )
    messages = link_diagnostic_lines(linked.stderr)
    if (
        linked.stdout
        or linked.returncode != int(profile.probes_stack)
        or not _matches_link_diagnostics(messages, profile)
        or library.exists() == profile.probes_stack
    ):
        raise ValueError(f"{profile.name}: unexpected link diagnostics {linked.stderr}")
    link = {"exit": linked.returncode, "diagnostics": messages}
    if profile.probes_stack:
        return (
            None,
            {"object": object_observation, "link": link, "library": None},
            warnings,
        )

    definitions = _helper_symbols(library, "--defined-only")
    if (
        dynamic_symbols(library, "--defined-only").keys() != {SYMBOL, *_FUNCTIONS}
        or not expected <= definitions
        or bool(definitions) != profile.uses_xlogues
    ):
        raise ValueError(f"{library}: unexpected fixture exports or helper definitions")
    return (
        library,
        {
            "object": object_observation,
            "link": link,
            "library": {
                **inspect_provider(
                    library, mode, "ET_DYN", language="c", swapped=swapped
                ),
                **_frame_evidence(library, profile),
                "linked_helpers": sorted(definitions),
            },
        },
        warnings,
    )


def _exercise(client: Path, library: Path, score: int) -> dict[str, int]:
    result = subprocess.run(
        [client],
        cwd=library.parent,
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(library.parent)},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    expected = (score, 334, 37, 16, 7)
    observed = result.stdout.split()
    if result.returncode or result.stderr or observed != list(map(str, expected)):
        raise ValueError(f"{library}: unexpected frozen client result {result}")
    return dict(
        zip(
            ("score", "stack_arguments", "bridge_registers", "leaf", "large_frame"),
            map(int, observed),
        )
    )


def _prepare(work: Path, cc: str) -> tuple[tuple[Path, Path], Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "callee.c").write_text(_CALLEE)
    (work / "bridge.S").write_text(_SYSV_HELPER)
    (work / "client.c").write_text(_CLIENT)
    (work / "client_bridge.S").write_text(_CLIENT_BRIDGE)
    (work / "exports.map").write_text(
        "{ global: " + "; ".join((SYMBOL, *_FUNCTIONS)) + "; local: *; };\n"
    )
    callee, bridge = work / "callee.o", work / "bridge.o"
    run(
        [
            cc,
            "-m64",
            "-fPIC",
            "-x",
            "c",
            "-std=c11",
            "-O2",
            "-c",
            "callee.c",
            "-o",
            callee,
        ],
        work,
    )
    run([cc, "-m64", "-c", "bridge.S", "-o", bridge], work)
    helpers = (callee, bridge)
    baseline, _, _ = _build(
        work, cc, Profile(), helpers, work / "baseline", swapped=False
    )
    if baseline is None:
        raise ValueError("the original client provider failed to link")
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
            "client_bridge.S",
            baseline,
            "-o",
            client,
        ],
        work,
    )
    if not {SYMBOL, *_FUNCTIONS} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing fixture imports")
    return (
        helpers,
        client,
        {
            "sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
            "baseline": _exercise(client, baseline, 24),
        },
    )


def _observe(
    work: Path, cc: str, profile: Profile, helpers: tuple[Path, Path], client: Path
) -> dict[str, Any]:
    compiler = _observe_compiler(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before, old_warnings = _build(
        work, cc, profile, helpers, directory / "original", swapped=False
    )
    new, after, new_warnings = _build(
        work, cc, profile, helpers, directory / "swapped", swapped=True
    )
    artifacts: dict[str, Any] = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        artifacts["client"] = {
            "original": _exercise(client, old, 24),
            "swapped": _exercise(client, new, 34),
        }
        artifacts["checker"] = check_layout(old, new)
    return {
        "flags": profile.flags,
        "observation": {
            "compiler": compiler,
            "compiler_warnings": {"original": old_warnings, "swapped": new_warnings},
            **artifacts,
        },
        "artifact_observation": artifacts,
    }


def _check_cover(rows: dict[str, Any], cover: dict[Profile, Profile], key: str) -> None:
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

    default = Profile()
    stores = Profile(push=(PUSH[1],))
    helpers = Profile(xlogues=(XLOGUES[0],))
    return public_controls(
        work,
        (
            (
                "outgoing_stores_same_layout",
                library(default, "original"),
                library(stores, "original"),
            ),
            (
                "bridge_helpers_same_layout",
                library(default, "original"),
                library(helpers, "original"),
            ),
            (
                "bridge_helpers_reordered_layout",
                library(helpers, "original"),
                library(helpers, "swapped"),
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    helpers, client, control = _prepare(work, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(work, cc, profile, helpers, client)
        for profile in profiles
    }
    if not artifacts_only:
        _check_cover(rows, joint, "observation")
    _check_cover(rows, artifacts, "artifact_observation")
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
