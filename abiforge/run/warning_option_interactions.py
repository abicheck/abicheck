"""Check GCC warning precedence, emitted ELF bytes, and old-client linkage."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.warning_option_interactions import (
    PROFILES,
    REPRESENTATIVES,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import binary_snapshot, native_gcc
from abiforge.run.single_factors import run

_CLEAN = 'extern "C" int probe(int arg) { return arg + 10; }\n'
_UNUSED = 'extern "C" int probe(int arg) { return 11; }\n'
_CLIENT = 'extern "C" int probe(int); int main() { return probe(1) != 11; }\n'
_LIBRARY = "libwarning_probe.so"
_OPTIONS = {"warning": "-Wunused-parameter", "error": "-Werror=unused-parameter"}


def _build(
    directory: Path,
    cc: str,
    flags: tuple[str, ...],
    source: str,
    diagnostic: str | None,
) -> Path:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    result = run(
        [
            cc,
            "-std=c++17",
            "-fdiagnostics-format=json",
            *flags,
            "-shared",
            "-fPIC",
            "-s",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        directory,
        source,
        check=False,
    )
    expected = [] if diagnostic is None else [(diagnostic, _OPTIONS[diagnostic])]
    observed = [(row["kind"], row.get("option")) for row in json.loads(result.stderr)]
    exit_code = int(diagnostic == "error")
    if (
        result.returncode != exit_code
        or observed != expected
        or library.exists() != (exit_code == 0)
    ):
        raise ValueError(
            f"{directory.parent.name}/{directory.name}: expected {expected}, got {result.returncode}: {observed}"
        )
    return library


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    cover = minimum_cover()
    baseline = _build(work / "baseline", cc, (), _CLEAN, None)
    client = baseline.with_name("client")
    run(
        [cc, "-std=c++17", "-x", "c++", "-", "-x", "none", baseline, "-o", client],
        baseline.parent,
        _CLIENT,
    )
    run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={baseline.parent}", client],
        baseline.parent,
    )
    old_snapshot = binary_snapshot(baseline, "old")
    baseline_bytes = baseline.read_bytes()
    baseline_digest = hashlib.sha256(baseline_bytes).hexdigest()
    accepted_bytes = None
    rows = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        directory = work / profile.name
        flags = profile.flags()
        clean = _build(directory / "clean", cc, flags, _CLEAN, None)
        if clean.read_bytes() != baseline_bytes:
            raise ValueError(
                f"{profile.name}: warning flags changed the clean control's bytes"
            )
        diagnostic = profile.diagnostic()
        library = _build(directory / "unused", cc, flags, _UNUSED, diagnostic)
        observation = {"diagnostic": diagnostic, "result": "rejected"}
        if diagnostic != "error":
            run(
                ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", client],
                library.parent,
            )
            linked_bytes = library.read_bytes()
            if accepted_bytes is not None and linked_bytes != accepted_bytes:
                raise ValueError(
                    f"{profile.name}: accepted provider bytes differ from the prior accepted profile"
                )
            accepted_bytes = linked_bytes
            judgement = CHECKER.judge(old_snapshot, binary_snapshot(library, "new"))
            if judgement.verdict != "NO_CHANGE" or judgement.findings:
                raise ValueError(f"{profile.name}: same signature yielded {judgement}")
            observation.update(
                result="linked",
                provider_sha256=hashlib.sha256(linked_bytes).hexdigest(),
                checker=judgement.verdict,
            )
        rows[profile.name] = {"flags": flags, "observation": observation}

    for profile in REPRESENTATIVES if compact else PROFILES:
        representative = cover[profile]
        if (
            rows[profile.name]["observation"]
            != rows[representative.name]["observation"]
        ):
            raise ValueError(
                f"{profile.name}: observation differs from representative {representative.name}"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "clean_control_sha256": baseline_digest,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(REPRESENTATIVES),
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
