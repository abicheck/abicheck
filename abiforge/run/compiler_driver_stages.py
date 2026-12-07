"""Measure GCC driver stage precedence with real artifacts and a frozen client."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_driver_stages import minimum_cover, output_stage
from abiforge.run.compiler_option_interactions import binary_snapshot, native_gcc
from abiforge.run.single_factors import run

_SOURCE = '#define RESULT 43\nextern "C" int stage_probe() { return RESULT; }\n'
_MALFORMED = _SOURCE.replace("stage_probe()", "stage_probe(")
_CLIENT = """#include <cstdio>
extern "C" int stage_probe();
int main() { std::printf("%d\\n", stage_probe()); }
"""
_LIBRARY = "libstage_probe.so"
_LINK_FLAGS = ("-shared", "-fPIC", f"-Wl,-soname,{_LIBRARY}")


def _name(profile: tuple[str, ...]) -> str:
    return "+".join(option.removeprefix("-") for option in profile) or "link"


def _artifact(path: Path) -> str:
    if not path.exists():
        return "none"
    with path.open("rb") as stream:
        magic = stream.read(4)
        if magic == b"\x7fELF":
            stream.seek(0)
            return str(ELFFile(stream)["e_type"])
    text = path.read_text()
    if text.startswith("# ") and "return 43;" in text:
        return "preprocessed"
    if ".text" in text and "stage_probe:" in text:
        return "assembly"
    raise ValueError(f"{path}: unexpected compiler output")


def _observe_stage(
    directory: Path, cc: str, profile: tuple[str, ...], *, malformed: bool
) -> tuple[Path, str, int]:
    directory.mkdir(parents=True)
    artifact = directory / "output"
    source = _MALFORMED if malformed else _SOURCE
    command: list[str | Path] = [
        cc,
        "-std=c++17",
        *_LINK_FLAGS,
        *profile,
        "-x",
        "c++",
        "-",
        "-o",
        artifact,
    ]
    result = run(command, directory, source, check=False)
    observed = _artifact(artifact)
    predicted = output_stage(profile)
    rejected = malformed and predicted != "preprocessed"
    expected = ("none", 1) if rejected else (predicted, 0)
    if (observed, result.returncode) != expected or (
        "error:" in result.stderr
    ) != rejected:
        raise ValueError(
            f"{_name(profile)}: expected {expected}, got {(observed, result.returncode)}: {result.stderr}"
        )
    if (
        observed == "preprocessed"
        and source.splitlines()[1].replace("RESULT", "43") not in artifact.read_text()
    ):
        raise ValueError(
            f"{_name(profile)}: preprocessor output changed the C++ tokens"
        )
    return artifact, observed, result.returncode


def _link_output(cc: str, artifact: Path, stage: str) -> Path:
    shared = artifact.with_name(_LIBRARY)
    if stage == "ET_DYN":
        artifact.rename(shared)
    else:
        mode = {
            "preprocessed": "c++-cpp-output",
            "assembly": "assembler",
            "ET_REL": "none",
        }[stage]
        run([cc, *_LINK_FLAGS, "-x", mode, artifact, "-o", shared], artifact.parent)
    if _artifact(shared) != "ET_DYN":
        raise ValueError(f"{artifact}: the continuation did not produce a shared ELF")
    return shared


def _client_result(client: Path, library: Path) -> int:
    result = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
        library.parent,
    )
    return int(result.stdout.strip())


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    baseline = work / "baseline"
    baseline.mkdir(parents=True)
    old = baseline / _LIBRARY
    run(
        [cc, *_LINK_FLAGS, "-x", "c++", "-", "-o", old],
        baseline,
        _SOURCE.replace("43", "17"),
    )
    client = work / "client"
    run([cc, "-x", "c++", "-", "-x", "none", old, "-o", client], work, _CLIENT)
    control = _client_result(client, old)
    if control != 17:
        raise ValueError(
            f"the frozen client did not load its original provider: {control}"
        )
    previous = binary_snapshot(old, "old")

    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        name = _name(profile)
        artifact, stage, good_exit = _observe_stage(
            work / name / "valid", cc, profile, malformed=False
        )
        _, rejected_stage, bad_exit = _observe_stage(
            work / name / "malformed", cc, profile, malformed=True
        )
        observation: dict[str, Any] = {
            "valid": (stage, good_exit),
            "malformed": (rejected_stage, bad_exit),
        }
        if stage != "none":
            shared = _link_output(cc, artifact, stage)
            client_value = _client_result(client, shared)
            verdict = CHECKER.judge(previous, binary_snapshot(shared, "new"))
            if client_value != 43 or verdict.verdict != "NO_CHANGE" or verdict.findings:
                raise ValueError(
                    f"{name}: unexpected continued ABI result {client_value}, {verdict}"
                )
            observation["continuation"] = {
                "client_value": client_value,
                "checker_verdict": verdict.verdict,
            }
        rows[name] = {"flags": profile, "observation": observation}

    for profile in selected if compact else cover:
        name, representative = _name(profile), _name(cover[profile])
        if rows[name]["observation"] != rows[representative]["observation"]:
            raise ValueError(f"{name}: observation differs from {representative}")
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control_client_value": control,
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
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
