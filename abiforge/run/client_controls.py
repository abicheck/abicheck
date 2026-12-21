# SPDX-License-Identifier: Apache-2.0
"""Client replay and bidirectional negative controls for five L2 edits."""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.model.client_controls import (
    HOLDERS,
    PIMPL,
    PROBES,
    VERSION,
    Probe,
    control,
    holders,
)
from abiforge.model.config import Config
from abiforge.model.seeds import Seed
from abiforge.run.harness import LIB_NAME, Built, abicheck_judgement, build


def _compile(
    side: Built,
    language: str,
    text: str,
    exe: Path | None = None,
    *,
    reject: str = "",
) -> str:
    driver = "gcc" if language == "c" else "g++"
    command = [
        driver,
        f"-std={language}17",
        "-O2",
        "-g0",
        "-fPIC",
        "-fdiagnostics-color=never",
        "-fdiagnostics-show-option",
        "-include",
        str(side.header.resolve()),
        "-x",
        language,
        "-",
    ]
    if language == "c":
        command.append("-Werror=incompatible-pointer-types")
    if exe is None:
        command.append("-fsyntax-only")
    else:
        # The empty-version seed deliberately omits a SONAME. Passing an
        # absolute path here would pin the old provider in DT_NEEDED.
        command.extend(
            [
                "-pie",
                "-x",
                "none",
                f"-L{side.so.parent}",
                f"-l:{LIB_NAME}",
                "-o",
                str(exe),
            ]
        )
    compiled = subprocess.run(
        command,
        input='#include <stdio.h>\n#line 1 "use"\n' + text + "\n",
        text=True,
        capture_output=True,
        timeout=30,
        env={**os.environ, "LC_ALL": "C"},
    )
    if reject:
        errors = [s for s in compiled.stderr.splitlines() if "error:" in s]
        if (
            compiled.returncode != 1
            or len(errors) != 1
            or not errors[0].startswith("use:1:")
            or reject not in errors[0]
        ):
            raise ValueError(f"expected {reject} in the client: {compiled.stderr}")
        return errors[0]
    if compiled.returncode:
        raise ValueError(f"client compile failed: {compiled.stderr}")
    return ""


def _symbols(binary: Path, mode: str) -> set[str]:
    names = subprocess.check_output(
        ["nm", "-D", "-P", mode, binary],
        timeout=30,
        text=True,
    )
    return {line.split()[0] for line in names.splitlines() if line.strip()}


def _versions(sides: dict[str, Built]) -> dict[str, list[str]]:
    """An empty version is a defined node with no symbol assigned to it."""
    versions = {}
    for key, provider in sides.items():
        symbols = _symbols(provider.so, "--defined-only")
        nodes = sorted(s for s in symbols if s.startswith("LIBEDIT_"))
        expected = {"old": 2, "new": 1, "control": 3}[key]
        if nodes != [f"LIBEDIT_1.{i}" for i in range(expected)] or any(
            s.endswith(("@LIBEDIT_1.1", "@LIBEDIT_1.2")) for s in symbols
        ):
            raise ValueError(f"version node or symbol binding changed: {nodes}")
        versions[key] = nodes
    return versions


def _replay(
    root: Path,
    probe: Probe,
    language: str,
    sides: dict[str, Built],
) -> dict[str, Any]:
    # Rebuild only once per client origin. A binary linked to the control
    # must still run on the old provider. Never infer the reverse direction.
    matrix = {}
    for origin, side in sides.items():
        exe = root / f"client-{origin}"
        _compile(side, language, probe.program, exe)
        imports = _symbols(exe, "--undefined-only")
        needed = subprocess.check_output(["readelf", "-d", exe], text=True, timeout=30)
        if not set(probe.imports) <= imports or f"[{LIB_NAME}]" not in needed:
            raise ValueError(f"client did not bind the intended symbols: {imports}")
        destinations = {
            "old": tuple(sides),
            "new": ("new",),
            "control": ("control", "old"),
        }[origin]
        outputs = {}
        for target in destinations:
            result = subprocess.run(
                [exe.resolve()],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
                env={
                    "LD_LIBRARY_PATH": str(sides[target].so.parent.resolve()),
                    "LD_BIND_NOW": "1",
                    "LC_ALL": "C",
                },
            )
            expected = (
                (probe.rebuilt or probe.output) if origin == "new" else probe.output
            )
            if result.stdout.strip() != expected:
                raise ValueError(
                    f"unexpected {origin} client on {target}: {result.stdout!r}"
                )
            outputs[target] = result.stdout.strip()
        matrix[origin] = {
            "sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
            "imports": sorted(imports),
            "outputs": outputs,
        }
    return matrix


def _holders(root: Path, cfg: Config) -> dict[str, Any]:
    sides = {
        side: build(holders(field), cfg, root / side)
        for side, field in (("old", "count"), ("new", "changed"))
    }
    for provider in sides.values():
        verify_release_evidence(cast(Any, provider.snapshot), cfg.header_backend)
    replay = _replay(root, HOLDERS, "c++", sides)
    report = abicheck_judgement(sides["old"], sides["new"])
    subjects = sorted(
        f.symbol
        for f in report.findings
        if f.kind == "INLINE_BODY_REFERENCES_RENAMED_MEMBER"
    )
    if subjects.count("A") != 1:
        raise ValueError(f"expected the inline holder A exactly once: {subjects}")
    return {"clients": replay, "inline_subjects": subjects, "verdict": report.verdict}


def witness(
    case: str,
    seed: Seed,
    cfg: Config,
    old: Built,
    new: Built,
    root: Path,
    contract: str | None,
) -> dict[str, Any]:
    """The scanner gets only the stripped provider and the public header."""
    if cfg.evidence_set.atoms != {"B", "H"} or not cfg.stripped:
        raise ValueError("client controls require stripped Linux L2")
    probe = PROBES[case]
    alternative = build(seed, cfg, root / "control", control(case, seed))
    sides = {"old": old, "new": new, "control": alternative}
    ids = {}
    for label, side in sides.items():
        verify_release_evidence(cast(Any, side.snapshot), cfg.header_backend)
        ids[label] = {
            "header": hashlib.sha256(side.header.read_bytes()).hexdigest(),
            "elf": hashlib.sha256(side.so.read_bytes()).hexdigest(),
        }
    if len({tuple(row.values()) for row in ids.values()}) != 3:
        raise ValueError(f"indistinct client inputs for {case}")
    evidence: dict[str, Any] = {"effect": probe.effect, "providers": ids}
    if case == VERSION:
        evidence["versions"] = _versions(sides)
    if probe.rejected:
        _compile(old, seed.lang, probe.rejected)
        _compile(alternative, seed.lang, probe.rejected)
        _compile(new, seed.lang, probe.adapted)
        evidence["rejection"] = _compile(
            new, seed.lang, probe.rejected, reject=probe.diagnostic
        )
    evidence["clients"] = _replay(root, probe, seed.lang, sides)
    if case == PIMPL:
        evidence["holders"] = _holders(root / "holders", cfg)
    reports = {}
    for direction, before, after in (
        ("forward", old, alternative),
        ("reverse", alternative, old),
    ):
        result = abicheck_judgement(before, after, contract)
        reports[direction] = {
            "verdict": result.verdict,
            "findings": [asdict(f) for f in result.findings],
        }
    evidence["controls"] = reports
    return evidence
