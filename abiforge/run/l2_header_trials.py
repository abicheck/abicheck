# SPDX-License-Identifier: Apache-2.0
"""Verify isolated public-header edits against rebuilt source clients."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, cast

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.l2_checklist import Observation
from abiforge.model.l2_header_trials import TRIALS
from abiforge.model.seeds import Seed
from abiforge.run.harness import Built, abicheck_judgement, build
from abiforge.run.l2_checklist import _config, _observe


def _client(directory: Path, provider: Built, source: str) -> str:
    """A rejected declaration must fail in compilation, never in linking."""
    obj, exe = directory / "use.o", directory / "use"
    compiled = subprocess.run(
        [
            "g++",
            "-std=c++20",
            "-O2",
            "-g0",
            "-c",
            "-include",
            str(provider.header),
            "-x",
            "c++",
            "-",
            "-o",
            str(obj),
        ],
        input=source,
        env={**os.environ, "LC_ALL": "C"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    if (
        compiled.returncode == 1
        and "error:" in compiled.stderr
        and all(
            fragment not in compiled.stderr
            for fragment in (
                "internal compiler error",
                "fatal error:",
                "unrecognized command-line option",
            )
        )
    ):
        return "reject"
    compiled.check_returncode()
    subprocess.run(["g++", str(obj), "-o", str(exe)], check=True, timeout=60)
    return str(subprocess.run([str(exe)], check=False, timeout=10).returncode)


def replay(
    root: Path, kind: str, backend: str
) -> tuple[Observation, Observation, dict[str, Any]]:
    trial = TRIALS[kind]
    cfg = _config("c++", backend).with_(std=STANDARD_BY_NAME["c++20"])
    clients: dict[str, str] = {}

    def provider(tag: str, api: str, expected: str) -> Built:
        source = ['#include "edit_seed.h"', "int l2_anchor(int x){return x;}"]
        if tag == "control":
            source.append("__attribute__((used)) static int l2_private(){return 17;}")
        seed = Seed(
            "l2_client",
            "c++",
            (api, 'extern "C" int l2_anchor(int);'),
            tuple(source),
            {},
        )
        lib = build(seed, cfg, root / tag)
        verify_release_evidence(cast(Any, lib.snapshot), backend)
        clients[tag] = _client(lib.dir, lib, trial.client)
        if clients[tag] != expected:
            raise ValueError(
                f"{kind} {tag} client: expected {expected}, got {clients[tag]}"
            )
        return lib

    old = provider("old", trial.before, trial.old)
    new = provider("new", trial.after, trial.new)
    control = provider("control", trial.before, trial.old)
    if (
        old.header.read_bytes() != control.header.read_bytes()
        or old.so.read_bytes() == control.so.read_bytes()
    ):
        raise ValueError("private control must keep the header and change the ELF")
    return (
        _observe(abicheck_judgement(old, new)),
        _observe(abicheck_judgement(old, control)),
        {"build": cfg.build_id, "rebuilt_clients": clients},
    )
