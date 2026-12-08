"""Verify GCC x86 code-model choices through relocations, ELF and frozen clients."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.model.compiler_code_models import CODE_MODELS, Profile, minimum_cover
from abiforge.model.compiler_multilib import MODES
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import (
    LIBRARY,
    SYMBOL,
    check_layout,
    execute_client,
    freeze_clients,
    inspect_provider,
    link_diagnostic_lines,
    prepare_fixture,
    shared_flags,
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.single_factors import run

_PROVIDER = """\
#include "packet.h"
int model_values[8] = {[2] = 5, [7] = 9};
int model_empty[8];
extern int model_helper(int);
int mode_score(const struct ModePacket *packet) {
    int i = packet->tag & 7;
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide
        + (packet->payload != 0) + model_values[i] + model_empty[i] + model_helper(i);
}
"""
_HELPER = "int model_helper(int value) { return 2 * value; }\n"
_EXPORTS = "{ global: mode_score; local: *; };\n"
_TEXT_RELOCATIONS = re.compile(
    r"^Relocation section '\.rela?\.text'[^\n]*\n(.*?)(?=^Relocation section |\Z)",
    re.MULTILINE | re.DOTALL,
)
_REFERENCES = re.compile(
    r"\b(R_[A-Z0-9_]+)\s+[\da-f]+\s+(model_(?:values|empty|helper))\b"
)
_ABSOLUTE_ERROR = (
    "provider.o: relocation R_X86_64_32S against symbol `model_values' can not be "
    "used when making a shared object; recompile with -fPIC",
    "failed to set dynamic section sizes: bad value",
    "collect2: error: ld returned 1 exit status",
)
_TEXTREL_WARNINGS = (
    "provider.o: warning: relocation against `model_values' in read-only section `.text'",
    "warning: creating DT_TEXTREL in a shared object",
)


def _compiler_flags(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        *profile.flags,
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/code-models",
    ]


def _observe_compiler(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    args = _compiler_flags(work, cc, profile)
    expected_query = {
        **{
            mode: "[enabled]" if mode == profile.machine else "[disabled]"
            for mode in MODES
        },
        "-mlarge-data-threshold=<number>": str(profile.threshold),
    }
    query = run(
        [*args, "-Q", "--help=target", "-c", "-", "-o", "/dev/null"],
        work,
        "",
        check=False,
    )
    settings = {
        fields[0]: fields[1]
        for line in query.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected_query
    }
    preprocessor = run([*args, "-dM", "-E", "-"], work, "", check=False)
    tracked = {f"__code_model_{name}__" for name in CODE_MODELS} | {
        "__PIC__",
        "__PIE__",
    }
    macros = {
        name: int(value)
        for name, value in re.findall(
            r"^#define (\w+) (\d+)$", preprocessor.stdout, re.MULTILINE
        )
        if name in tracked
    }
    errors = list(profile.compile_errors)
    expected_macros = {}
    if not errors:
        code = profile.codegen
        expected_macros[f"__code_model_{profile.model}__"] = 1
        if code.pic:
            expected_macros["__PIC__"] = code.pic
        if code.pie:
            expected_macros["__PIE__"] = code.pie
    if (
        settings != expected_query
        or macros != expected_macros
        or any(
            result.returncode != int(bool(errors))
            or result.stderr.splitlines() != errors
            for result in (query, preprocessor)
        )
    ):
        raise ValueError(
            f"{profile.name}: unexpected GCC query or macros {settings}, {macros}, {query.stderr!r}, {preprocessor.stderr!r}"
        )
    return {"target_settings": settings, "macros": macros}


def _data_sections(path: Path, profile: Profile) -> dict[str, str]:
    expected = {
        "model_values": ".ldata" if profile.large_data else ".data",
        "model_empty": ".lbss" if profile.large_data else ".bss",
    }
    sections = {}
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".symtab")
        if not isinstance(symbols, SymbolTableSection):
            raise ValueError(f"{path}: missing fixture symbols")
        for name in expected:
            matches = symbols.get_symbol_by_name(name)
            if not matches or len(matches) != 1:
                raise ValueError(f"{path}: expected one fixture symbol {name}")
            symbol = matches[0]
            index = symbol["st_shndx"]
            if symbol["st_size"] != 32 or not isinstance(index, int):
                raise ValueError(f"{path}: unexpected size or section index for {name}")
            section = elf.get_section(index)
            sections[name] = section.name
    if sections != expected:
        raise ValueError(
            f"{path}: data section placement {sections} disagrees with {expected}"
        )
    return sections


def _references(obj: Path, profile: Profile) -> dict[str, str]:
    decoded = run(["readelf", "-Wr", obj], obj.parent)
    text = _TEXT_RELOCATIONS.search(decoded.stdout)
    matches = _REFERENCES.findall(text[1]) if text else []
    references = {name: kind for kind, name in matches}
    if (
        decoded.stderr
        or len(matches) != 3
        or references != profile.text_reference_types
    ):
        raise ValueError(
            f"{obj}: unexpected text references {references}, {decoded.stderr!r}"
        )
    return references


def _textrel(path: Path, profile: Profile) -> bool:
    with path.open("rb") as stream:
        dynamic = ELFFile(stream).get_section_by_name(".dynamic")
        if not isinstance(dynamic, DynamicSection):
            raise ValueError(f"{path}: missing dynamic section")
        present = any(dynamic.iter_tags("DT_TEXTREL"))
    if present != profile.text_relocations:
        raise ValueError(f"{path}: unexpected DT_TEXTREL presence {present}")
    return present


def _build(
    work: Path,
    cc: str,
    profile: Profile,
    helper: Path,
    directory: Path,
    *,
    swapped: bool,
) -> tuple[Path | None, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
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
        check=False,
    )
    diagnostics = compiled.stderr.splitlines()
    errors = profile.compile_errors
    if (
        compiled.stdout
        or diagnostics != list(errors)
        or compiled.returncode != int(bool(errors))
        or obj.exists() != (not errors)
    ):
        raise ValueError(
            f"{profile.name}: unexpected compiler result {compiled.stderr}"
        )
    compile_result = {"exit": compiled.returncode, "diagnostics": diagnostics}
    if errors:
        return None, {
            "compile": compile_result,
            "object": None,
            "link": None,
            "library": None,
        }

    mode = MODES[profile.machine]
    object_observation = {
        **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
        "data_sections": _data_sections(obj, profile),
        "text_relocations": _references(obj, profile),
    }
    library = directory / LIBRARY
    linked = run(
        [
            cc,
            *shared_flags((profile.machine,)),
            "-Xlinker",
            "--version-script",
            "-Xlinker",
            work / "exports.map",
            obj.name,
            helper,
            "-o",
            library.name,
        ],
        directory,
        check=False,
    )
    messages = link_diagnostic_lines(linked.stderr)
    expected = (
        _ABSOLUTE_ERROR
        if profile.link_rejected
        else _TEXTREL_WARNINGS
        if profile.text_relocations
        else ()
    )
    if (
        linked.stdout
        or messages != list(expected)
        or linked.returncode != int(profile.link_rejected)
        or library.exists() == profile.link_rejected
    ):
        raise ValueError(f"{profile.name}: unexpected link result {linked.stderr}")
    link_result = {"exit": linked.returncode, "diagnostics": messages}
    if profile.link_rejected:
        return None, {
            "compile": compile_result,
            "object": object_observation,
            "link": link_result,
            "library": None,
        }
    if dynamic_symbols(library, "--defined-only").keys() != {SYMBOL}:
        raise ValueError(f"{library}: unexpected dynamic exports")
    return library, {
        "compile": compile_result,
        "object": object_observation,
        "link": link_result,
        "library": {
            **inspect_provider(library, mode, "ET_DYN", language="c", swapped=swapped),
            "data_sections": _data_sections(library, profile),
            "dt_textrel": _textrel(library, profile),
        },
    }


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    helper: Path,
    clients: dict[str, Path],
    controls: dict[str, Any],
) -> dict[str, Any]:
    compiler = _observe_compiler(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build(
        work, cc, profile, helper, directory / "original", swapped=False
    )
    new, after = _build(work, cc, profile, helper, directory / "swapped", swapped=True)
    artifacts: dict[str, Any] = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        baseline = controls[profile.machine]["baseline"]
        outcomes = {}
        for name, library, value in (("original", old, 33), ("swapped", new, 57)):
            actual = execute_client(clients[profile.machine], library.parent, value)
            expected = (
                {"status": "executed", "exit": value}
                if baseline["status"] == "executed"
                else baseline
            )
            if actual != expected:
                raise ValueError(
                    f"{profile.name}: client did not reproduce the runtime control"
                )
            outcomes[name] = actual
        artifacts["client"] = outcomes
        artifacts["checker"] = check_layout(old, new)
    return {
        "flags": profile.flags,
        "observation": {"compiler": compiler, **artifacts},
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
    def library(model: str, threshold: int, pic: str, side: str) -> Path:
        profile = Profile(
            "-m64",
            (f"-mcmodel={model}",),
            (f"-mlarge-data-threshold={threshold}",),
            (pic,),
        )
        return work / "profiles" / cover[profile].name / side / LIBRARY

    return public_controls(
        work,
        (
            (
                "medium_threshold_same_layout",
                library("medium", 31, "-fPIC", "original"),
                library("medium", 32, "-fPIC", "original"),
            ),
            (
                "large_pic_reordered_layout",
                library("large", 31, "-fPIC", "original"),
                library("large", 31, "-fPIC", "swapped"),
            ),
            (
                "medium_textrel_reordered_layout",
                library("medium", 31, "-fno-pic", "original"),
                library("medium", 31, "-fno-pic", "swapped"),
            ),
        ),
    )


def _prepare(work: Path, cc: str) -> dict[str, Path]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "helper.c").write_text(_HELPER)
    (work / "exports.map").write_text(_EXPORTS)
    helpers = {}
    for mode in MODES:
        helper = work / f"helper{mode}.o"
        run(
            [
                cc,
                mode,
                "-x",
                "c",
                "-std=c11",
                "-O2",
                "-fPIC",
                "-c",
                "helper.c",
                "-o",
                helper,
            ],
            work,
        )
        helpers[mode] = helper
    return helpers


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    helpers = _prepare(work, cc)
    frozen = work / "frozen"
    prepare_fixture(frozen)
    clients, controls = freeze_clients(frozen, cc)
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(
            work, cc, profile, helpers[profile.machine], clients, controls
        )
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
            "clients": controls,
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
