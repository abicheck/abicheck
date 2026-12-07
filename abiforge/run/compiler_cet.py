"""Verify native CET code and GNU BFD's GCC LTO agreement path."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.compiler_cet import (
    BRANCH,
    CF,
    CHECK,
    MANUAL,
    NONE,
    RETURN,
    SHADOW,
    UNSUPPORTED_NEGATIVE,
    LtoProfile,
    NativeProfile,
    cet_bits,
    lto_cover,
    native_cover,
)
from abiforge.model.compiler_multilib import MODES
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_lto import link_warnings, tool_commands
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

#ifndef LTO_WITNESS
#define IN __attribute__((cf_check))
#define OUT __attribute__((nocf_check))
#else
#define IN
#define OUT
#endif

int ordinary_entry(int value) { return value + 3; }
IN int opted_in_entry(int value) { return value + 5; }
OUT int opted_out_entry(int value) { return value + 7; }

unsigned long shadow_pointer(void) {
#ifdef __SHSTK__
    return __builtin_ia32_rdsspq();
#else
    return 0;
#endif
}

int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}

#ifndef LTO_WITNESS
int peer_entry(int value) { return value + 11; }
#endif
"""
_PEER = "int peer_entry(int value) { return value + 11; }\n"
_CLIENT = """\
#include <stdio.h>
#include "packet.h"
int ordinary_entry(int);
int opted_in_entry(int);
int opted_out_entry(int);
int peer_entry(int);

int main(void) {
    static const struct ModePacket packet = {2, 7, 11, 0};
    printf("%d %d %d %d %d\\n", mode_score(&packet), ordinary_entry(2),
        opted_in_entry(2), opted_out_entry(2), peer_entry(2));
    return 0;
}
"""
_FUNCTIONS = ("ordinary_entry", "opted_in_entry", "opted_out_entry", "peer_entry")
_EXPORTS = (*_FUNCTIONS, SYMBOL, "shadow_pointer")
_FEATURES = re.compile(r"Properties: x86 feature: ([A-Z0-9_, ]+)")
_ATTRIBUTE_WARNING = "'nocf_check' attribute ignored. Use '-fcf-protection' option to enable it [-Wattributes]"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _command(work: Path, cc: str, flags: tuple[str, ...]) -> list[str]:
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
        f"-fdebug-prefix-map={work}=/abiforge/cet",
        # Pin the implicit baseline without altering explicit LTO selectors.
        *(
            (NONE,)
            if not any(flag == CF or flag.startswith(CF + "=") for flag in flags)
            else ()
        ),
        *flags,
    ]


def _macros(work: Path, cc: str, flags: tuple[str, ...]) -> dict[str, str]:
    result = run([*_command(work, cc, flags), "-dM", "-E", "-"], work, "")
    macros = {}
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) == 3 and fields[1] in {"__CET__", "__SHSTK__"}:
            macros[fields[1]] = fields[2]
    if result.stderr:
        raise ValueError(
            f"{flags}: unexpected GCC preprocessor diagnostics {result.stderr}"
        )
    return macros


