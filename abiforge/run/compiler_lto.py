"""Replay GCC link-time optimization with native, slim and fat inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_lto import FAT, NO_FAT, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liblto_fixture.so"
_EXPORT = "dep_probe"
_INTERNAL = "_Z12internal_mixi"
_MPFR_BANNER = re.compile(
    r"warning: MPFR header version [0-9.]+ differs from library version [0-9.]+\."
)
_SOURCES = {
    "api": """\
__attribute__((visibility("hidden"))) int internal_mix(int);
extern "C" int dep_probe(int value) { return internal_mix(value) + 1; }
""",
    "impl": """\
__attribute__((visibility("hidden"))) int internal_mix(int value) { return value * 2 + 1; }
""",
}
_CLIENT = """\
extern "C" int dep_probe(int);
int main() { return dep_probe(21); }
"""


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _object(path: Path, profile: Profile) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        text = elf.get_section_by_name(".text")
        if text is None:
            raise ValueError(f"{path}: missing native .text section")
        text_size = text["sh_size"]
        sections = sorted(
            section.name
            for section in elf.iter_sections()
            if section.name.startswith(".gnu.lto_")
        )
        options = elf.get_section_by_name(".gnu.lto_.opts")
        recorded = shlex.split(
            options.data().rstrip(b"\0").decode() if options is not None else ""
        )
    fat_options = [flag for flag in recorded if flag in {FAT, NO_FAT}]
    expected_options = (
        [FAT]
        if profile.object_format == "fat"
        else [NO_FAT]
        if profile.explicit_slim
        else []
    )
    if (
        bool(sections) != (profile.object_format != "native")
        or (bool(text_size) != (profile.object_format != "slim"))
        or fat_options != expected_options
    ):
        raise ValueError(
            f"{profile.name}: unexpected object text/IR in {path}: "
            f"{text_size}, {sections}, {fat_options}"
        )
    return {
        "sha256": _digest(path),
        "text_size": text_size,
        "lto_sections": sections,
        "recorded_fat_options": fat_options,
    }


def compile_translation_unit(
    cc: str, unit: str, source: str, obj: Path, flags: tuple[str, ...]
) -> None:
    # GCC serializes the source directory into LTO IR. Hold it and the
    # logical filenames fixed so independent builds can compare raw bytes.
    proc = run(
        [
            cc,
            "-O2",
            "-fPIC",
            f"-frandom-seed={unit}",
            *flags,
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            obj,
        ],
        Path("/"),
        f'#line 1 "{unit}.cpp"\n{source}',
    )
    if proc.stdout or proc.stderr:
        raise ValueError(f"{obj}: unexpected compile diagnostics {proc}")


def _compile(
    work: Path, cc: str, profile: Profile
) -> tuple[tuple[Path, ...], dict[str, Any]]:
    work.mkdir(parents=True)
    paths = []
    observations = {}
    for unit, source in _SOURCES.items():
        obj = work / f"{unit}.o"
        compile_translation_unit(cc, unit, source, obj, profile.compile_argv)
        paths.append(obj)
        observations[unit] = _object(obj, profile)
    return tuple(paths), observations


def tool_commands(stderr: str) -> dict[str, list[list[str]]]:
    commands: dict[str, list[list[str]]] = {}
    for line in stderr.splitlines():
        words = line.split()
        if words and words[0].startswith("/"):
            commands.setdefault(Path(words[0]).name, []).append(words[1:])
    return commands


def link_warnings(stderr: str) -> tuple[list[str], list[str]]:
    warnings = []
    banners = []
    for line in stderr.splitlines():
        if _MPFR_BANNER.fullmatch(line):
            banners.append(line)
        elif "warning:" in line or "error:" in line:
            warnings.append(line)
    return warnings, banners


def _tool_trace(stderr: str, profile: Profile) -> dict[str, Any]:
    commands = tool_commands(stderr)
    collectors = commands.get("collect2", [])
    if len(collectors) != 1:
        raise ValueError(f"{profile.name}: expected one collect2 invocation: {stderr}")
    (collect,) = collectors
    plugin = "-plugin" in collect
    wrappers = commands.get("lto-wrapper", [])
    resolution = any(
        arg.startswith("-fresolution=") for argv in wrappers for arg in argv
    )
    lto_commands = commands.get("lto1", [])
    wpa = [arg for argv in lto_commands for arg in argv if arg.startswith("-fwpa")]
    ltrans = sum("-fltrans" in argv for argv in lto_commands)
    expected_wpa = [profile.wpa_option] if profile.wpa_option else []
    if (
        plugin != profile.plugin_loaded
        or bool(wrappers) != bool(expected_wpa)
        or resolution != (profile.link_route == "plugin")
        or wpa != expected_wpa
        or ltrans != int(bool(expected_wpa))
    ):
        raise ValueError(
            f"{profile.name}: unexpected LTO tool trace "
            f"{plugin=}, {resolution=}, {wpa=}, {ltrans=}"
        )
    return {
        "plugin_loaded": plugin,
        "wrapper_executed": bool(wrappers),
        "plugin_resolution_file": resolution,
        "wpa_options": wpa,
        "ltrans_invocations": ltrans,
    }


def _link(
    directory: Path, cc: str, objects: tuple[Path, ...], profile: Profile
) -> tuple[Path | None, dict[str, Any]]:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            "-v",
            "-O2",
            "-shared",
            *profile.link_argv,
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            f"-Wl,--require-defined,{_EXPORT}",
            *objects,
            "-o",
            library,
        ],
        directory,
        check=False,
    )
    trace = _tool_trace(proc.stderr, profile)
    rejected = profile.link_route == "rejected"
    if proc.stdout or proc.returncode != int(rejected) or library.is_file() == rejected:
        raise ValueError(f"{profile.name}: unexpected link result {proc}")
    if rejected:
        if (
            any(
                f"{obj}: plugin needed to handle lto object" not in proc.stderr
                for obj in objects
            )
            or f"required symbol \u0060{_EXPORT}' not defined" not in proc.stderr
        ):
            raise ValueError(f"{profile.name}: unexpected link diagnostics {proc}")
        return None, {
            "exit": proc.returncode,
            "trace": trace,
            "diagnostics": [
                "plugin needed to handle lto object",
                f"required symbol {_EXPORT} not defined",
            ],
        }
    warnings, banners = link_warnings(proc.stderr)
    exports = dynamic_symbols(library, "--defined-only")
    symbols = run(["nm", "--defined-only", "--format=posix", library], directory)
    has_internal = any(
        line.startswith(f"{_INTERNAL} ") for line in symbols.stdout.splitlines()
    )
    if (
        warnings
        or exports.keys() != {_EXPORT}
        or exports[_EXPORT][0] != "T"
        or (has_internal != (profile.link_route == "native"))
    ):
        raise ValueError(
            f"{profile.name}: unexpected exports, local symbol or warnings {exports}, {has_internal}, {warnings}"
        )
    return library, {
        "exit": proc.returncode,
        "trace": trace,
        "toolchain_banner_warnings": banners,
        "sha256": _digest(library),
        "exports": sorted(exports),
        "internal_mix_symbol": has_internal,
    }


def _freeze(work: Path, cc: str) -> tuple[Path, AbiSnapshot, int]:
    default = Profile((), (), (), ())
    objects, _ = _compile(work / "baseline-objects", cc, default)
    library, _ = _link(work / "baseline", cc, objects, default)
    assert library is not None
    client_source = work / "client.cpp"
    client_source.write_text(_CLIENT)
    client = work / "client"
    run([cc, client_source, library, "-o", client], work)
    if _EXPORT not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client is missing its original import")
    control = run_exit_client(client, library.parent, 44)
    return client, binary_snapshot(library, "old"), control


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = _freeze(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    object_sets: dict[tuple[str, ...], tuple[tuple[Path, ...], dict[str, Any]]] = {}
    rows = {}
    for profile in selected if compact else cover:
        if profile.compile_argv not in object_sets:
            object_sets[profile.compile_argv] = _compile(
                work / "objects" / str(len(object_sets)), cc, profile
            )
        paths, compiled = object_sets[profile.compile_argv]
        library, linked = _link(work / "links" / profile.name, cc, paths, profile)
        if library is not None:
            verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
            if verdict.verdict != "NO_CHANGE" or verdict.findings:
                raise ValueError(f"{profile.name}: unexpected ABI result {verdict}")
            linked.update(
                client_exit=run_exit_client(client, library.parent, 44),
                checker_verdict=verdict.verdict,
                checker_findings=[],
            )
        rows[profile.name] = {
            "flags": profile.flags,
            "compile_argv": profile.compile_argv,
            "link_argv": profile.link_argv,
            "observation": {"compiled": compiled, "linked": linked},
        }
    for profile in selected if compact else cover:
        rep = cover[profile].name
        if rows[profile.name]["observation"] != rows[rep]["observation"]:
            raise ValueError(f"{profile.name}: LTO observation differs from {rep}")
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError("two LTO representatives produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "control_client_exit": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(selected),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
