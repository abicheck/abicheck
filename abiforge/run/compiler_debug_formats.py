"""Verify alternate GCC debug formats against ELF, clients and AbiCheck."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shlex
import struct
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_debug_formats import (
    BTF,
    CTF_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_RECORD = "FormatPacket"
_FUNCTION = "score"
_LIBRARY = "libdebug_formats_fixture.so"
_VIRTUAL_SOURCE = "/abiforge/debug-formats/provider.c"
_CTF_NOTE = "cc1plus: note: CTF debug info requested, but not supported for 'GNU C++17' frontend"
_HEADER = """\
struct FormatPacket {
#ifdef REORDER_FIELDS
    int right;
    int left;
#else
    int left;
    int right;
#endif
};
#ifdef __cplusplus
extern "C"
#endif
int score(const struct FormatPacket *);
"""
_PROVIDER = """\
#include "packet.h"
int score(const struct FormatPacket *p) {
    return 3 * p->left + p->right;
}
"""
_CLIENT = """\
#include "packet.h"
int main(void) {
    const struct FormatPacket value = {4, 7};
    return score(&value);
}
"""
_CTF_RECORD = re.compile(
    r"^[ \t]+0x[0-9a-f]+: \(kind 6\) struct FormatPacket \(size 0x8\)[^\n]*"
    r"((?:\n[ \t]+\[0x[0-9a-f]+\][^\n]*)*)",
    re.MULTILINE,
)
_CTF_MEMBER = re.compile(r"\[(0x[0-9a-f]+)\] (left|right):")
_BTF_HEADER = struct.Struct("<HBBIIIII")
_BTF_WORDS = struct.Struct("<III")


def _btf_offsets(data: bytes) -> dict[str, int]:
    """Locate the fixture's BTF struct via its name, size and two member names."""
    magic, version, flags, header, types, type_size, strings, string_size = (
        _BTF_HEADER.unpack_from(data)
    )
    names = data[header + strings : header + strings + string_size]
    start, stop = header + types, header + types + type_size
    if (
        (magic, version, flags) != (0xEB9F, 1, 0)
        or not _BTF_HEADER.size <= start < stop <= header + strings
        or len(names) != string_size
    ):
        raise ValueError("unexpected BTF header")
    record_name = names.index(b"\0FormatPacket\0") + 1
    candidates = {}
    for offset in range(start, stop - 3 * _BTF_WORDS.size + 1, 4):
        # BTF_KIND_STRUCT is four. The low 16 bits store the member count.
        if _BTF_WORDS.unpack_from(data, offset) != (record_name, (4 << 24) | 2, 8):
            continue
        for index in (1, 2):
            name_offset, _, bit_offset = _BTF_WORDS.unpack_from(
                data, offset + index * _BTF_WORDS.size
            )
            name = names[name_offset:].partition(b"\0")[0].decode("ascii")
            candidates[name] = bit_offset
        return candidates
    raise ValueError("BTF lacks the two-member fixture record")


def _ctf_evidence(path: Path) -> tuple[str, dict[str, int]]:
    decoded = run(
        [
            "readelf",
            "--ctf=.ctf",
            "--ctf-symbols=.symtab",
            "--ctf-strings=.strtab",
            path,
        ],
        path.parent,
    )
    magic = re.search(
        r"^\s+Magic number: (0x[0-9a-f]+)\s*$", decoded.stdout, re.MULTILINE
    )
    if (
        decoded.stderr
        or magic is None
        or magic[1] != "0xdff2"
        or _VIRTUAL_SOURCE not in decoded.stdout
    ):
        raise ValueError(
            f"{path}: unexpected GNU CTF header or diagnostics: {decoded.stderr}"
        )
    record = _CTF_RECORD.search(decoded.stdout)
    members = _CTF_MEMBER.findall(record[1]) if record else []
    return magic[1], {name: int(offset, 16) for offset, name in members}


