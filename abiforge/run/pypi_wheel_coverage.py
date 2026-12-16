# SPDX-License-Identifier: Apache-2.0
"""Inventory two PyPI wheels and run explicit native and header comparisons."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import unified_diff
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZipFile

from packaging.utils import parse_wheel_filename

from abiforge.checkers.abicheck_cli import ABICHECK, ANSWER_EXITS
from abiforge.checkers.tools import run_tool
from abiforge.run.elf_export_accounting import account
from abiforge.run.header_coverage import Profile

_HEADER_SUFFIXES = frozenset(
    {
        ".h",
        ".hh",
        ".hpp",
        ".hxx",
        ".h++",
        ".ipp",
        ".tpp",
        ".inc",
        ".inl",
        ".tcc",
        ".cuh",
    }
)
_WHEEL_SCHEMES = frozenset({"data", "headers", "scripts", "purelib", "platlib"})


@dataclass(frozen=True)
class Member:
    source: str
    kind: str
    size: int
    sha256: str


def _relative_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (
        not path.parts
        or path.is_absolute()
        or ".." in path.parts
        or ":" in name
        or "\\" in name
        or path.as_posix() != name
    ):
        raise ValueError(f"invalid wheel member path: {name!r}")
    return path


def _scheme_path(path: PurePosixPath, stem: str) -> PurePosixPath:
    top = path.parts[0]
    if top == f"{stem}.data":
        if len(path.parts) < 3 or path.parts[1] not in _WHEEL_SCHEMES:
            raise ValueError(f"invalid wheel install scheme: {path}")
        return PurePosixPath(".data", *path.parts[1:])
    if top == f"{stem}.dist-info":
        return PurePosixPath(".dist-info", *path.parts[1:])
    return path


def _include_roots(path: PurePosixPath) -> tuple[PurePosixPath, ...]:
    return tuple(
        parent
        for parent in path.parents
        if parent.name == "include" or parent.parts == (".data", "headers")
    )


def _compiler_include_roots(path: PurePosixPath) -> tuple[PurePosixPath, ...]:
    # Clang's builtin headers must come from its resource directory.
    # A wheel's copy on -I can shadow that directory and break include_next.
    return tuple(
        root
        for root in _include_roots(path)
        if not (
            len(root.parts) >= 4
            and root.parts[-4] in {"lib", "lib64"}
            and root.parts[-3] == "clang"
            and root.name == "include"
        )
    )


def _kind(path: PurePosixPath, magic: bytes) -> str:
    if path.parts[0] == ".dist-info":
        return "wheel_metadata"
    if magic.startswith((b"!<arch>\n", b"!<thin>\n")):
        return "archive"
    if magic.startswith(b"\x7fELF") and len(magic) >= 18:
        order = {1: "little", 2: "big"}.get(magic[5])
        if order:
            return {
                1: "elf_object",
                2: "elf_executable",
                3: "elf_dynamic",
            }.get(int.from_bytes(magic[16:18], order), "elf_other")
    if magic.startswith(b"MZ"):
        return "pe_image"
    if magic.startswith((b"BC\xc0\xde", b"\xde\xc0\x17\x0b")):
        return "llvm_bitcode"
    if magic.startswith((b"\x03\x02\x23\x07", b"\x07\x23\x02\x03")):
        return "spirv"
    if path.suffix.lower() in {
        ".o",
        ".obj",
        ".lib",
        ".a",
        ".dll",
        ".dylib",
        ".pyd",
    } or re.search(r"\.so(?:\.|$)", path.name):
        return "native_candidate"
    if path.suffix.lower() in _HEADER_SUFFIXES or _include_roots(path):
        return "header_tree"
    return "other"


def inventory(wheel: Path) -> dict[str, Member]:
    # Distribution, version, and optional build tag are in the filename.
    distribution, version, *_ = wheel.name.split("-")
    stem = f"{distribution}-{version}"
    members = {}
    with ZipFile(wheel) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            path = _scheme_path(_relative_path(entry.filename), stem)
            key = path.as_posix()
            if key in members:
                raise ValueError(f"duplicate wheel member identity {key!r} in {wheel}")
            with archive.open(entry) as stream:
                prefix = stream.read(32)
                digest = hashlib.sha256(prefix)
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
            members[key] = Member(
                entry.filename, _kind(path, prefix), entry.file_size, digest.hexdigest()
            )
    return members


def file_changes(old: dict[str, Member], new: dict[str, Member]) -> dict[str, str]:
    changes = {}
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            changes[key] = "added"
        elif key not in new:
            changes[key] = "removed"
        elif old[key].sha256 != new[key].sha256:
            changes[key] = "modified"
    return changes


def _materialize(
    wheel: Path, members: dict[str, Member], root: Path, keys: set[str]
) -> None:
    with ZipFile(wheel) as archive:
        for key in sorted(keys):
            target = root / key
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(members[key].source) as source, target.open("wb") as out:
                while chunk := source.read(1024 * 1024):
                    out.write(chunk)


def _compare(argv: list[str], out: Path, timeout: float) -> dict[str, object]:
    report = out / "compare.json"
    report.unlink(missing_ok=True)
    step = run_tool(
        [*ABICHECK, "compare", *argv, "-o", f"json={report}"],
        out / "compare.log",
        timeout=timeout,
    )
    result: dict[str, object] = {"status": "no_answer", "run": step.to_json()}
    if report.is_file():
        try:
            with report.open(encoding="utf-8") as stream:
                document = json.load(stream)
        except (OSError, ValueError) as exc:
            return {**result, "report_error": str(exc)}
        result["verdict"] = document["verdict"]
        result["report"] = str(report)
        scope = document.get("comparison_scope", {})
        result["assurance"] = (document.get("analysis_assurance") or {}).get("status")
        if scope.get("no_comparison_completed"):
            result["status"] = "no_comparison_completed"
        # The release CLI can legitimately return 8 for a declared removal.
        elif step.exit in ANSWER_EXITS | {8}:
            result["status"] = "reported"
    return result


def _header_keys(members: dict[str, Member]) -> set[str]:
    return {key for key, member in members.items() if member.kind == "header_tree"}


def _header_source_diff(
    wheels: tuple[Path, Path],
    old: dict[str, Member],
    new: dict[str, Member],
    changes: dict[str, str],
    diff: Path,
) -> None:
    with (
        ZipFile(wheels[0]) as before,
        ZipFile(wheels[1]) as after,
        diff.open("w", encoding="utf-8") as stream,
    ):
        for key in sorted(changes.keys() & (_header_keys(old) | _header_keys(new))):
            if any(
                side[key].kind != "header_tree" for side in (old, new) if key in side
            ):
                continue
            a, b = (
                archive.read(side[key].source).decode(
                    "utf-8", errors="backslashreplace"
                )
                if key in side
                else ""
                for archive, side in ((before, old), (after, new))
            )
            for line in unified_diff(
                a.splitlines(keepends=True),
                b.splitlines(keepends=True),
                f"old/{key}" if key in old else "/dev/null",
                f"new/{key}" if key in new else "/dev/null",
            ):
                stream.write(line)
                if not line.endswith("\n"):
                    stream.write("\n\\ No newline at end of file\n")


def _bitcode_ir(
    tool: str, old: Path, new: Path, out: Path, timeout: float
) -> dict[str, object]:
    runs = [
        run_tool([tool, str(path), "-o", "-"], out / f"{label}.ll", timeout=timeout)
        for label, path in (("old", old), ("new", new))
    ]
    result: dict[str, object] = {
        "status": "disassembly_failed",
        "runs": [run.to_json() for run in runs],
    }
    diff = out / "module.diff"
    diff.unlink(missing_ok=True)
    if any(run.exit != 0 for run in runs):
        return result
    old_ir, new_ir = (
        [
            line
            for index, line in enumerate(
                (out / run.stdout).read_text().splitlines(keepends=True)
            )
            if not (index == 0 and line.startswith("; ModuleID = "))
        ]
        for run in runs
    )
    with diff.open("w", encoding="utf-8") as stream:
        stream.writelines(unified_diff(old_ir, new_ir, "old.ll", "new.ll"))
    status = "identical_ir" if old_ir == new_ir else "ir_changed"
    return {**result, "status": status, "diff": str(diff)}


def _include_dirs(root: Path, members: dict[str, Member]) -> list[Path]:
    return sorted(
        {
            root / prefix
            for key in _header_keys(members)
            for prefix in _compiler_include_roots(PurePosixPath(key))
        }
    )


def _header_dump_argv(
    headers: list[Path],
    include_args: list[str],
    profile: Profile,
    language: str,
    standard: str,
    compiler_options: tuple[str, ...],
    target: Path,
    *,
    entrypoint: tuple[str, ...] = ABICHECK,
) -> list[str]:
    settings = [
        "compile.frontend=clang",
        f"compile.compiler={profile.compiler}",
        f"compile.lang={language}",
        f"compile.std={standard}",
    ]
    if profile.context:
        settings.append(f"compile.frontend_context={profile.context}")
    options = [*(("-fsycl",) if profile.context else ()), *compiler_options]
    if options:
        settings.append(f"compile.options={json.dumps(options)}")
    return [
        *entrypoint,
        "dump",
        *(arg for header in headers for arg in ("-H", str(header))),
        *(arg for setting in settings for arg in ("--set", setting)),
        *include_args,
        "-o",
        str(target),
    ]


def _header_comparison(
    roots: tuple[Path, Path],
    members: tuple[dict[str, Member], dict[str, Member]],
    entry: str,
    profile: Profile,
    extra_includes: tuple[list[Path], list[Path]],
    consumers: list[Path],
    language: str,
    standard: str,
    out: Path,
    timeout: float,
    *,
    compiler_options: tuple[str, ...] = (),
) -> dict[str, object]:
    present = [entry in side for side in members]
    if not all(present):
        return {"status": "entry_missing", "present": present}
    out.mkdir(parents=True, exist_ok=True)
    dumps = []
    macro_runs = []
    consumer_runs: dict[str, dict[str, object]] = {str(path): {} for path in consumers}
    snapshots = []
    for label, root, side, dependencies in zip(
        ("old", "new"), roots, members, extra_includes, strict=True
    ):
        target = out / f"{label}.json.zst"
        target.unlink(missing_ok=True)
        include_args = [
            arg
            for path in [*_include_dirs(root, side), *dependencies]
            for arg in ("-I", str(path))
        ]
        argv = _header_dump_argv(
            [root / entry],
            include_args,
            profile,
            language,
            standard,
            compiler_options,
            target,
        )
        step = run_tool(argv, out / f"dump-{label}.log", timeout=timeout)
        dumps.append(step.to_json())
        if step.exit == 0 and target.is_file():
            snapshots.append(str(target))
        # The legacy driver can print both macro tables for a host-only
        # preprocessing request. The new offload driver isolates the host.
        phase_flags = {
            "host": ["-fsycl", "--offload-new-driver", "--offload-host-only"],
            "device": ["-fsycl", "-fsycl-device-only"],
        }.get(profile.context, [])
        compiler = [
            profile.compiler,
            "-x",
            language,
            f"-std={standard}",
            *phase_flags,
            *compiler_options,
            *include_args,
        ]
        macro_runs.append(
            run_tool(
                [*compiler, "-E", "-dM", str(root / entry)],
                out / f"{label}.macros",
                timeout=timeout,
            )
        )
        for index, source in enumerate(consumers):
            run = run_tool(
                [
                    *compiler,
                    "-fsyntax-only",
                    "-include",
                    str(root / entry),
                    str(source),
                ],
                out / f"{label}-consumer-{index}.log",
                timeout=timeout,
            )
            consumer_runs[str(source)][label] = run.to_json()
    macro_diff = out / "macros.diff"
    macro_diff.unlink(missing_ok=True)
    macros: dict[str, object] = {
        "status": "preprocessing_failed",
        "runs": [run.to_json() for run in macro_runs],
    }
    if all(run.exit == 0 for run in macro_runs):
        old_macros, new_macros = (
            sorted(
                line
                for line in (out / run.stdout).read_text().splitlines(keepends=True)
                if line.startswith("#define ")
            )
            for run in macro_runs
        )
        device_modes = [
            any(line.startswith("#define __SYCL_DEVICE_ONLY__ ") for line in table)
            for table in (old_macros, new_macros)
        ]
        if all(mode == (profile.context == "device") for mode in device_modes):
            with macro_diff.open("w", encoding="utf-8") as stream:
                stream.writelines(
                    unified_diff(old_macros, new_macros, "old.macros", "new.macros")
                )
            macros.update(status="reported", diff=str(macro_diff))
        else:
            macros.update(status="unexpected_frontend", device_modes=device_modes)
    if len(snapshots) != 2:
        return {
            "status": "dump_failed",
            "dumps": dumps,
            "macros": macros,
            "consumers": consumer_runs,
        }
    comparison = _compare(snapshots, out, timeout)
    if comparison["status"] == "reported" and macros["status"] != "reported":
        comparison["status"] = "macro_evidence_failed"
    return {**comparison, "dumps": dumps, "macros": macros, "consumers": consumer_runs}


def _measure_members(
    args: argparse.Namespace,
    roots: tuple[Path, Path],
    old: dict[str, Member],
    new: dict[str, Member],
    out: Path,
    receipt: dict[str, Any],
    stages: list[bool],
) -> None:
    for index, key in enumerate(args.native_member):
        result = {"status": "entry_missing"}
        if key in old and key in new:
            member_out = out / "members" / str(index)
            result = _compare(
                [str(roots[0] / key), str(roots[1] / key), "--depth", "binary"],
                member_out,
                args.timeout,
            )
            if args.llvm_dis and old[key].kind == new[key].kind == "llvm_bitcode":
                ir = _bitcode_ir(
                    args.llvm_dis,
                    roots[0] / key,
                    roots[1] / key,
                    member_out,
                    args.timeout,
                )
                result["ir"] = ir
                stages.append(ir["status"] != "disassembly_failed")
        receipt["native_members"][key] = result
        stages.append(result["status"] == "reported")
    for index, key in enumerate(args.elf_export):
        result = {"status": "entry_missing"}
        if key in old and key in new:
            try:
                result = account(
                    roots[0] / key,
                    roots[1] / key,
                    out / "exports" / str(index),
                    args.timeout,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                result = {"status": "oracle_failed", "reason": str(exc)}
        receipt["exports"][key] = result
        stages.append(result["status"] == "measured" and not result.get("missing"))


def _validate_arguments(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> None:
    if bool(args.header) != bool(args.clang or args.dpcpp):
        parser.error("select --header and at least one of --clang or --dpcpp together")
    if args.consumer and not args.header:
        parser.error("--consumer requires --header")
    if args.dpcpp and args.language != "c++":
        parser.error("DPC++ header checks require --language=c++")
    for tool in (args.clang, args.dpcpp, args.llvm_dis):
        if tool and shutil.which(tool) is None:
            parser.error(f"tool not found or not executable: {tool}")
    for source in args.consumer:
        if not source.is_file():
            parser.error(f"consumer source does not exist: {source}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--native", action="store_true", help="Run release-level binary compare"
    )
    parser.add_argument(
        "--native-member",
        action="append",
        default=[],
        help="Compare an individual object, archive, or library by normalized path",
    )
    parser.add_argument(
        "--llvm-dis",
        help="Save an independent textual IR diff for selected bitcode members",
    )
    parser.add_argument(
        "--elf-export",
        action="append",
        default=[],
        help="Check an ELF or ar member's removed link names against readelf",
    )
    parser.add_argument(
        "--header",
        action="append",
        default=[],
        help="Header entry path as shown in the inventory (e.g. .data/data/include/api.h)",
    )
    parser.add_argument("--clang", help="CPU Clang compiler for selected headers")
    parser.add_argument(
        "--dpcpp", help="DPC++ compiler for SYCL host and device passes"
    )
    parser.add_argument("--include", action="append", type=Path, default=[])
    parser.add_argument(
        "--consumer",
        action="append",
        type=Path,
        default=[],
        help="Compile the same client against each selected header on both sides",
    )
    parser.add_argument("--old-header-wheel", action="append", type=Path, default=[])
    parser.add_argument("--new-header-wheel", action="append", type=Path, default=[])
    parser.add_argument("--language", choices=("c", "c++"), default="c++")
    parser.add_argument("--std", help="Language standard (default: c11 or c++17)")
    parser.add_argument(
        "--compiler-option",
        action="append",
        default=[],
        help="Pass one literal argument to the checker and compiler (repeatable)",
    )
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    _validate_arguments(args, parser)
    standard = args.std or ("c11" if args.language == "c" else "c++17")
    wheels = args.old.resolve(), args.new.resolve()
    old_coord, new_coord = (parse_wheel_filename(wheel.name) for wheel in wheels)
    if (
        old_coord[0] != new_coord[0]
        or old_coord[1] >= new_coord[1]
        or not old_coord[3] & new_coord[3]
    ):
        parser.error(
            "choose ascending versions of the same project with a common wheel tag"
        )
    member_keys = set(args.elf_export) | set(args.native_member)
    for key in (*args.header, *member_keys):
        _relative_path(key)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    old, new = (inventory(wheel) for wheel in wheels)
    for label, wheel, members in zip(("old", "new"), wheels, (old, new), strict=True):
        with wheel.open("rb") as stream:
            sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        document = {
            "wheel": wheel.name,
            "sha256": sha256,
            "counts": dict(Counter(member.kind for member in members.values())),
            "members": {key: asdict(value) for key, value in sorted(members.items())},
        }
        (out / f"{label}.json").write_text(json.dumps(document, indent=2) + "\n")

    profiles = {}
    if args.clang:
        profiles["cpu"] = Profile(args.clang)
    if args.dpcpp:
        profiles.update(
            {phase: Profile(args.dpcpp, phase) for phase in ("host", "device")}
        )
    changes = file_changes(old, new)
    _header_source_diff(wheels, old, new, changes, out / "headers.diff")
    receipt = {
        "file_changes": changes,
        "headers": {},
        "exports": {},
        "native_members": {},
    }
    stages = []
    if args.native:
        result = _compare(
            [*map(str, wheels), "--depth", "binary"], out / "native", args.timeout
        )
        receipt["native"] = result
        stages.append(result["status"] == "reported")
    with TemporaryDirectory(prefix="abiforge-wheel-") as temp:
        roots = Path(temp) / "old", Path(temp) / "new"
        for wheel, root, side in zip(wheels, roots, (old, new), strict=True):
            keys = (_header_keys(side) if profiles else set()) | (
                side.keys() & member_keys
            )
            _materialize(wheel, side, root, keys)
        dependencies = []
        for label, header_wheels in (
            ("old", args.old_header_wheel),
            ("new", args.new_header_wheel),
        ):
            includes = []
            for index, wheel in enumerate(header_wheels):
                side = inventory(wheel)
                root = Path(temp) / f"{label}-dependency-{index}"
                _materialize(wheel, side, root, _header_keys(side))
                includes.extend(_include_dirs(root, side))
            dependencies.append([*includes, *args.include])
        receipt["header_dependencies"] = {
            "old": [str(wheel) for wheel in args.old_header_wheel],
            "new": [str(wheel) for wheel in args.new_header_wheel],
        }
        _measure_members(args, roots, old, new, out, receipt, stages)
        for index, key in enumerate(args.header):
            results = {}
            for name, profile in profiles.items():
                result = _header_comparison(
                    roots,
                    (old, new),
                    key,
                    profile,
                    (dependencies[0], dependencies[1]),
                    args.consumer,
                    args.language,
                    standard,
                    out / "headers" / str(index) / name,
                    args.timeout,
                    compiler_options=tuple(args.compiler_option),
                )
                results[name] = result
                stages.append(result["status"] == "reported")
            receipt["headers"][key] = results
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return int(not all(stages))


if __name__ == "__main__":
    raise SystemExit(main())
