"""Validate GCC structure debug filtering against ELF, clients and abicheck."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_struct_debug import FileScope, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LIBRARY = "libstruct_debug_fixture.so"
_DIAGNOSTIC = (
    "cc1plus: error: '-femit-struct-debug-detailed=dir:...' must allow at least as much "
    "as '-femit-struct-debug-detailed=ind:...'"
)
_HEADERS = {
    "Base": ("provider.hpp", FileScope.BASE),
    "System": ("sys/system_witness.hpp", FileScope.SYS),
    "Remote": ("remote.hpp", FileScope.ANY),
}
_INCLUDES = (
    '#include "provider.hpp"\n#include <system_witness.hpp>\n#include "remote.hpp"\n'
)
_DIE = re.compile(
    r"^[ \t]*<(\d+)><([\da-f]+)>:[^\n]*?\((DW_TAG_\w+)\)\n(.*?)(?=^[ \t]*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)
_NAME = re.compile(r"DW_AT_name[ \t]*:[^\n]*?([^:\n]+)$", re.MULTILINE)
_OFFSET = re.compile(
    r"DW_AT_data_member_location[ \t]*:[ \t]*(\d+)[ \t]*$", re.MULTILINE
)


@dataclass(frozen=True)
class _Witness:
    origin: str
    generic: bool
    usage: str

    @property
    def name(self) -> str:
        kind = "Generic" if self.generic else "Ordinary"
        return self.origin + kind + self.usage

    @property
    def type_name(self) -> str:
        return self.name + ("<int>" if self.generic else "")

    @property
    def export(self) -> str:
        return f"read_{self.name}"


_WITNESSES = tuple(
    _Witness(*parts)
    for parts in product(_HEADERS, (False, True), ("Direct", "Indirect", "Definition"))
)
_BY_TYPE = {w.type_name: w for w in _WITNESSES}
_EXPORTS = {w.export for w in _WITNESSES if w.usage != "Definition"}


def _sources(work: Path) -> None:
    (work / "sys").mkdir()
    provider = [_INCLUDES]
    storage = [_INCLUDES]
    client = [_INCLUDES, "int main() {", "    const int results[] = {"]
    for origin, (header, _) in _HEADERS.items():
        declarations = ["#pragma once"]
        for witness in (w for w in _WITNESSES if w.origin == origin):
            field_type = "T" if witness.generic else "int"
            template = "template<class T> " if witness.generic else ""
            name = witness.name
            type_name = witness.type_name
            declarations.append(f"{template}struct {name} {{")
            if witness.usage != "Definition":
                declarations.extend(
                    (
                        "#ifdef REORDER_FIELDS",
                        f"    {field_type} right;",
                        f"    {field_type} left;",
                        "#else",
                    )
                )
            declarations.extend((f"    {field_type} left;", f"    {field_type} right;"))
            if witness.usage != "Definition":
                declarations.append("#endif")
            declarations.append("};")
            if witness.usage == "Definition":
                provider.append(f"static_assert(sizeof({type_name}) == 8);")
                continue
            export = witness.export
            if witness.usage == "Direct":
                declarations.append(f'extern "C" int {export}({type_name});')
                provider.append(
                    f'extern "C" int {export}({type_name} value) {{'
                    " return value.left * 10 + value.right; }"
                )
                client.append(f"        {export}({type_name}{{2, 7}}),")
            else:
                declarations.append(f'extern "C" const {type_name}* {export}();')
                provider.extend(
                    (
                        f"static_assert(sizeof({type_name}) == 8);",
                        f"extern const {type_name}* get_{name}();",
                        f'extern "C" const {type_name}* {export}() {{ return get_{name}(); }}',
                    )
                )
                storage.append(
                    f"const {type_name}* get_{name}() {{"
                    f" static const {type_name} value = [] {{ {type_name} packet{{}};"
                    " packet.left = 2; packet.right = 7; return packet; }(); return &value; }"
                )
                client.append(f"        {export}()->left * 10 + {export}()->right,")
        (work / header).write_text("\n".join(declarations) + "\n")
    client.extend(
        (
            "    };",
            "    for (const int result : results) if (result != results[0]) return 99;",
            "    return results[0];",
            "}",
        )
    )
    for name, lines in (
        ("provider.cpp", provider),
        ("storage.cpp", storage),
        ("client.cpp", client),
    ):
        (work / name).write_text("\n".join(lines) + "\n")


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    report = run(["readelf", "--debug-dump=info", "-wN", path], path.parent)
    if report.stderr:
        raise ValueError(f"{path}: unexpected readelf diagnostics {report.stderr}")
    types: dict[str, dict[str, Any]] = {}
    parent_depth = -1
    parent: dict[str, Any] | None = None
    for depth_text, offset, tag, attributes in _DIE.findall(report.stdout):
        depth = int(depth_text)
        if depth <= parent_depth:
            parent = None
            parent_depth = -1
        name_match = _NAME.search(attributes)
        name = name_match[1].strip() if name_match else ""
        if tag == "DW_TAG_structure_type" and name in _BY_TYPE:
            if name in types:
                raise ValueError(f"{path}: repeated fixture type {name}")
            parent = {
                "die": int(offset, 16),
                "declaration": "DW_AT_declaration" in attributes,
                "fields": {},
            }
            types[name] = parent
            parent_depth = depth
        elif (
            tag == "DW_TAG_member" and parent is not None and depth == parent_depth + 1
        ):
            location = _OFFSET.search(attributes)
            if name not in {"left", "right"} or location is None:
                raise ValueError(
                    f"{path}: invalid fixture member {name} or offset {location}"
                )
            parent["fields"][name] = int(location[1])
    if types.keys() != _BY_TYPE.keys():
        raise ValueError(
            f"{path}: expected all named fixture DIEs, observed {types.keys()}"
        )
    direct = profile.policy.direct
    for name, witness in _BY_TYPE.items():
        data = types[name]
        complete = _HEADERS[witness.origin][1] <= direct[int(witness.generic)]
        reorders = swapped and witness.usage != "Definition"
        fields = {"left": 4 if reorders else 0, "right": 0 if reorders else 4}
        if data["declaration"] == complete or data["fields"] != (
            fields if complete else {}
        ):
            raise ValueError(f"{path}: {name} has unexpected evidence {data}")
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "types": types}


def _compile(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    result = run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-g2",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            "-fno-eliminate-unused-debug-types",
            f"-fdebug-prefix-map={work}=/abiforge/struct-debug",
            "-isystem",
            "sys",
            *profile.flags,
            "-fPIC",
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.cpp",
            "-o",
            obj,
        ],
        work,
        check=False,
    )
    expected_errors = [_DIAGNOSTIC] * profile.policy.diagnostic_count
    actual_errors = result.stderr.splitlines()
    if (
        result.stdout
        or (result.returncode, obj.is_file())
        != ((0, True) if not expected_errors else (1, False))
        or actual_errors != expected_errors
    ):
        raise ValueError(f"{profile.name}: unexpected compiler result {result}")
    return obj, {"exit": result.returncode, "diagnostics": actual_errors}


def _build(
    work: Path,
    directory: Path,
    cc: str,
    profile: Profile,
    storage: Path,
    *,
    swapped: bool = False,
) -> tuple[Path | None, dict[str, Any]]:
    obj, observation = _compile(work, directory, cc, profile, swapped=swapped)
    if observation["exit"]:
        return None, {"compiler": observation}
    library = directory / _LIBRARY
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            obj,
            storage,
            "-o",
            library,
        ],
        work,
    )
    if (
        linked.stdout
        or linked.stderr
        or dynamic_symbols(library, "--defined-only").keys() != _EXPORTS
    ):
        raise ValueError(f"{library}: unexpected link diagnostics or exports {linked}")
    return library, {
        "compiler": observation,
        "object": _inspect(obj, profile, swapped=swapped),
        "linked": _inspect(library, profile, swapped=swapped),
    }


def _compare(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    changed = {
        w.type_name
        for w in _WITNESSES
        if w.usage != "Definition"
        and _HEADERS[w.origin][1] <= profile.policy.direct[int(w.generic)]
    }
    expected = (
        sorted(
            [("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE")]
            + [
                ("TYPE_FIELD_OFFSET_CHANGED", name, "BREAKING")
                for name in changed
                for _ in range(2)
            ]
        )
        if changed
        else []
    )
    if findings != expected or result.verdict != (
        "BREAKING" if changed else "NO_CHANGE"
    ):
        raise ValueError(
            f"{profile.name}: unexpected checker verdict {result.verdict}, {findings}"
        )
    return {"verdict": result.verdict, "findings": findings}


def _public_controls(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(name: str, side: str) -> Path:
        profile = next(p for p in cover if p.name == name)
        return work / "profiles" / cover[profile].directory / side / _LIBRARY

    out = work / "public-controls"
    comparisons = (
        ("full", "default"),
        ("baseonly", "baseonly"),
        ("forward_declarations", "detailed=none"),
    )
    result = {}
    for case, name in comparisons:
        old = library(name, "original")
        new = library(name, "swapped")
        command = abicheck_cli.run(old, new, out, headers=None, stem=case, timeout=60)
        if not command.reports:
            raise ValueError(f"{case}: the public comparison did not produce a report")
        report = abicheck_cli.parse((out / command.reports["report"]).read_text())
        result[case] = {
            "exit": command.steps[-1].exit,
            "verdict": report["verdict"],
            "assurance": report["analysis_assurance"]["status"],
            "changes": sorted(
                (change["kind"], change["symbol"]) for change in report["changes"]
            ),
        }
    return result


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    _sources(work)
    storage = {}
    for side in ("original", "swapped"):
        obj = work / f"storage-{side}.o"
        run(
            [
                cc,
                "-std=c++17",
                "-O0",
                "-g0",
                "-isystem",
                "sys",
                "-fPIC",
                "-fvisibility=hidden",
                *(["-DREORDER_FIELDS"] if side == "swapped" else []),
                "-c",
                "storage.cpp",
                "-o",
                obj,
            ],
            work,
        )
        storage[side] = obj
    baseline, _ = _build(work, work / "baseline", cc, Profile(()), storage["original"])
    if baseline is None:
        raise ValueError("the default provider must compile")
    client = work / "client"
    run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-isystem",
            "sys",
            "client.cpp",
            baseline,
            "-o",
            client,
        ],
        work,
    )
    if not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client must import every fixture accessor")
    control = run_exit_client(client, baseline.parent, 27)

    cover = minimum_cover()
    representatives = {p.name for p in cover.values()}
    rows: dict[str, Any] = {}
    for profile in dict.fromkeys(cover.values()) if compact else cover:
        directory = work / "profiles" / profile.directory
        old, before = _build(
            work, directory / "original", cc, profile, storage["original"]
        )
        new, after = _build(
            work, directory / "swapped", cc, profile, storage["swapped"], swapped=True
        )
        observation = {"original": before, "swapped": after}
        if old is not None and new is not None:
            observation["client"] = {
                "original": run_exit_client(client, old.parent, 27),
                "swapped": run_exit_client(client, new.parent, 72),
            }
            observation["checker"] = _compare(old, new, profile)
        rows[profile.name] = {"flags": profile.flags, "observation": observation}

    for profile, rep in cover.items():
        if (
            profile.name in rows
            and rows[profile.name]["observation"] != rows[rep.name]["observation"]
        ):
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    if len(
        {
            json.dumps(rows[name]["observation"], sort_keys=True)
            for name in representatives
        }
    ) != len(representatives):
        raise ValueError("two compact profiles have identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "controls": {
            "original_client": control,
            "public_comparisons": _public_controls(work, cover),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in cover.items()},
            "minimum_replacements": len(representatives),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
