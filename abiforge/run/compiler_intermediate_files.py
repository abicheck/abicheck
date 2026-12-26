"""Verify GCC intermediate paths, assembler transport and resumed ABI."""

from __future__ import annotations

import argparse
import json
import shlex
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_intermediate_files import Profile, minimum_cover
from abiforge.run.compiler_driver_stages import (
    LINK_FLAGS,
    MALFORMED,
    SOURCE,
    continue_stage,
    freeze_stage_client,
    stage_artifact,
)
from abiforge.run.compiler_option_interactions import native_gcc
from abiforge.run.single_factors import run

_INPUT = "src/probe.cc"
_PRIMARY = "out/product"


def _expected_files(profile: Profile, *, rejected: bool) -> dict[str, str]:
    stage = profile.stage
    files = {_PRIMARY: stage} if stage != "none" and not rejected else {}
    if profile.retention and stage != "preprocessed":
        prefix = "out/" if profile.retention == "output" else ""
        stem = prefix + ("product-probe" if stage in ("ET_DYN", "none") else "product")
        files[f"{stem}.ii"] = "preprocessed"
        if stage == "none":
            files[stem] = "empty"
        if stage in ("ET_DYN", "ET_REL"):
            files[f"{stem}.s"] = "incomplete-assembly" if rejected else "assembly"
        if stage == "ET_DYN" and not rejected:
            files[f"{stem}.o"] = "ET_REL"
    return files


def _artifact(path: Path, source: str) -> str:
    with path.open("rb") as stream:
        prefix = stream.read(32)
    if not prefix:
        return "empty"
    if prefix.lstrip().startswith(b".file") and path.read_text(
        encoding="utf-8"
    ).split() == [
        ".file",
        '"probe.cc"',
    ]:
        return "incomplete-assembly"
    kind = stage_artifact(path)
    if kind == "preprocessed" and source.splitlines()[1].replace(
        "RESULT", "43"
    ) not in path.read_text(encoding="utf-8"):
        raise ValueError(
            f"{path}: preprocessed output does not contain the fixture tokens"
        )
    return kind


def _assembler_source(
    command: list[str], assembly_output: str | None, files: dict[str, str], line: str
) -> str:
    if assembly_output == "-" and command.index("-o") == len(command) - 2:
        return "pipe"
    if (
        assembly_output is not None
        and assembly_output != "-"
        and command[-1] == assembly_output
    ):
        return "retained-file" if assembly_output in files else "temporary-file"
    raise ValueError(f"assembler does not consume GCC's output: {line}")


def _trace(stderr: str, files: dict[str, str]) -> tuple[list[str], str, bool]:
    """Read real GCC -v stage commands and identify how assembly reaches as."""
    stages = []
    assembler_input = "none"
    pch_preprocessing = False
    assembly_output: str | None = None
    for line in stderr.splitlines():
        if not line.startswith(" ") or not line.strip():
            continue
        executable = Path(line.split(maxsplit=1)[0]).name
        if executable not in {"cc1plus", "as", "collect2"}:
            continue
        command = shlex.split(line)
        if executable == "cc1plus":
            if "-E" in command:
                stages.append("preprocess")
                pch_preprocessing = "-fpch-preprocess" in command
            elif "-fsyntax-only" in command:
                stages.append("syntax")
            else:
                stages.append("compile")
                assembly_output = command[command.index("-o") + 1]
                if (assembly_output == "-") != (command[-1] == "|"):
                    raise ValueError(f"inconsistent GCC pipe trace: {line}")
        elif executable == "as":
            stages.append("assemble")
            assembler_input = _assembler_source(command, assembly_output, files, line)
        else:
            stages.append("link")
    return stages, assembler_input, pch_preprocessing


def _expected_trace(profile: Profile, *, rejected: bool) -> tuple[list[str], str, bool]:
    stage = profile.stage
    piped_failure = rejected and profile.assembler_input == "pipe"
    assembler = profile.assembler_input if not rejected or piped_failure else "none"
    stages = ["preprocess"] if profile.retention or stage == "preprocessed" else []
    if stage != "preprocessed":
        stages.append("syntax" if stage == "none" else "compile")
    if assembler != "none":
        stages.append("assemble")
    if stage == "ET_DYN" and not rejected:
        stages.append("link")
    return stages, assembler, bool(profile.retention)


def _observe(
    directory: Path, cc: str, profile: Profile, *, malformed: bool
) -> dict[str, Any]:
    (directory / "src").mkdir(parents=True)
    (directory / "out").mkdir()
    source = MALFORMED if malformed else SOURCE
    (directory / _INPUT).write_text(source, encoding="utf-8")
    result = run(
        [cc, "-std=c++17", *LINK_FLAGS, "-v", *profile.flags, _INPUT, "-o", _PRIMARY],
        directory,
        check=False,
    )
    if result.stdout:
        raise ValueError(
            f"{profile.name}: GCC wrote unexpected stdout: {result.stdout}"
        )
    files = {
        p.relative_to(directory).as_posix(): _artifact(p, source)
        for p in sorted(directory.rglob("*"))
        if p.is_file() and p.relative_to(directory).as_posix() != _INPUT
    }
    rejected = malformed and profile.stage != "preprocessed"
    expected_files = _expected_files(profile, rejected=rejected)
    trace = _trace(result.stderr, files)
    warning = (
        "warning:" in result.stderr
        and "'-pipe' ignored because '-save-temps' specified" in result.stderr
    )
    if (
        result.returncode != int(rejected)
        or ("error:" in result.stderr) != rejected
        or files != expected_files
        or trace != _expected_trace(profile, rejected=rejected)
        or warning != profile.pipe_warning
    ):
        raise ValueError(
            f"{profile.name}, malformed={malformed}: files={files}, trace={trace}, "
            f"exit={result.returncode}, pipe warning={warning}\n{result.stderr}"
        )
    return {
        "exit": result.returncode,
        "files": files,
        "stages": trace[0],
        "assembler_input": trace[1],
        "pch_preprocessing": trace[2],
        "pipe_ignored_warning": warning,
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = freeze_stage_client(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        valid_dir = work / profile.name / "valid"
        valid = _observe(valid_dir, cc, profile, malformed=False)
        malformed = _observe(
            work / profile.name / "malformed", cc, profile, malformed=True
        )
        observation = {"valid": valid, "malformed": malformed}
        if profile.stage != "none":
            observation["continuation"] = continue_stage(
                cc, valid_dir / _PRIMARY, profile.stage, client, previous
            )
        rows[profile.name] = {"flags": profile.flags, "observation": observation}

    for profile in selected if compact else cover:
        representative = cover[profile].name
        if rows[profile.name]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{profile.name}: observation differs from {representative}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two selected intermediate-file profiles produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": control,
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
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