def _inspect_elf(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    expected = {"left": 32 if swapped else 0, "right": 0 if swapped else 32}
    dwarf_mode = profile.dwarf_mode
    alternate = profile.alternate_format
    btf: dict[str, int] = {}
    ctf: dict[str, int] = {}
    dwarf_offsets: dict[str, int] = {}
    magic = None
    dwarf_version = None
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {section.name for section in elf.iter_sections()}
        ctf_section = ".ctf" in sections
        btf_section = elf.get_section_by_name(".BTF")
        debug_info = elf.has_dwarf_info(strict=True)
        if (
            ctf_section != (alternate == "ctf")
            or (btf_section is not None) != (alternate == "btf")
            or debug_info != (dwarf_mode is not None)
            or sections & {".debug$S", ".debug$T", ".debug$P"}
        ):
            raise ValueError(f"{path}: unexpected debug section presence")
        if btf_section is not None:
            btf = _btf_offsets(btf_section.data())
        if ctf_section:
            magic, ctf = _ctf_evidence(path)
        if debug_info:
            cus = list(elf.get_dwarf_info().iter_CUs())
            if len(cus) != 1 or ".debug_line" not in sections:
                raise ValueError(
                    f"{path}: expected one compilation unit with a line table"
                )
            dwarf_version = cus[0]["version"]
            for die in cus[0].iter_DIEs():
                name = die.attributes.get("DW_AT_name")
                if (
                    die.tag == "DW_TAG_structure_type"
                    and name
                    and name.value == _RECORD.encode()
                ):
                    dwarf_offsets = {
                        member.attributes["DW_AT_name"].value.decode(): (
                            8 * member.attributes["DW_AT_data_member_location"].value
                        )
                        for member in die.iter_children()
                    }
    if (
        btf != (expected if alternate == "btf" else {})
        or ctf != (expected if alternate == "ctf" and dwarf_mode != "line-only" else {})
        or dwarf_offsets != (expected if dwarf_mode == "full" else {})
        or dwarf_version != (profile.compiler_dwarf_version if dwarf_mode else None)
    ):
        raise ValueError(
            f"{path}: unexpected field offsets or DWARF version: {btf}, {ctf}, {dwarf_offsets}, {dwarf_version}"
        )
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "debug_sections": sorted(
            name
            for name in sections
            if name.startswith(".debug_") or name in {".ctf", ".BTF"}
        ),
        "ctf_magic": magic,
        "ctf_offsets_bits": ctf,
        "btf_offsets_bits": btf,
        "dwarf_offsets_bits": dwarf_offsets,
        "dwarf_version": dwarf_version,
    }


def _prepare(work: Path, cc: str) -> dict[tuple[str, bool], Path]:
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.h").write_text(_HEADER)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)
    inputs = {}
    for language in ("c", "c++"):
        profile = Profile(language, ())
        for swapped in (False, True):
            preprocessed = run(
                [
                    cc,
                    "-x",
                    language,
                    f"-std={profile.dialect}",
                    "-nostdinc",
                    *(["-DREORDER_FIELDS"] if swapped else []),
                    "-E",
                    "provider.c",
                ],
                work,
            )
            source = work / f"{language}-{int(swapped)}.preprocessed"
            # GCC's CTF producer ignores -fdebug-prefix-map for its unit name.
            # Give every independent compile the same virtual main filename.
            source.write_text(
                re.sub(
                    r'^(# \d+ )"provider\.c"',
                    rf'\1"{_VIRTUAL_SOURCE}"',
                    preprocessed.stdout,
                    flags=re.MULTILINE,
                )
            )
            inputs[language, swapped] = source
    return inputs


def _command(work: Path, cc: str, profile: Profile) -> list[str]:
    input_format = "cpp-output" if profile.language == "c" else "c++-cpp-output"
    return [
        cc,
        "-x",
        input_format,
        f"-std={profile.dialect}",
        "-O2",
        "-fPIC",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/debug-formats",
        *profile.flags,
    ]


def _conflict_message(cc: str, conflict: str) -> str:
    return f"{Path(cc).name}: error: debug format '{conflict}' conflicts with prior selection"


