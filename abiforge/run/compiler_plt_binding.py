"""Prove GCC PLT call generation and GNU linker binding-policy precedence."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import StringTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_plt_binding import Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client, symbol_relocations
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_HELPER = "libbinding_helper.so"
_LIBRARY = "libbinding_probe.so"
_IMPORT = "binding_helper"
_EXPORT = "binding_probe"
_DF_BIND_NOW = 0x8
_DF_1_NOW = 0x1
_SOURCE = """extern "C" int binding_helper();
extern "C" int binding_probe() { return binding_helper() + DELTA; }
"""
_CLIENT = 'extern "C" int binding_probe();\nint main() { return binding_probe(); }\n'


def _object(
    directory: Path, cc: str, profile: Profile, delta: int
) -> tuple[Path, list[str]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-fPIC",
            *profile.compile_flags,
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            obj,
        ],
        directory,
        _SOURCE.replace("DELTA", str(delta)),
    )
    with obj.open("rb") as stream:
        elf = ELFFile(stream)
        relocations = symbol_relocations(elf, _IMPORT)
        if elf["e_type"] != "ET_REL":
            raise ValueError(f"{obj}: expected a relocatable ELF")
    expected = ["R_X86_64_PLT32" if profile.uses_plt else "R_X86_64_GOTPCRELX"]
    if relocations != expected:
        raise ValueError(
            f"{profile.name}: expected object relocation {expected}, got {relocations}"
        )
    return obj, relocations


def _link(directory: Path, cc: str, obj: Path, helper: Path, profile: Profile) -> Path:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            "-shared",
            "-s",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "-Wl,-z,defs",
            "-Wl,-z,relro",
            *profile.link_argv,
            obj,
            f"-L{helper}",
            f"-l:{_HELPER}",
            "-o",
            library,
        ],
        directory,
    )
    if proc.stderr or proc.stdout:
        raise ValueError(f"{library}: unexpected link diagnostics: {proc}")
    return library


def _elf(path: Path, profile: Profile) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        dynamic = elf.get_section_by_name(".dynamic")
        if elf["e_type"] != "ET_DYN" or not isinstance(dynamic, DynamicSection):
            raise ValueError(f"{path}: expected a shared ELF with dynamic tags")
        relocs = symbol_relocations(elf, _IMPORT)
        relro = any(s["p_type"] == "PT_GNU_RELRO" for s in elf.iter_segments())
        strings = elf.get_section(dynamic["sh_link"])
        if not isinstance(strings, StringTableSection):
            raise ValueError(f"{path}: expected the dynamic string table")
        needed = [
            strings.get_string(tag["d_val"]) for tag in dynamic.iter_tags("DT_NEEDED")
        ]
        flags = [tag["d_val"] for tag in dynamic.iter_tags("DT_FLAGS")]
        flags_1 = [tag["d_val"] for tag in dynamic.iter_tags("DT_FLAGS_1")]
        now_tag = any(dynamic.iter_tags("DT_BIND_NOW"))
        now_flags = any(flag & _DF_BIND_NOW for flag in flags)
        now_flags_1 = any(flag & _DF_1_NOW for flag in flags_1)
    expect_relocs = ["R_X86_64_JUMP_SLOT" if profile.uses_plt else "R_X86_64_GLOB_DAT"]
    if (
        not relro
        or _HELPER not in needed
        or relocs != expect_relocs
        or (now_tag or now_flags or now_flags_1) != profile.binds_now
    ):
        raise ValueError(
            f"{profile.name}: unexpected loader data {relocs}, {needed}, "
            f"RELRO={relro}, binding tags={(now_tag, now_flags, now_flags_1)}"
        )
    return {
        "import_relocations": relocs,
        "needed": needed,
        "relro_segment": relro,
        "bind_now": now_tag or now_flags or now_flags_1,
        "bind_now_tags": [
            tag
            for tag, present in (
                ("DT_BIND_NOW", now_tag),
                ("DF_BIND_NOW", now_flags),
                ("DF_1_NOW", now_flags_1),
            )
            if present
        ],
    }


def _freeze(
    work: Path, cc: str, helper: Path
) -> tuple[Path, dict[str, AbiSnapshot], dict[str, int]]:
    obj, _ = _object(work / "baseline-object", cc, Profile((), ()), 1)
    baselines = {
        mode: _link(
            work / f"baseline-{mode}", cc, obj, helper, Profile((), (f"wl-{mode}",))
        )
        for mode in ("now", "lazy")
    }
    old = baselines["now"]
    client = work / "client"
    run(
        [
            cc,
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            old,
            "-Xlinker",
            "-rpath-link",
            "-Xlinker",
            helper,
            "-o",
            client,
        ],
        work,
        _CLIENT,
    )
    if _EXPORT not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client is missing its original provider import")
    return (
        client,
        {mode: binary_snapshot(library, "old") for mode, library in baselines.items()},
        {
            mode: run_exit_client(
                client, library.parent, 42, dependency_directories=(helper,)
            )
            for mode, library in baselines.items()
        },
    )


def _observe(
    library: Path,
    helper: Path,
    client: Path,
    before: dict[str, AbiSnapshot],
    profile: Profile,
) -> dict[str, Any]:
    observed = _elf(library, profile)
    if dynamic_symbols(library, "--defined-only").keys() != {_EXPORT}:
        raise ValueError(f"{library}: unexpected exported surface")
    after = binary_snapshot(library, "new")
    checks = {}
    for mode, baseline in before.items():
        judgement = CHECKER.judge(baseline, after)
        findings = [(f.kind, f.symbol, f.impact) for f in judgement.findings]
        weakened = mode == "now" and not profile.binds_now
        expected = (
            [("RELRO_WEAKENED", "GNU_RELRO", "COMPATIBLE_WITH_RISK")]
            if weakened
            else []
        )
        verdict = "COMPATIBLE_WITH_RISK" if weakened else "NO_CHANGE"
        if findings != expected or judgement.verdict != verdict:
            raise ValueError(
                f"{profile.name} from {mode}: unexpected checker result {judgement}"
            )
        checks[mode] = {"verdict": judgement.verdict, "findings": findings}
    return {
        **observed,
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "exports": [_EXPORT],
        "client_exit": run_exit_client(
            client, library.parent, 43, dependency_directories=(helper,)
        ),
        "checker": checks,
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    helper = work / "helper"
    helper.mkdir(parents=True)
    run(
        [
            cc,
            "-shared",
            "-fPIC",
            f"-Wl,-soname,{_HELPER}",
            "-x",
            "c++",
            "-",
            "-o",
            _HELPER,
        ],
        helper,
        'extern "C" int binding_helper() { return 41; }\n',
    )
    client, before, controls = _freeze(work, cc, helper)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    objects: dict[tuple[str, ...], tuple[Path, dict[str, Any]]] = {}
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        flags = profile.compile_flags
        if flags not in objects:
            obj, relocations = _object(
                work / "objects" / ("+".join(flags) or "default"), cc, profile, 2
            )
            objects[flags] = (
                obj,
                {
                    "import_relocations": relocations,
                    "sha256": hashlib.sha256(obj.read_bytes()).hexdigest(),
                },
            )
        obj, compiled = objects[flags]
        library = _link(work / profile.name, cc, obj, helper, profile)
        rows[profile.name] = {
            "flags": profile.flags,
            "compile_argv": flags,
            "link_argv": profile.link_argv,
            "observation": {
                "compiled": compiled,
                "linked": _observe(library, helper, client, before, profile),
            },
        }
    for profile in selected if compact else cover:
        rep = cover[profile].name
        if rows[profile.name]["observation"] != rows[rep]["observation"]:
            raise ValueError(
                f"{profile.name}: object or linked observation differs from {rep}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two PLT/binding representatives produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "controls": controls,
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
