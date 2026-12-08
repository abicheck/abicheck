"""Check GCC's DWARF sidecars and compressed ELF against a frozen client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import shutil
import struct
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER, REFUSED, try_profile_snapshot
from abiforge.model.compiler_split_dwarf import Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libsplit_fixture.so"
_MEMBERS = ("left", "right")
_EXPORTS = {f"read_{member}" for member in _MEMBERS}
_HEADER = """\
struct SplitPacket {
#ifdef REORDER_FIELDS
    int right_sentinel;
    int left_sentinel;
#else
    int left_sentinel;
    int right_sentinel;
#endif
};
extern "C" int read_left(const SplitPacket*);
extern "C" int read_right(const SplitPacket*);
"""
_CLIENT = """\
#include "packet.hpp"
int main() {
    const SplitPacket packet{11, 29};
    const int left = read_left(&packet), right = read_right(&packet);
    if (left == 11 && right == 29) return 61;
    if (left == 29 && right == 11) return 62;
    return 99;
}
"""
_DWO_ID = re.compile(r"(?:DW_AT_GNU_dwo_id|DWO ID)\s*:\s*(0x[\da-f]+)")
_DWO_NAME = re.compile(r"DW_AT_(?:GNU_)?dwo_name\s*:[^\n]*\b((?:left|right)\.dwo)")
_MEMBER = re.compile(
    r"\(DW_TAG_member\)\n(.*?)(?=^\s*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)
_COMPRESS_FLAG = "--compress-debug-sections="


def _compiler_route(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    result = run(
        [
            cc,
            "-###",
            "-g2",
            *profile.flags,
            "-fPIC",
            "-shared",
            "left.cpp",
            "-o",
            "preview.so",
        ],
        work,
    )
    routes = {}
    dwo_steps: list[str] = []
    for line in result.stderr.splitlines():
        if not line.startswith(" "):
            continue
        argv = shlex.split(line)
        if not argv:
            continue
        tool = Path(argv[0]).name
        if tool in {"as", "collect2"}:
            routes[tool] = tuple(
                arg.removeprefix(_COMPRESS_FLAG)
                for arg in argv[1:]
                if arg.startswith(_COMPRESS_FLAG)
            )
        elif tool == "objcopy":
            dwo_steps.extend(
                arg for arg in argv[1:] if arg in {"--extract-dwo", "--strip-dwo"}
            )
    expected = {stage: profile.compression_route for stage in ("as", "collect2")}
    if routes != expected or dwo_steps != (
        ["--extract-dwo", "--strip-dwo"] if profile.split else []
    ):
        raise ValueError(f"{profile.name}: unexpected GCC route {routes}, {dwo_steps}")
    return {"compression": routes, "split_steps": dwo_steps}


def _dwo_strings(elf: ELFFile, version: int) -> list[str]:
    offsets = elf.get_section_by_name(".debug_str_offsets.dwo")
    strings = elf.get_section_by_name(".debug_str.dwo")
    if offsets is None or strings is None:
        raise ValueError("missing split DWARF string tables")
    data = offsets.data()
    if version == 5:
        unit_length, table_version, padding = struct.unpack_from("<IHH", data)
        if unit_length != len(data) - 4 or table_version != version or padding:
            raise ValueError("unexpected DWARF 5 string offset table header")
        data = data[8:]
    text = strings.data()
    return [
        text[offset : text.index(b"\0", offset)].decode("ascii")
        for (offset,) in struct.iter_unpack("<I", data)
    ]


def _field_offsets(dump: str, indexed_strings: list[str]) -> dict[str, int]:
    fields: dict[str, int] = {}
    for block in _MEMBER.findall(dump):
        name = re.search(r"DW_AT_name\s*:\s*([^\n]+)", block)
        location = re.search(
            r"DW_AT_data_member_location\s*:\s*(\d+)\s*$", block, re.MULTILINE
        )
        if name is None or location is None:
            raise ValueError(f"invalid member in GNU readelf output: {block}")
        index = re.search(r"indexed string:\s*(0x[\da-f]+|\d+)", name[1])
        field = (
            indexed_strings[int(index[1], 0)]
            if index
            else name[1].rsplit(":", 1)[-1].strip()
        )
        offset = int(location[1])
        if fields.setdefault(field, offset) != offset:
            raise ValueError(f"inconsistent offsets for {field}")
    return fields


def _decompressed_dwo_strings(path: Path, version: int) -> list[str]:
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        inflated = Path(tmp) / path.name
        run(["objcopy", "--decompress-debug-sections", path, inflated], path.parent)
        with inflated.open("rb") as stream:
            return _dwo_strings(ELFFile(stream), version)


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    payload = path.read_bytes()
    is_dwo = path.suffix == ".dwo"
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {}
        for section in elf.iter_sections():
            if not section.name.startswith((".debug_", ".zdebug_")):
                continue
            codec = None
            if section["sh_flags"] & SH_FLAGS.SHF_COMPRESSED:
                (header,) = struct.unpack_from("<I", payload, section["sh_offset"])
                codec = {1: "zlib", 2: "zstd"}[header]
            if section.name.startswith(".zdebug_"):
                codec = "legacy-zlib"
            if codec is not None and codec != profile.effective_compression:
                raise ValueError(f"{path}: unexpected {codec} in {section.name}")
            sections[section.name] = {"bytes": section["sh_size"], "codec": codec}
    mandatory = ".debug_info.dwo" if is_dwo else ".debug_info"
    if mandatory not in sections:
        raise ValueError(f"{path}: missing {mandatory}")

    result = run(["readelf", "-wN", "--debug-dump=info", path.name], path.parent)
    dump = result.stdout
    versions = re.findall(r"^\s+Version:\s+(\d+)", dump, re.MULTILINE)
    unit_count = 2 if path.suffix == ".so" else 1
    if versions != [str(profile.version)] * unit_count:
        raise ValueError(f"{path}: unexpected debug unit versions {versions}")
    ids = _DWO_ID.findall(dump)
    names = _DWO_NAME.findall(dump)
    skeleton = profile.split and not is_dwo
    fields = _field_offsets(
        dump, _decompressed_dwo_strings(path, profile.version) if is_dwo else []
    )
    expected_fields = {
        "left_sentinel": 4 if swapped else 0,
        "right_sentinel": 0 if swapped else 4,
    }
    if (
        len(ids) != (unit_count if profile.split else 0)
        or len(names) != (unit_count if skeleton else 0)
        or fields != ({} if skeleton else expected_fields)
    ):
        raise ValueError(
            f"{path}: unexpected DWO names {names}, IDs {ids}, or fields {fields}"
        )
    return {
        "sha256": hashlib.sha256(payload).hexdigest(),
        "sections": sections,
        "version": profile.version,
        "sidecar_names": names,
        "unit_ids": ids,
        "fields": fields,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    for source in ("packet.hpp", "left.cpp", "right.cpp"):
        shutil.copyfile(work / source, directory / source)
    objects = {}
    for unit in _MEMBERS:
        obj = directory / f"{unit}.o"
        result = run(
            [
                cc,
                "-std=c++17",
                "-O0",
                "-g2",
                "-gno-record-gcc-switches",
                *profile.flags,
                f"-fdebug-prefix-map={directory}=.",
                "-fPIC",
                *(["-DREORDER_FIELDS"] if swapped else []),
                "-c",
                f"{unit}.cpp",
                "-o",
                obj.name,
            ],
            directory,
        )
        if result.stdout or result.stderr:
            raise ValueError(f"{obj}: unexpected compiler diagnostics {result}")
        objects[unit] = _inspect(obj, profile, swapped=swapped)
    lib = directory / _LIBRARY
    result = run(
        [
            cc,
            "-shared",
            *profile.compression_flags,
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "left.o",
            "right.o",
            "-o",
            lib.name,
        ],
        directory,
    )
    if (
        result.stdout
        or result.stderr
        or dynamic_symbols(lib, "--defined-only").keys() != _EXPORTS
    ):
        raise ValueError(f"{lib}: unexpected link response {result}")
    sidecars = {
        path.name: _inspect(path, profile, swapped=swapped)
        for path in sorted(directory.glob("*.dwo"))
    }
    linked = _inspect(lib, profile, swapped=swapped)
    expected_sidecars = {f"{unit}.dwo" for unit in _MEMBERS} if profile.split else set()
    if (
        sidecars.keys() != expected_sidecars
        or set(linked["sidecar_names"]) != expected_sidecars
    ):
        raise ValueError(f"{lib}: unexpected sidecar inventory {sidecars.keys()}")
    for unit in _MEMBERS:
        if profile.split:
            name = f"{unit}.dwo"
            if objects[unit]["sidecar_names"] != [name] or (
                objects[unit]["unit_ids"] != sidecars[name]["unit_ids"]
            ):
                raise ValueError(f"{lib}: inconsistent sidecar reference for {unit}")
    if {
        name: [ident]
        for name, ident in zip(linked["sidecar_names"], linked["unit_ids"], strict=True)
    } != {name: obs["unit_ids"] for name, obs in sidecars.items()}:
        raise ValueError(f"{lib}: linked skeleton references do not match the sidecars")
    if profile.effective_compression != "none" and not any(
        section["codec"] for section in linked["sections"].values()
    ):
        raise ValueError(
            f"{lib}: GCC requested compression but no debug section was compressed"
        )
    return lib, {"objects": objects, "sidecars": sidecars, "linked": linked}


def _compare(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    observations = {
        version: try_profile_snapshot(
            library,
            [],
            version=version,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
        for version, library in (("old", old), ("new", new))
    }
    old_snapshot, old_error = observations["old"]
    new_snapshot, new_error = observations["new"]
    offset_findings = [
        ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
        ("TYPE_FIELD_OFFSET_CHANGED", "SplitPacket", "BREAKING"),
        ("TYPE_FIELD_OFFSET_CHANGED", "SplitPacket", "BREAKING"),
    ]
    expected = ("NO_CHANGE", []) if profile.split else ("BREAKING", offset_findings)
    if old_snapshot is None or new_snapshot is None:
        if profile.effective_compression != "zstd" or not all(
            error and "Unknown compression type: 0x2" in error
            for error in (old_error, new_error)
        ):
            raise ValueError(
                f"{profile.name}: unexpected extraction errors {old_error}, {new_error}"
            )
        inflated: list[AbiSnapshot] = []
        for library in (old, new):
            with tempfile.TemporaryDirectory(dir=library.parent) as work:
                directory = Path(work)
                copy = directory / library.name
                run(
                    ["objcopy", "--decompress-debug-sections", library, copy], directory
                )
                for sidecar in library.parent.glob("*.dwo"):
                    shutil.copyfile(sidecar, directory / sidecar.name)
                inflated.append(binary_snapshot(copy, "old" if not inflated else "new"))
        result = CHECKER.judge(inflated[0], inflated[1])
        observed = REFUSED
    else:
        result = CHECKER.judge(old_snapshot, new_snapshot)
        observed = result.verdict
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    if (result.verdict, findings) != expected:
        raise ValueError(f"{profile.name}: unexpected checker judgment {result}")
    if observed == REFUSED:
        return {
            "verdict": REFUSED,
            "reason": "Unknown compression type: 0x2",
            "after_decompression": {"verdict": result.verdict, "findings": findings},
        }
    return {"verdict": observed, "findings": findings}


def _without_sidecar(library: Path) -> Path:
    omitted = library.parent / "without_sidecars"
    omitted.mkdir()
    copy = omitted / library.name
    shutil.copyfile(library, copy)
    return copy


def _readelf_links(library: Path) -> set[str]:
    result = run(["readelf", "-wK", "--debug-dump=links", library.name], library.parent)
    return set(
        re.findall(r"Found separate debug object file:\s*(?:\./)?(\S+)", result.stdout)
    )


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, artifacts_only: bool
) -> None:
    key = "artifact_observation" if artifacts_only else "observation"
    for profile, rep in cover.items():
        if profile.name in rows and rows[profile.name][key] != rows[rep.name][key]:
            raise ValueError(f"{profile.name}: observation differs from {rep.name}")
    representatives = {rep.name for rep in cover.values()}
    observations = {
        json.dumps(rows[name][key], sort_keys=True) for name in representatives
    }
    if len(observations) != len(representatives):
        raise ValueError("two compact profiles have identical observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "client.cpp").write_text(_CLIENT)
    for unit in _MEMBERS:
        (work / f"{unit}.cpp").write_text(
            f'#include "packet.hpp"\nextern "C" int read_{unit}(const SplitPacket* packet) {{\n'
            f"    return packet->{unit}_sentinel;\n}}\n"
        )
    baseline, _ = _build(work, work / "baseline", cc, Profile(4, (), ()))
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client must import both accessors")
    control = run_exit_client(client, baseline.parent, 61)

    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        compiler_route = _compiler_route(work, cc, profile)
        directory = work / "profiles" / profile.name
        original, old_elf = _build(work, directory / "original", cc, profile)
        swapped, new_elf = _build(
            work, directory / "swapped", cc, profile, swapped=True
        )
        checker = _compare(original, swapped, profile)
        client_results = {
            "original": run_exit_client(client, original.parent, 61),
            "swapped": run_exit_client(client, swapped.parent, 62),
        }
        linkage = {}
        if profile.split:
            absent = _without_sidecar(swapped)
            if _readelf_links(swapped) != set(new_elf["sidecars"]) or _readelf_links(
                absent
            ):
                raise ValueError(f"{profile.name}: unexpected GNU readelf resolution")
            if run_exit_client(client, absent.parent, 62) != client_results["swapped"]:
                raise ValueError(
                    f"{profile.name}: removing the sidecars changed client behavior"
                )
            linkage = {
                "present": sorted(new_elf["sidecars"]),
                "omitted": [],
                "checker_with_replacement_sidecars_omitted": _compare(
                    original, absent, profile
                ),
            }
        observation = {
            "original": old_elf,
            "swapped": new_elf,
            "client": client_results,
            "checker": checker,
            "sidecar_linkage": linkage,
        }
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {"compiler_route": compiler_route, **observation},
            "artifact_observation": observation,
        }

    if not artifacts_only:
        _check_cover(rows, joint, artifacts_only=False)
    _check_cover(rows, artifacts, artifacts_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {"original_client": control},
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