def _observe_driver(
    work: Path, cc: str, profile: Profile, source: Path
) -> dict[str, Any]:
    trace = run(
        [*_command(work, cc, profile), "-###", "-c", source, "-o", "/dev/null"],
        work,
        check=False,
    )
    phases = [
        Path(shlex.split(line)[0]).name
        for line in trace.stderr.splitlines()
        if line.startswith(" ") and line.strip()
    ]
    frontends = [phase for phase in phases if phase in {"cc1", "cc1plus"}]
    queried = run(
        [
            cc,
            "-x",
            profile.language,
            f"-std={profile.dialect}",
            *profile.flags,
            "-Q",
            "--help=common",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "\n",
        check=False,
    )
    expected = {
        CTF_OPTIONS[0]: "",
        BTF: "",
        "-gcodeview": "",
        "-gdwarf-": str(profile.compiler_dwarf_version),
    }
    reported = {
        fields[0]: " ".join(fields[1:])
        for line in queried.stdout.splitlines()
        if (fields := line.split()) and fields[0] in expected
    }
    if profile.conflict:
        expected_error = _conflict_message(cc, profile.conflict)
        if (
            frontends
            or reported
            or expected_error not in trace.stderr.splitlines()
            or queried.returncode != 1
            or queried.stderr.splitlines() != [expected_error]
        ):
            raise ValueError(
                f"{profile.name}: driver did not reject the conflicting selection"
            )
        return {"frontend": None, "reported_settings": {}}
    if (
        trace.returncode
        or frontends != [profile.frontend]
        or queried.returncode
        or reported != expected
        or queried.stderr
    ):
        raise ValueError(
            f"{profile.name}: unexpected frontend, settings or diagnostics: {frontends}, {reported}, {queried.stderr}"
        )
    return {"frontend": frontends[0], "reported_settings": reported}


def _build(
    work: Path,
    cc: str,
    profile: Profile,
    source: Path,
    directory: Path,
    *,
    swapped: bool,
) -> tuple[Path | None, dict[str, Any], list[str]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [*_command(work, cc, profile), "-c", source, "-o", obj], work, check=False
    )
    diagnostics = compiled.stderr.splitlines()
    if profile.conflict:
        if (
            compiled.returncode != 1
            or diagnostics != [_conflict_message(cc, profile.conflict)]
            or compiled.stdout
            or obj.exists()
        ):
            raise ValueError(
                f"{profile.name}: a conflicting format selection was not rejected"
            )
        return (
            None,
            {"exit": 1, "driver_error": diagnostics[0], "object": None, "linked": None},
            [],
        )
    if (
        compiled.returncode
        or compiled.stdout
        or diagnostics != ([_CTF_NOTE] if profile.ctf_note else [])
    ):
        raise ValueError(
            f"{profile.name}: unexpected compile outcome: {compiled.stderr}"
        )
    library = directory / _LIBRARY
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            obj,
            "-o",
            library,
        ],
        work,
    )
    if (
        linked.stderr
        or linked.stdout
        or dynamic_symbols(library, "--defined-only").keys() != {_FUNCTION}
    ):
        raise ValueError(f"{profile.name}: unexpected link diagnostics or exports")
    return (
        library,
        {
            "exit": 0,
            "object": _inspect_elf(obj, profile, swapped=swapped),
            "linked": _inspect_elf(library, profile, swapped=swapped),
        },
        diagnostics,
    )