def _settings(work: Path, cc: str, profile: NativeProfile) -> dict[str, Any]:
    result = run(
        [
            *_command(work, cc, profile.flags),
            "-Q",
            "--help=target",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "int witness;\n",
    )
    expected = {
        flag: "[enabled]" if active else "[disabled]"
        for flag, active in ((MANUAL, profile.manual), (SHADOW, profile.shadow))
    }
    settings = {
        fields[0]: fields[1]
        for line in result.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    macros = _macros(work, cc, profile.flags)
    want_macros = {"__CET__": str(profile.bits)} if profile.bits else {}
    if profile.shadow:
        want_macros["__SHSTK__"] = "1"
    if settings != expected or macros != want_macros or result.stderr:
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {settings}, {macros}, {result.stderr}"
        )
    return {"target_options": settings, "macros": macros}


def _instructions(
    path: Path, bits: int, *, landing_pad_names: set[str], shadow: bool
) -> dict[str, Any]:
    native = run(["readelf", "-nW", path], path.parent)
    names = [
        name
        for line in native.stdout.splitlines()
        for m in _FEATURES.finditer(line)
        for name in m[1].strip().split(", ")
    ]
    expected = [name for mask, name in ((1, "IBT"), (2, "SHSTK")) if bits & mask]
    bodies = disassembled_functions(path, _EXPORTS)
    landing = sorted(name for name, body in bodies.items() if body[0] == "endbr64")
    reads_shadow = sum(line.startswith("rdsspq") for line in bodies["shadow_pointer"])
    if (
        native.stderr
        or names != expected
        or landing != sorted(landing_pad_names)
        or reads_shadow != int(shadow)
    ):
        raise ValueError(
            f"{path}: unexpected CET notes or instructions {names}, {landing}, {reads_shadow}"
        )
    return {
        "gnu_x86_features": names,
        "endbr64_entries": landing,
        "shadow_pointer_reads": reads_shadow,
    }


def _native_link(cc: str, obj: Path, library: Path) -> None:
    result = run(
        [cc, *shared_flags(("-m64",)), "-Wl,-z,defs", obj.name, "-o", library.name],
        obj.parent,
    )
    if result.stderr or result.stdout:
        raise ValueError(f"{library}: unexpected native link output {result}")


def _exports(library: Path) -> None:
    actual = dynamic_symbols(library, "--defined-only")
    if set(actual) != set(_EXPORTS):
        raise ValueError(f"{library}: unexpected exports {actual}")


def _build_native(
    work: Path, cc: str, profile: NativeProfile, directory: Path, *, swapped: bool
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj, library = directory / "provider.o", directory / LIBRARY
    built = run(
        [
            *_command(work, cc, profile.flags),
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    warnings = built.stderr.splitlines()
    has_branch = bool(profile.bits & 1)
    expected = [] if has_branch else [f"provider.c:13:1: warning: {_ATTRIBUTE_WARNING}"]
    if built.stdout or warnings != expected:
        raise ValueError(
            f"{profile.name}: unexpected native diagnostics {built.stderr!r}"
        )
    _native_link(cc, obj, library)
    _exports(library)
    expected_landing = set()
    if has_branch:
        expected_landing = (
            {"opted_in_entry"}
            if profile.manual
            else set(_EXPORTS) - {"opted_out_entry"}
        )
    result: dict[str, Any] = {}
    for label, path, kind in (
        ("object", obj, "ET_REL"),
        ("library", library, "ET_DYN"),
    ):
        result[label] = {
            **inspect_provider(
                path, MODES["-m64"], kind, language="c", swapped=swapped
            ),
            **_instructions(
                path,
                profile.bits,
                landing_pad_names=expected_landing,
                shadow=profile.shadow,
            ),
        }
    result["compiler_warnings"] = warnings
    return library, result


def _compile_lto(
    work: Path, cc: str, role: str, obj: Path, flags: tuple[str, ...], *, swapped: bool
) -> dict[str, Any]:
    result = run(
        [
            *_command(work, cc, flags),
            "-DLTO_WITNESS",
            "-flto",
            "-fno-fat-lto-objects",
            f"-frandom-seed={role}",
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            f"{role}.c",
            "-o",
            obj,
        ],
        work,
    )
    if result.stderr or result.stdout:
        raise ValueError(f"{obj}: unexpected LTO compile output {result}")
    with obj.open("rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name(".gnu.lto_.opts")
        text = elf.get_section_by_name(".text")
        if (
            section is None
            or text is None
            or text.data_size != 0
            or elf["e_type"] != "ET_REL"
        ):
            raise ValueError(f"{obj}: expected slim GCC LTO ELF")
        option_bytes = section.data()
        opts = shlex.split(option_bytes.rstrip(b"\0").decode())
        lto_sections = sorted(
            item.name
            for item in elf.iter_sections()
            if item.name.startswith(".gnu.lto_")
        )
    cet = tuple(flag for flag in opts if flag.startswith(CF + "="))
    expected = LtoProfile.serialized(flags)
    if cet != expected:
        raise ValueError(f"{obj}: serialized CET options {cet} differ from {expected}")
    macros = _macros(work, cc, flags)
    bits = cet_bits(flags)
    if macros != ({"__CET__": str(bits)} if bits else {}):
        raise ValueError(f"{obj}: unexpected CET macros {macros}")
    return {
        "serialized_options_sha256": hashlib.sha256(option_bytes).hexdigest(),
        "serialized_cet_options": cet,
        "lto_sections": lto_sections,
        "macros": macros,
    }


def _build_lto(
    work: Path, cc: str, profile: LtoProfile, directory: Path, *, swapped: bool
) -> tuple[Path | None, dict[str, Any], dict[str, Any]]:
    directory.mkdir(parents=True)
    first, second = directory / "provider.o", directory / "peer.o"
    library = directory / LIBRARY
    input_evidence: dict[str, Any] = {
        "first": _compile_lto(
            work, cc, "provider", first, profile.first, swapped=swapped
        ),
        "second": _compile_lto(work, cc, "peer", second, profile.second, swapped=False),
    }
    checked = [CHECK] if profile.checked else []
    built = run(
        [
            cc,
            *shared_flags(("-m64",)),
            "-v",
            "-fuse-linker-plugin",
            "-flto=1",
            "-O2",
            "-g",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={directory}=/abiforge/cet/link",
            "-frandom-seed=abiforge-cet-link",
            *checked,
            "-Wl,-z,defs",
            first.name,
            second.name,
            "-o",
            library.name,
        ],
        directory,
        check=False,
    )
    collected = next(
        (
            line.split("=", 1)[1]
            for line in built.stderr.splitlines()
            if line.startswith("COLLECT_GCC_OPTIONS=")
        ),
        "",
    )
    commands = tool_commands(built.stderr)
    collectors = commands.get("collect2", [])
    wrappers = commands.get("lto-wrapper", [])
    if (
        not collected
        or (CHECK in shlex.split(collected)) != profile.checked
        or len(collectors) != 1
        or "-plugin" not in collectors[0]
        or not wrappers
    ):
        raise ValueError(
            f"{profile.name}: missing BFD LTO phase evidence {built.stderr}"
        )
    input_evidence["link_check"] = CHECK in shlex.split(collected)
    input_evidence["linker_plugin_invoked"] = bool(wrappers)
    _, banners = link_warnings(built.stderr)
    input_evidence["toolchain_banner_warnings"] = banners
    diagnostics = [
        line
        for line in link_diagnostic_lines(built.stderr)
        if line not in banners
        and (
            "error:" in line or "warning:" in line or line == "compilation terminated."
        )
    ]
    artifact: dict[str, Any] = {
        "link": {"exit": built.returncode, "diagnostics": diagnostics},
        "library": None,
    }
    if (
        built.stdout
        or built.returncode != int(profile.rejects)
        or library.exists() == profile.rejects
    ):
        raise ValueError(f"{profile.name}: unexpected LTO link outcome {built}")
    if profile.mismatch is not None:
        left, right = profile.mismatch
        expected = [
            f"lto-wrapper: fatal error: option '{CF}' with mismatching values ({left}, {right})",
            "compilation terminated.",
            "error: lto-wrapper failed",
            "collect2: error: ld returned 1 exit status",
        ]
        if diagnostics != expected:
            raise ValueError(f"{profile.name}: unexpected LTO refusal {diagnostics}")
        return None, artifact, input_evidence
    if diagnostics:
        raise ValueError(
            f"{profile.name}: unexpected successful LTO diagnostics {diagnostics}"
        )
    _exports(library)
    first_bits, second_bits = cet_bits(profile.first), cet_bits(profile.second)
    artifact["library"] = {
        "sha256": _digest(library),
        **_instructions(
            library,
            first_bits & second_bits,
            landing_pad_names=set(_EXPORTS) if first_bits & 1 else set(),
            shadow=False,
        ),
    }
    return library, artifact, input_evidence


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
    if (value, calls) != (score, [5, 7, 9, 13]):
        raise ValueError(f"{library}: unexpected frozen-client values {fields}")
    return {"score": value, "calls": dict(zip(_FUNCTIONS, calls, strict=True))}


def _prepare(work: Path, cc: str) -> tuple[Path, dict[str, Any]]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "peer.c").write_text(_PEER)
    (work / "client.c").write_text(_CLIENT)
    baseline, _ = _build_native(
        work, cc, NativeProfile(), work / "baseline", swapped=False
    )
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
    if not {*_FUNCTIONS, SYMBOL} <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError(f"{client}: missing frozen fixture imports")
    return client, {
        "sha256": _digest(client),
        "baseline": _exercise(client, baseline, 24),
    }


def _invalid_controls(work: Path, cc: str) -> dict[str, Any]:
    invalid = {
        UNSUPPORTED_NEGATIVE: [
            f"{Path(cc).name}: error: unrecognized command-line option '{UNSUPPORTED_NEGATIVE}'; did you mean '{CF}'?"
        ],
        f"{CF}=invalid_mode": [
            f"{Path(cc).name}: error: unknown Control-Flow Protection Level 'invalid_mode'",
            f"{Path(cc).name}: note: valid arguments to '{CF}=' are: branch check full none return",
        ],
    }
    outcomes = {}
    for flag, diagnostics in invalid.items():
        obj = work / "invalid.o"
        built = run(
            [*_command(work, cc, (flag,)), "-c", "provider.c", "-o", obj],
            work,
            check=False,
        )
        if (
            built.returncode != 1
            or obj.exists()
            or built.stdout
            or built.stderr.splitlines() != diagnostics
        ):
            raise ValueError(f"{flag}: unexpected CET driver refusal {built}")
        outcomes[flag] = {"exit": built.returncode, "diagnostics": diagnostics}
    return outcomes


def _artifact(
    old: Path | None,
    new: Path | None,
    before: dict[str, Any],
    after: dict[str, Any],
    client: Path,
) -> dict[str, Any]:
    if (old is None) != (new is None):
        raise ValueError(
            "CET selection produced different outcomes for matched fixtures"
        )
    return {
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


def _observe_native(
    work: Path, cc: str, profile: NativeProfile, client: Path
) -> dict[str, Any]:
    settings = _settings(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build_native(
        work, cc, profile, directory / "original", swapped=False
    )
    new, after = _build_native(work, cc, profile, directory / "swapped", swapped=True)
    artifact = _artifact(old, new, before, after, client)
    return {
        "flags": profile.flags,
        "observation": {"compiler_settings": settings, **artifact},
        "artifact_observation": artifact,
    }


def _observe_lto(
    work: Path, cc: str, profile: LtoProfile, client: Path
) -> dict[str, Any]:
    directory = work / "profiles" / profile.name
    old, original, first = _build_lto(
        work, cc, profile, directory / "original", swapped=False
    )
    new, swapped, second = _build_lto(
        work, cc, profile, directory / "swapped", swapped=True
    )
    artifact = _artifact(old, new, original, swapped, client)
    return {
        "flags": (
            *profile.first,
            *profile.second,
            *((CHECK,) if profile.checked else ()),
        ),
        "input_object_sha256": {
            side: {
                role: _digest(directory / side / f"{role}.o")
                for role in ("provider", "peer")
            }
            for side in ("original", "swapped")
        },
        "observation": {
            "compiler_inputs": {"original": first, "swapped": second},
            **artifact,
        },
        "artifact_observation": artifact,
    }


def _native_public(
    work: Path, cover: dict[NativeProfile, NativeProfile]
) -> dict[str, Any]:
    def lib(profile: NativeProfile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    return public_controls(
        work,
        (
            (
                "same_layout_with_ibt",
                lib(NativeProfile()),
                lib(NativeProfile((BRANCH,))),
            ),
            (
                "reordered_ibt_layout",
                lib(NativeProfile((BRANCH,))),
                lib(NativeProfile((BRANCH,)), "swapped"),
            ),
        ),
    )


def _lto_public(work: Path, cover: dict[LtoProfile, LtoProfile]) -> dict[str, Any]:
    def lib(profile: LtoProfile, side: str = "original") -> Path:
        return work / "profiles" / cover[profile].name / side / LIBRARY

    matched = LtoProfile((BRANCH,), (BRANCH,), True)
    mixed = LtoProfile((BRANCH,), (RETURN,))
    return public_controls(
        work,
        (
            ("same_layout_with_checked_ibt", lib(mixed), lib(matched)),
            ("reordered_checked_ibt_layout", lib(matched), lib(matched, "swapped")),
        ),
    )


def _report(
    rows: dict[str, Any],
    joint: dict[Any, Any],
    artifacts: dict[Any, Any],
    controls: dict[str, Any],
    compiler: str,
    target: str,
    *,
    compact: bool,
    artifacts_only: bool,
) -> dict[str, Any]:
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
        "controls": controls,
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


def replay(
    work: Path,
    cc: str = "g++",
    *,
    lto: bool = False,
    compact: bool = False,
    artifacts_only: bool = False,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, baseline = _prepare(work, cc)
    mode = "artifacts" if artifacts_only else "compact" if compact else "reference"
    if lto:
        lto_joint, lto_artifacts = lto_cover(), lto_cover(artifacts_only=True)
        cover = lto_artifacts if artifacts_only else lto_joint
        lto_profiles = dict.fromkeys(cover.values()) if mode != "reference" else cover
        rows = {
            profile.name: _observe_lto(work, cc, profile, client)
            for profile in lto_profiles
        }
        lto_controls = {
            "client": baseline,
            "public_comparisons": _lto_public(work, lto_artifacts),
        }
        return _report(
            rows,
            lto_joint,
            lto_artifacts,
            lto_controls,
            compiler,
            target,
            compact=compact,
            artifacts_only=artifacts_only,
        )
    joint, artifacts = native_cover(), native_cover(artifacts_only=True)
    native = artifacts if artifacts_only else joint
    native_profiles = dict.fromkeys(native.values()) if mode != "reference" else native
    rows = {
        profile.name: _observe_native(work, cc, profile, client)
        for profile in native_profiles
    }
    controls = {
        "client": baseline,
        "invalid_options": _invalid_controls(work, cc),
        "public_comparisons": _native_public(work, artifacts),
    }
    return _report(
        rows,
        joint,
        artifacts,
        controls,
        compiler,
        target,
        compact=compact,
        artifacts_only=artifacts_only,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--lto", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp),
            args.cc,
            lto=args.lto,
            compact=args.compact,
            artifacts_only=args.artifacts,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
