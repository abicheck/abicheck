"""Validate GCC LTO storage and partitioning across their bounded domains."""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import subprocess
import tempfile
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_lto_parameters import (
    COMPRESSION,
    PARTITION,
    PARTITIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lto import (
    compile_translation_unit,
    link_warnings,
    tool_commands,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "liblto_partitions.so"
_EXPORTS = {"dep_probe", "peer_api", "peer_right", "peer_third"}
_SOURCES = {
    "api": """\
__attribute__((visibility("hidden"))) int right(int);
__attribute__((visibility("hidden"))) int third(int);
extern "C" int dep_probe(int x) { return right(x) + third(x); }
extern "C" int peer_api(int x) { return right(x + 6); }
""",
    "right": """\
__attribute__((visibility("hidden"), noinline)) int right(int x) { return (x + 12) * 2; }
extern "C" int peer_right(int x) { return right(x - 1); }
""",
    "third": """\
__attribute__((visibility("hidden"), noinline)) int third(int x) { return (x + 6) * 3; }
extern "C" int peer_third(int x) { return third(x + 8); }
""",
}
_CLIENT = """\
extern "C" {
int dep_probe(int);
int peer_api(int);
int peer_right(int);
int peer_third(int);
}
int main() {
    if (peer_api(1) != 38 || peer_right(1) != 24 || peer_third(1) != 45)
        return 99;
    return dep_probe(1);
}
"""
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def _hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _inspect(obj: Path, decoder: str, profile: Profile) -> dict[str, Any]:
    stored = {}
    decoded = {}
    compressed = []
    with obj.open("rb") as stream:
        elf = ELFFile(stream)
        options = elf.get_section_by_name(".gnu.lto_.opts")
        if options is None:
            raise ValueError(f"{obj}: missing serialized LTO options")
        argv = shlex.split(options.data().rstrip(b"\0").decode())
        levels = tuple(arg for arg in argv if arg.startswith(COMPRESSION))
        if levels != profile.compile_argv:
            raise ValueError(f"{obj}: expected {profile.compile_argv}, got {levels}")
        for section in elf.iter_sections():
            name = section.name
            if not name.startswith(".gnu.lto_") or name == options.name:
                continue
            payload = section.data()
            stored[name] = {"size": len(payload), "sha256": _hash(payload)}
            if payload.startswith(_ZSTD_MAGIC):
                compressed.append(name)
                payload = subprocess.run(
                    [decoder, "-qdc"],
                    input=payload,
                    capture_output=True,
                    check=True,
                    timeout=60,
                ).stdout
            decoded[name] = _hash(payload)
    if not compressed:
        raise ValueError(f"{obj}: expected Zstandard-compressed LTO sections")
    return {
        "sha256": _hash(obj.read_bytes()),
        "recorded_compression": levels,
        "sections": stored,
        "compressed_sections": sorted(compressed),
        "decoded_sections": decoded,
    }


def _compile(directory: Path, cc: str, flags: tuple[str, ...]) -> tuple[Path, ...]:
    directory.mkdir(parents=True)
    objects = []
    for unit, source in _SOURCES.items():
        obj = directory / f"{unit}.o"
        compile_translation_unit(cc, unit, source, obj, flags)
        objects.append(obj)
    return tuple(objects)


def _link_args(
    cc: str, library: Path, objects: tuple[Path, ...], flags: tuple[str, ...]
) -> list[str | Path]:
    return [
        cc,
        "-O2",
        "-shared",
        *flags,
        "-Wl,--build-id=none",
        f"-Wl,-soname,{_LIBRARY}",
        *objects,
        "-o",
        library,
    ]


def _trace(
    stderr: str, profile: Profile
) -> tuple[dict[str, Any], list[tuple[str, ...]]]:
    commands = tool_commands(stderr)
    collectors = commands.get("collect2", [])
    wrappers = commands.get("lto-wrapper", [])
    phases = commands.get("lto1", [])
    wpa = sum("-fwpa" in argv for argv in phases)
    ltrans = sum("-fltrans" in argv for argv in phases)
    monolithic = sum("-fwpa" not in argv and "-fltrans" not in argv for argv in phases)
    forwarded = [
        tuple(arg for arg in argv if arg.startswith(PARTITION)) for argv in phases
    ]
    expected_ltrans = profile.ltrans_invocations
    expected_phases = (
        int(bool(expected_ltrans)),
        expected_ltrans,
        int(not expected_ltrans),
    )
    if (
        len(collectors) != 1
        or "-plugin" not in collectors[0]
        or not any(arg.startswith("-fresolution=") for argv in wrappers for arg in argv)
        or (wpa, ltrans, monolithic) != expected_phases
        or any(flags != profile.link_argv for flags in forwarded)
    ):
        raise ValueError(f"{profile.name}: unexpected LTO trace {stderr}")
    warnings, banners = link_warnings(stderr)
    expected_warnings = (
        [f"lto-wrapper: warning: using serial compilation of {ltrans} LTRANS jobs"]
        if ltrans > 1
        else []
    )
    if warnings != expected_warnings:
        raise ValueError(f"{profile.name}: unexpected LTO diagnostics {warnings}")
    return {
        "wpa_invocations": wpa,
        "ltrans_invocations": ltrans,
        "monolithic_invocations": monolithic,
        "diagnostics": warnings,
        "toolchain_banner_warnings": banners,
    }, forwarded


def _exports(library: Path) -> list[str]:
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != _EXPORTS or any(
        fields[0] != "T" for fields in exports.values()
    ):
        raise ValueError(f"{library}: unexpected exports {exports}")
    return sorted(exports)


def _freeze(work: Path, cc: str) -> tuple[Path, AbiSnapshot, int]:
    objects = _compile(work / "baseline", cc, ("-fno-lto",))
    library = work / "baseline" / _LIBRARY
    run(_link_args(cc, library, objects, ("-fno-lto",)), work)
    _exports(library)
    client = work / "client"
    run([cc, "-x", "c++", "-", "-x", "none", library, "-o", client], work, _CLIENT)
    if not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client is missing expected dynamic imports")
    return (
        client,
        binary_snapshot(library, "old"),
        run_exit_client(client, library.parent, 47),
    )


def _rejections(work: Path, cc: str, objects: tuple[Path, ...]) -> list[dict[str, Any]]:
    output = work / "invalid.o"
    controls = []
    for level, message in (
        (-1, "should be a non-negative integer"),
        (20, "is not between 0 and 19"),
    ):
        flags = (f"{COMPRESSION}{level}",)
        proc = run(
            [cc, "-flto", *flags, "-x", "c++", "-c", "-", "-o", output],
            work,
            "int sample() { return 1; }",
            check=False,
        )
        if proc.returncode == 0 or output.exists() or message not in proc.stderr:
            raise ValueError(f"{flags}: expected range diagnostic, got {proc}")
        controls.append(
            {"flags": flags, "exit": proc.returncode, "stderr": proc.stderr}
        )
    output = work / "invalid.so"
    invalid, valid = f"{PARTITION}unknown", f"{PARTITION}one"
    choices = " ".join(sorted(PARTITIONS))
    for options in ((invalid,), (invalid, valid), (valid, invalid)):
        proc = run(
            _link_args(cc, output, objects, ("-v", "-flto", *options)),
            work,
            check=False,
        )
        if (
            proc.returncode == 0
            or output.exists()
            or "unknown LTO partitioning model 'unknown'" not in proc.stderr
            or f"valid arguments to '{PARTITION}' are: {choices}" not in proc.stderr
            or "collect2" in tool_commands(proc.stderr)
        ):
            raise ValueError(
                f"{options}: expected partition diagnostic before link, got {proc}"
            )
        controls.append(
            {"flags": options, "exit": proc.returncode, "stderr": proc.stderr}
        )
    return controls


def _decoded(observation: dict[str, Any]) -> dict[str, Any]:
    return {
        "objects": {
            unit: obj["decoded_sections"]
            for unit, obj in observation["objects"].items()
        },
        "linked": observation["linked"],
    }


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, decoded: bool
) -> None:
    observed = {
        name: _decoded(row["observation"]) if decoded else row["observation"]
        for name, row in rows.items()
    }
    for case, rep in cover.items():
        if case.name in observed and observed[case.name] != observed[rep.name]:
            raise ValueError(f"{case.name}: observation differs from {rep.name}")
    rep_names = {rep.name for rep in cover.values()}
    if len({json.dumps(observed[name], sort_keys=True) for name in rep_names}) != len(
        rep_names
    ):
        raise ValueError("two representatives produce equal observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, decoded: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    decoder = which("zstd")
    if decoder is None:
        raise ValueError("this campaign requires zstd to decode GCC LTO sections")
    work = work.resolve()
    client, previous, control = _freeze(work, cc)
    exact_cover = minimum_cover()
    decoded_cover = minimum_cover(decoded=True)
    cover = decoded_cover if decoded else exact_cover
    selected = tuple(dict.fromkeys(cover.values()))
    objects: dict[int | None, tuple[tuple[Path, ...], dict[str, Any]]] = {}
    rows = {}
    for profile in selected if compact or decoded else cover:
        if profile.level not in objects:
            paths = _compile(
                work / "objects" / str(profile.level),
                cc,
                ("-flto", *profile.compile_argv),
            )
            objects[profile.level] = (
                paths,
                {obj.stem: _inspect(obj, decoder, profile) for obj in paths},
            )
        paths, inspected = objects[profile.level]
        directory = work / "links" / profile.name
        directory.mkdir(parents=True)
        library = directory / _LIBRARY
        proc = run(
            _link_args(cc, library, paths, ("-v", "-flto", *profile.link_argv)),
            directory,
        )
        trace, forwarded = _trace(proc.stderr, profile)
        exports = _exports(library)
        value = run_exit_client(client, directory, 47)
        verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
        if verdict.verdict != "NO_CHANGE" or verdict.findings:
            raise ValueError(f"{profile.name}: unexpected ABI result {verdict}")
        rows[profile.name] = {
            "flags": profile.flags,
            "compile_argv": profile.compile_argv,
            "link_argv": profile.link_argv,
            "forwarded_partitions": forwarded,
            "observation": {
                "objects": inspected,
                "linked": {
                    "sha256": _hash(library.read_bytes()),
                    "exports": exports,
                    "client_exit": value,
                    "checker_verdict": verdict.verdict,
                    **trace,
                },
            },
        }
    if not decoded:
        _check_cover(rows, exact_cover, decoded=False)
    _check_cover(rows, decoded_cover, decoded=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "decoded" if decoded else "compact" if compact else "reference",
        "control_client_exit": control,
        "rejections": _rejections(work, cc, objects[None][0]),
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                case.name: rep.name for case, rep in exact_cover.items()
            },
            "minimum_replacements": len(set(exact_cover.values())),
            "decoded_profile_to_representative": {
                case.name: rep.name for case, rep in decoded_cover.items()
            },
            "minimum_decoded_replacements": len(set(decoded_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact", action="store_true")
    mode.add_argument("--decoded", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact, decoded=args.decoded)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