def _check_abi(profile: Profile, old: Path, new: Path) -> dict[str, Any]:
    checked = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in checked.findings)
    expected = []
    if profile.dwarf_mode == "full":
        expected = [("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING")] * 2
    elif profile.alternate_format and profile.dwarf_mode is None:
        # -g0 after -gctf leaves a CTF section without the record: line-only.
        expected = [
            ("STRUCT_FIELD_OFFSET_CHANGED", f"{_RECORD}::{field}", "BREAKING")
            for field in ("left", "right")
        ]
    verdict = "BREAKING" if expected else "NO_CHANGE"
    if expected:
        expected = [("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"), *expected]
    if checked.verdict != verdict or findings != expected:
        raise ValueError(
            f"{profile.name}: unexpected checker result {checked.verdict}, {findings}"
        )
    return {"verdict": checked.verdict, "findings": findings}


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    client: Path,
    inputs: dict[tuple[str, bool], Path],
) -> dict[str, Any]:
    source = inputs[profile.language, False]
    driver = _observe_driver(work, cc, profile, source)
    directory = work / "profiles" / profile.name
    old, before, before_notes = _build(
        work, cc, profile, source, directory / "original", swapped=False
    )
    new, after, after_notes = _build(
        work,
        cc,
        profile,
        inputs[profile.language, True],
        directory / "swapped",
        swapped=True,
    )
    artifacts: dict[str, Any] = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        artifacts["client"] = {
            "original": run_exit_client(client, old.parent, 19),
            "swapped": run_exit_client(client, new.parent, 25),
        }
        artifacts["checker"] = _check_abi(profile, old, new)
    return {
        "flags": profile.flags,
        "observation": {
            **driver,
            "diagnostics": {"original": before_notes, "swapped": after_notes},
            **artifacts,
        },
        "artifact_observation": artifacts,
    }


def _check_cover(rows: dict[str, Any], cover: dict[Profile, Profile], key: str) -> None:
    for profile, rep in cover.items():
        if profile.name in rows and rows[profile.name][key] != rows[rep.name][key]:
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    profiles = work / "profiles"
    comparisons = []
    for name, flags in (
        ("ctf_only_layout_change", (CTF_OPTIONS[0],)),
        ("btf_only_layout_change", (BTF,)),
        ("ctf_with_dwarf_layout_change", ("-gdwarf-5", CTF_OPTIONS[0])),
        ("btf_with_dwarf_layout_change", ("-gdwarf-5", BTF)),
        ("ctf_with_line_only_dwarf", (CTF_OPTIONS[0], "-g0")),
    ):
        directory = profiles / cover[Profile("c", flags)].name
        comparisons.append(
            (name, directory / "original" / _LIBRARY, directory / "swapped" / _LIBRARY)
        )
    return public_controls(work, tuple(comparisons))


def _level_controls(work: Path, cc: str, source: Path) -> dict[str, Any]:
    observations = {}
    for flag, message in (
        ("-gctf4", "debug output level '4' is too high"),
        ("-gbtf0", "unrecognized btf debug output level '0'"),
    ):
        profile = Profile("c", (flag,))
        output = work / f"{flag}.o"
        result = run(
            [*_command(work, cc, profile), "-c", source, "-o", output],
            work,
            check=False,
        )
        expected = f"{Path(cc).name}: error: {message}"
        if (
            result.returncode != 1
            or result.stdout
            or result.stderr.splitlines() != [expected]
            or output.exists()
        ):
            raise ValueError(
                f"{flag}: unexpected numeric level outcome {result.stderr}"
            )
        observations[flag] = {"exit": result.returncode, "diagnostic": expected}
    return observations


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    inputs = _prepare(work, cc)
    baseline, _, _ = _build(
        work,
        cc,
        Profile("c", ("-gdwarf-5",)),
        inputs["c", False],
        work / "baseline",
        swapped=False,
    )
    if baseline is None:
        raise ValueError("the frozen client requires its baseline provider")
    client = work / "client"
    run(
        [cc, "-x", "c", "-std=c17", "client.c", "-x", "none", baseline, "-o", client],
        work,
    )
    if _FUNCTION not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client must import the scoring accessor")
    client_value = run_exit_client(client, baseline.parent, 19)
    joint_cover = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint_cover
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(work, cc, profile, client, inputs)
        for profile in profiles
    }
    if not artifacts_only:
        _check_cover(rows, joint_cover, "observation")
    _check_cover(rows, artifact_cover, "artifact_observation")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "original_client": client_value,
            "invalid_levels": _level_controls(work, cc, inputs["c", False]),
            "public_comparisons": _public_checks(work, artifact_cover),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                p.name: r.name for p, r in joint_cover.items()
            },
            "minimum_replacements": len(set(joint_cover.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifact_cover.items()
            },
            "minimum_artifact_replacements": len(set(artifact_cover.values())),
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
