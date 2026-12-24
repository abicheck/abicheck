"""Replay GCC debug retention against ELF, a frozen client and abicheck."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_debug_retention import (
    CLASS_OPTIONS,
    SYMBOL_OPTIONS,
    TYPE_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LIBRARY = "libdebug_retention_fixture.so"
_CLASS = "DebugKeyPacket"
_UNUSED = "UnusedRecord"
_ACCESSOR = "read_key_packet"
_VTABLE = f"_ZTV{len(_CLASS)}{_CLASS}"
_LOCAL_SYMBOLS = {
    "dormant_number": "_ZL14dormant_number",
    "unused_function": "_ZL15unused_functioni",
}
_HEADER = """\
struct DebugKeyPacket {
    virtual ~DebugKeyPacket();
#ifdef REORDER_FIELDS
    int right;
    int left;
#else
    int left;
    int right;
#endif
};
extern "C" int read_key_packet(const DebugKeyPacket* value);
"""
_PROVIDER = """\
#include "packet.hpp"
struct UnusedRecord { int first; int second; };
static_assert(sizeof(UnusedRecord) == 8);
static int dormant_number = 37;
[[maybe_unused]] static int unused_function(int value) { return value + 37; }
extern "C" int read_key_packet(const DebugKeyPacket* value) {
    return 10 * value->left + value->right;
}
"""
_CLIENT = """\
#include "packet.hpp"
DebugKeyPacket::~DebugKeyPacket() = default;
int main() {
    DebugKeyPacket value;
    value.left = 2;
    value.right = 7;
    return read_key_packet(&value);
}
"""
_DIE = re.compile(
    r"^[ \t]*<(\d+)><([\da-f]+)>:[^\n]*\((DW_TAG_\w+)\)\n(.*?)(?=^[ \t]*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)
_NAME = re.compile(r"DW_AT_name[ \t]*:[^\n]*?([^:\n]+)$", re.MULTILINE)
_OFFSET = re.compile(
    r"DW_AT_data_member_location[ \t]*:[ \t]*(\d+)[ \t]*$", re.MULTILINE
)


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            cc,
            "-std=c++17",
            "-g2",
            *profile.flags,
            "-Q",
            "--help=common",
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "\n",
    )
    expected = {
        "-gdwarf-": str(profile.version),
        TYPE_OPTIONS[0]: "[disabled]" if profile.retain_types else "[enabled]",
        SYMBOL_OPTIONS[0]: "[disabled]" if profile.retain_symbols else "[enabled]",
        CLASS_OPTIONS[0]: "[enabled]" if profile.emit_class else "[disabled]",
    }
    values = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in expected:
            values[fields[0]] = fields[1]
    if result.stderr or values != expected:
        raise ValueError(f"{profile.name}: unexpected GCC option settings {values}")
    return values


def _defined_symbols(path: Path) -> set[str]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".symtab")
        if not isinstance(symbols, SymbolTableSection):
            raise ValueError(f"{path}: missing ELF symbol table")
        return {s.name for s in symbols.iter_symbols() if s["st_shndx"] != "SHN_UNDEF"}


def _variable_representation(attributes: str) -> str | None:
    if "DW_AT_location" in attributes:
        return "location"
    if re.search(r"DW_AT_const_value[ \t]*:[ \t]*37[ \t]*$", attributes, re.MULTILINE):
        return "constant:37"
    return None


def _record_field_offset(
    path: Path, fields: dict[str, int], name: str, attributes: str
) -> None:
    if name in {"left", "right", "first", "second"}:
        location = _OFFSET.search(attributes)
        if location is None:
            raise ValueError(f"{path}: member {name} lacks its offset")
        fields[name] = int(location[1])


def _retained_dies(
    path: Path, dump: str
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str], set[str]]:
    records: dict[str, list[dict[str, Any]]] = {}
    variables: dict[str, str] = {}
    functions: set[str] = set()
    parent: dict[str, Any] | None = None
    parent_depth = -1
    for depth_text, offset, tag, attributes in _DIE.findall(dump):
        depth = int(depth_text)
        if depth <= parent_depth:
            parent = None
            parent_depth = -1
        match = _NAME.search(attributes)
        name = match[1].strip() if match else ""
        if tag == "DW_TAG_structure_type" and name in {_CLASS, _UNUSED}:
            parent = {
                "die": int(offset, 16),
                "declaration": "DW_AT_declaration" in attributes,
                "fields": {},
            }
            records.setdefault(name, []).append(parent)
            parent_depth = depth
        elif (
            tag == "DW_TAG_member" and parent is not None and depth == parent_depth + 1
        ):
            _record_field_offset(path, parent["fields"], name, attributes)
        elif tag == "DW_TAG_variable" and name == "dormant_number":
            if representation := _variable_representation(attributes):
                variables[name] = representation
        elif tag == "DW_TAG_subprogram" and name == "unused_function":
            functions.add(name)

    return records, variables, functions


def _complete_fields(records: list[dict[str, Any]]) -> list[dict[str, int]]:
    return [record["fields"] for record in records if not record["declaration"]]


def _verify_record_layouts(
    path: Path,
    profile: Profile,
    records: dict[str, list[dict[str, Any]]],
    *,
    swapped: bool,
) -> None:
    expected_records = {_CLASS, _UNUSED} if profile.retain_types else {_CLASS}
    if records.keys() != expected_records:
        raise ValueError(
            f"{path}: unexpected class and unused-type DIEs {records.keys()}"
        )
    complete = _complete_fields(records[_CLASS])
    expected_members = {"left": 12 if swapped else 8, "right": 8 if swapped else 12}
    if complete != ([expected_members] if profile.emit_class else []):
        raise ValueError(f"{path}: unexpected complete class layout {complete}")
    if any(record["fields"] for record in records[_CLASS] if record["declaration"]):
        raise ValueError(f"{path}: a class declaration contains member offsets")
    if profile.retain_types and _complete_fields(records[_UNUSED]) != [
        {"first": 0, "second": 4}
    ]:
        raise ValueError(f"{path}: unused record structure is incomplete")


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    report = run(["readelf", "--debug-dump=info", "-wN", path], path.parent)
    versions = re.findall(r"^\s+Version:\s+(\d+)\s*$", report.stdout, re.MULTILINE)
    if report.stderr or versions != [str(profile.version)]:
        raise ValueError(
            f"{path}: unexpected readelf output versions {versions}: {report.stderr}"
        )
    records, variables, functions = _retained_dies(path, report.stdout)
    _verify_record_layouts(path, profile, records, swapped=swapped)
    unoptimized = profile.optimization == "-O0"
    expected_variable = "location" if unoptimized else "constant:37"
    if variables != {"dormant_number": expected_variable} or (
        functions != ({"unused_function"} if unoptimized else set())
    ):
        raise ValueError(f"{path}: unexpected dormant function or variable DIEs")
    symbols = _defined_symbols(path)
    present_locals = sorted(
        name for name, mangled in _LOCAL_SYMBOLS.items() if mangled in symbols
    )
    if (
        present_locals != (sorted(_LOCAL_SYMBOLS) if unoptimized else [])
        or _VTABLE in symbols
    ):
        raise ValueError(f"{path}: unexpected ELF local definitions {present_locals}")
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "dwarf_version": profile.version,
        "records": records,
        "variables": variables,
        "functions": sorted(functions),
        "local_definitions": present_locals,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [
            cc,
            "-std=c++17",
            "-g2",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/debug-retention",
            *profile.flags,
            "-fPIC",
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.cpp",
            "-o",
            obj,
        ],
        work,
    )
    if compiled.stdout or compiled.stderr:
        raise ValueError(f"{obj}: unexpected compile diagnostics {compiled}")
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
        linked.stdout
        or linked.stderr
        or dynamic_symbols(library, "--defined-only").keys() != {_ACCESSOR}
    ):
        raise ValueError(f"{library}: unexpected link diagnostics or exported symbols")
    return library, {
        "object": _inspect(obj, profile, swapped=swapped),
        "linked": _inspect(library, profile, swapped=swapped),
    }


def _compare(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    expected = (
        [
            ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
            ("TYPE_FIELD_OFFSET_CHANGED", _CLASS, "BREAKING"),
            ("TYPE_FIELD_OFFSET_CHANGED", _CLASS, "BREAKING"),
        ]
        if profile.emit_class
        else []
    )
    if findings != expected or result.verdict != (
        "BREAKING" if profile.emit_class else "NO_CHANGE"
    ):
        raise ValueError(
            f"{profile.name}: unexpected checker outcome {result.verdict}, {findings}"
        )
    return {"verdict": result.verdict, "findings": findings}


def _public_controls(work: Path) -> dict[str, Any]:
    def library(profile: Profile, side: str) -> Path:
        return work / "profiles" / profile.name / side / _LIBRARY

    default = Profile("-O0", 5, (), (), ())
    full = Profile("-O0", 5, (), (), (CLASS_OPTIONS[0],))
    comparisons = (
        ("declaration_layout_change", default, default, "swapped"),
        ("class_definition_layout_change", full, full, "swapped"),
        ("class_definition_same_layout", full, default, "original"),
    )
    out = work / "public-controls"
    observations = {}
    for name, old_profile, new_profile, side in comparisons:
        checked = abicheck_cli.run(
            library(old_profile, "original"),
            library(new_profile, side),
            out,
            headers=None,
            stem=name,
            timeout=60,
        )
        if not checked.reports:
            raise ValueError(f"{name}: no public comparison report")
        report = abicheck_cli.parse((out / checked.reports["report"]).read_text())
        observations[name] = {
            "exit": checked.steps[-1].exit,
            "verdict": report["verdict"],
            "assurance": report["analysis_assurance"]["status"],
            "changes": sorted(change["kind"] for change in report["changes"]),
        }
    return observations


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, artifacts_only: bool
) -> None:
    key = "artifact_observation" if artifacts_only else "observation"
    for profile, rep in cover.items():
        if profile.name in rows and rows[profile.name][key] != rows[rep.name][key]:
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "provider.cpp").write_text(_PROVIDER)
    (work / "client.cpp").write_text(_CLIENT)
    baseline, _ = _build(work, work / "baseline", cc, Profile("-O0", 5, (), (), ()))
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if _ACCESSOR not in dynamic_symbols(
        client, "--undefined-only"
    ) or _VTABLE not in _defined_symbols(client):
        raise ValueError(
            "the frozen client must import the accessor and own the packet vtable"
        )
    control = run_exit_client(client, baseline.parent, 27)

    joint = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        compiler_settings = _query(work, cc, profile)
        directory = work / "profiles" / profile.name
        old, before = _build(work, directory / "original", cc, profile)
        new, after = _build(work, directory / "swapped", cc, profile, swapped=True)
        observation = {
            "original": before,
            "swapped": after,
            "client": {
                "original": run_exit_client(client, old.parent, 27),
                "swapped": run_exit_client(client, new.parent, 72),
            },
            "checker": _compare(old, new, profile),
        }
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {"compiler_settings": compiler_settings, **observation},
            "artifact_observation": observation,
        }

    if not artifacts_only:
        _check_cover(rows, joint, artifacts_only=False)
    _check_cover(rows, artifact_cover, artifacts_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "original_client": control,
            "public_comparisons": _public_controls(work),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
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
