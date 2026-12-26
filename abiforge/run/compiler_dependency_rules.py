"""Measure GCC dependency target quoting, generated prerequisites and phony rules."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from shutil import which
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.compiler_dependency_rules import (
    QUOTED_TARGET,
    TARGET,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_dependency_options import (
    LINK_FLAGS,
    PRIMARY,
    freeze_client,
    linked_observation,
)
from abiforge.run.compiler_option_interactions import native_gcc
from abiforge.run.single_factors import run

_SOURCE = '#include "local.hpp"\n#include <fixture_system.hpp>\n#include "generated.hpp"\nextern "C" int dep_probe() { return LOCAL + SYSTEM + GENERATED; }\n'
_GENERATED = "generated.hpp"
_SYSTEM = "system/fixture_system.hpp"
_DEPFILE = "rules.d"
_ESCAPED_TARGET = r"space\ \#$$target.o"
_ARGS = {"-MT": ("-MT", TARGET), "-MQ": ("-MQ", QUOTED_TARGET)}


def _argv(profile: Profile) -> tuple[str, ...]:
    return (
        profile.mode,
        *(arg for flag in profile.decorations for arg in _ARGS.get(flag, (flag,))),
        "-MF",
        _DEPFILE,
    )


def _verify_make(
    directory: Path, make: str, targets: list[str], *, missing_prerequisite: bool
) -> dict[str, int]:
    result = {}
    for target in targets:
        proc = run(
            [
                "env",
                "-i",
                "LC_ALL=C",
                make,
                "-rR",
                "--question",
                "-f",
                _DEPFILE,
                "--",
                target,
            ],
            directory,
            check=False,
        )
        if missing_prerequisite:
            if (
                proc.returncode != 2
                or "No rule to make target 'generated.hpp', needed by"
                not in proc.stderr
            ):
                raise ValueError(
                    f"{directory}: GNU Make failed to identify the missing prerequisite: {proc.stderr}"
                )
        elif proc.returncode != 0 or proc.stderr:
            raise ValueError(
                f"{directory}: GNU Make rejected {target!r}: {proc.stderr}"
            )
        result[target] = proc.returncode
    return result


def _rejection_error(profile: Profile, stderr: str) -> str:
    if profile.rejected:
        if "may only be used with" not in stderr or "-MG" not in stderr:
            raise ValueError(f"{profile.name}: expected rejection of -MG: {stderr}")
        return "invalid-generation-mode"
    if "fatal error: generated.hpp: No such file or directory" not in stderr:
        raise ValueError(
            f"{profile.name}: expected a missing generated header: {stderr}"
        )
    return "missing-header"


def _primary_artifact(profile: Profile, primary: Path) -> str:
    if profile.links:
        with primary.open("rb") as stream:
            artifact = str(ELFFile(stream)["e_type"])
        if artifact != "ET_DYN":
            raise ValueError(f"{profile.name}: expected shared ELF, got {artifact}")
        return artifact
    if primary.read_bytes():
        raise ValueError(
            f"{profile.name}: dependency-only mode wrote unexpected primary output"
        )
    return "empty"


def _dependency_rule(
    profile: Profile, depfile: Path
) -> tuple[list[str], str, list[str], list[str]]:
    expected_targets = ([TARGET] if "-MT" in profile.decorations else []) + (
        [QUOTED_TARGET] if "-MQ" in profile.decorations else []
    )
    targets = expected_targets or ([PRIMARY] if profile.links else ["provider.o"])
    expected_header = " ".join(
        _ESCAPED_TARGET if target == QUOTED_TARGET else target for target in targets
    )
    rule, *phony = depfile.read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
    header, _, body = rule.partition(":")
    dependencies = body.split()
    system = profile.mode in ("-M", "-MD")
    if (
        header != expected_header
        or not {"provider.cpp", "local.hpp", _GENERATED} <= set(dependencies)
        or (_SYSTEM in dependencies) != system
    ):
        raise ValueError(f"{profile.name}: unexpected dependency rule {rule}")
    phony_requested = "-MP" in profile.decorations
    expected_phony = (
        [f"{name}:" for name in dependencies if name != "provider.cpp"]
        if phony_requested
        else []
    )
    if phony != expected_phony:
        raise ValueError(
            f"{profile.name}: expected phony rules {expected_phony}, got {phony}"
        )
    return targets, header, dependencies, phony


def _observe(
    directory: Path, cc: str, make: str, profile: Profile, *, missing: bool
) -> dict[str, Any]:
    (directory / "system").mkdir(parents=True)
    (directory / "provider.cpp").write_text(_SOURCE, encoding="utf-8")
    (directory / "local.hpp").write_text("#define LOCAL 6\n", encoding="utf-8")
    (directory / _SYSTEM).write_text("#define SYSTEM 30\n", encoding="utf-8")
    if not missing:
        (directory / _GENERATED).write_text("#define GENERATED 7\n", encoding="utf-8")
    proc = run(
        [
            cc,
            *LINK_FLAGS,
            "-isystem",
            "system",
            *_argv(profile),
            "provider.cpp",
            "-o",
            PRIMARY,
        ],
        directory,
        check=False,
    )
    primary, depfile = directory / PRIMARY, directory / _DEPFILE
    rejected = profile.rejected or (missing and "-MG" not in profile.decorations)
    if proc.returncode != int(rejected):
        raise ValueError(
            f"{profile.name}, missing={missing}: unexpected GCC exit {proc.returncode}: {proc.stderr}"
        )
    if rejected:
        error = _rejection_error(profile, proc.stderr)
        if primary.exists() or depfile.exists():
            raise ValueError(
                f"{profile.name}: rejected compilation produced an artifact"
            )
        return {"exit": proc.returncode, "error": error, "primary": "none"}
    artifact = _primary_artifact(profile, primary)
    targets, header, dependencies, phony = _dependency_rule(profile, depfile)
    return {
        "exit": proc.returncode,
        "primary": artifact,
        "targets": header,
        "prerequisites": dependencies,
        "phony": phony,
        "make_exit": _verify_make(
            directory,
            make,
            targets,
            missing_prerequisite=missing and "-MP" not in profile.decorations,
        ),
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    make = which("make")
    if not make or "GNU Make" not in run([make, "--version"], None).stdout:
        raise ValueError("the dependency rule campaign requires GNU Make")
    make = str(Path(make).absolute())
    work = work.resolve()
    client, previous, original_value = freeze_client(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        present_dir = work / profile.name / "present"
        present = _observe(present_dir, cc, make, profile, missing=False)
        missing = _observe(
            work / profile.name / "missing", cc, make, profile, missing=True
        )
        observation = {"present": present, "missing": missing}
        if present["primary"] == "ET_DYN":
            observation["comparison"] = linked_observation(
                client, previous, present_dir
            )
        rows[profile.name] = {
            "flags": (*profile.flags, "-MF"),
            "argv": _argv(profile),
            "observation": observation,
        }

    for profile in selected if compact else cover:
        representative = cover[profile].name
        if rows[profile.name]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{profile.name}: depfile observations differ from {representative}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError(
            "two selected dependency rule profiles produce identical observations"
        )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": original_value,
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
