"""Measure GCC depfile routing and system-header selection against artifacts and clients."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_dependency_options import minimum_cover, output
from abiforge.run.compiler_option_interactions import binary_snapshot, native_gcc
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

PRIMARY = "provider.so"
_SOURCE = '#include "local.hpp"\n#include <fixture_system.hpp>\nextern "C" int dep_probe() { return LOCAL + SYSTEM; }\n'
_MALFORMED = _SOURCE.replace("dep_probe()", "dep_probe(")
_CLIENT = """#include <cstdio>
extern "C" int dep_probe();
int main() { std::printf("%d\\n", dep_probe()); }
"""
LINK_FLAGS = ("-std=c++17", "-shared", "-fPIC", f"-Wl,-soname,{PRIMARY}")
_SYSTEM = "system/fixture_system.hpp"
_INPUTS = {"provider.cpp", "local.hpp", "system"}


def _name(profile: tuple[str, ...]) -> str:
    return "+".join(option.removeprefix("-") for option in profile) or "link"


def _argv(profile: tuple[str, ...]) -> list[str]:
    return [
        arg
        for option in profile
        for arg in ((option, "explicit.d") if option == "-MF" else (option,))
    ]


def _artifact(path: Path) -> tuple[str, ...]:
    with path.open("rb") as stream:
        magic = stream.read(4)
        if magic == b"\x7fELF":
            stream.seek(0)
            return (str(ELFFile(stream)["e_type"]),)
        if not magic:
            return ("empty",)
    target, *prerequisites = read_dependency_rule(path)
    return ("depfile", target, *prerequisites)


def read_dependency_rule(path: Path) -> tuple[str, ...]:
    """Read a simple compiler depfile with one unescaped target."""
    lines = path.read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
    if len(lines) != 1:
        raise ValueError(f"{path}: expected one dependency rule")
    # This fixture uses a single unescaped target and paths without spaces.
    target, colon, prerequisites = lines[0].partition(":")
    if not (target and colon and prerequisites):
        raise ValueError(f"{path}: expected a make dependency rule, got {lines[0]!r}")
    return (target, *prerequisites.split())


def _observe(
    directory: Path, cc: str, profile: tuple[str, ...], *, malformed: bool
) -> dict[str, Any]:
    (directory / "system").mkdir(parents=True)
    (directory / "provider.cpp").write_text(
        _MALFORMED if malformed else _SOURCE, encoding="utf-8"
    )
    (directory / "local.hpp").write_text("#define LOCAL 6\n", encoding="utf-8")
    (directory / _SYSTEM).write_text("#define SYSTEM 37\n", encoding="utf-8")
    result = run(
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
    artifacts = {
        p.name: _artifact(p) for p in directory.iterdir() if p.name not in _INPUTS
    }
    phase, system, depfile = output(profile)
    rejected = phase == "driver-error" or (malformed and phase == "link")
    if result.returncode != int(rejected) or ("error:" in result.stderr) != rejected:
        raise ValueError(
            f"{_name(profile)}: expected rejected={rejected}, got {result.returncode}: {result.stderr}"
        )
    if (
        phase == "driver-error"
        and "to generate dependencies you must specify" not in result.stderr
    ):
        raise ValueError(
            f"{_name(profile)}: unexpected driver rejection: {result.stderr}"
        )

    expected: dict[str, tuple[str, ...]] = {}
    if phase == "link" and not malformed:
        expected[PRIMARY] = ("ET_DYN",)
    elif phase == "dependencies" and depfile != PRIMARY:
        expected[PRIMARY] = ("empty",)
    if depfile is not None:
        record = artifacts.get(depfile, ())
        target = "provider.o" if phase == "dependencies" else PRIMARY
        if (
            record[:2] != ("depfile", target)
            or not {"provider.cpp", "local.hpp"} <= set(record[2:])
            or (_SYSTEM in record[2:]) != system
        ):
            raise ValueError(
                f"{_name(profile)}: expected {target} dependencies, system={system}, got {record}"
            )
        expected[depfile] = record
    if artifacts != expected:
        raise ValueError(
            f"{_name(profile)}: expected artifacts {expected}, got {artifacts}"
        )
    return {"exit": result.returncode, "artifacts": artifacts}


def client_result(client: Path, library_directory: Path) -> int:
    """Execute the frozen dependency client against the selected provider."""
    result = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library_directory}", client],
        library_directory,
    )
    return int(result.stdout.strip())


def freeze_client(
    work: Path, cc: str, *, extra_provider_flags: tuple[str, ...] = ()
) -> tuple[Path, AbiSnapshot, int]:
    """Build a frozen client and verify its original dependency test provider."""
    baseline = work / "baseline"
    baseline.mkdir(parents=True)
    old = baseline / PRIMARY
    run(
        [cc, *LINK_FLAGS, *extra_provider_flags, "-x", "c++", "-", "-o", old],
        baseline,
        'extern "C" int dep_probe() { return 17; }\n',
    )
    client = work / "client"
    run([cc, "-x", "c++", "-", "-x", "none", old, "-o", client], work, _CLIENT)
    original_value = client_result(client, baseline)
    if original_value != 17:
        raise ValueError(
            f"the frozen client's original provider returned {original_value}"
        )
    return client, binary_snapshot(old, "old"), original_value


def linked_observation(
    client: Path, previous: AbiSnapshot, library_directory: Path
) -> dict[str, str | int]:
    """Run the frozen client against a dependency fixture's linked provider."""
    value = client_result(client, library_directory)
    result = CHECKER.judge(
        previous, binary_snapshot(library_directory / PRIMARY, "new")
    )
    if value != 43 or result.verdict != "NO_CHANGE" or result.findings:
        raise ValueError(
            f"{library_directory}: expected 43 and no ABI changes, got {value}, {result}"
        )
    return {"client_value": value, "checker_verdict": result.verdict}


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, original_value = freeze_client(work, cc)

    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        name = _name(profile)
        valid_dir = work / name / "valid"
        valid = _observe(valid_dir, cc, profile, malformed=False)
        malformed = _observe(work / name / "malformed", cc, profile, malformed=True)
        observation = {"valid": valid, "malformed": malformed}
        if valid["artifacts"].get(PRIMARY) == ("ET_DYN",):
            observation["comparison"] = linked_observation(client, previous, valid_dir)
        rows[name] = {
            "flags": profile,
            "argv": _argv(profile),
            "observation": observation,
        }

    for profile in selected if compact else cover:
        name, representative = _name(profile), _name(cover[profile])
        if rows[name]["observation"] != rows[representative]["observation"]:
            raise ValueError(
                f"{name}: depfile and binary observations differ from {representative}"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": original_value,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {_name(p): _name(r) for p, r in cover.items()},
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
        report = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
