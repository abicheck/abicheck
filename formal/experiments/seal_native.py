# SPDX-License-Identifier: Apache-2.0
"""Collect mprotect and loader diagnostics from the caller's fresh owner fixtures.

Only acquire runs the test program. replay reads the three saved evidence
files from any directory, without accessing the paths mentioned in the logs.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import owner_reads as owners
from .live_compare import BOUNDARY
from .live_tables import require
from .seal_log import normalize

SCENARIOS = {s.name: s for s in (*owners.CASES, BOUNDARY)}
DEBUG = "files,libs,versions,bindings,reloc"
SYSCALLS = "mprotect,exit,exit_group,writev,write"


def replay(out: Path) -> dict[str, Any]:
    meta = json.loads((out / "capture.json").read_bytes())
    log = (out / "loader.log").read_bytes()
    trace = (out / "syscalls.log").read_bytes()
    require(
        hashlib.sha256(log).hexdigest() == meta["loader_sha256"], "loader log changed"
    )
    require(
        hashlib.sha256(trace).hexdigest() == meta["syscalls_sha256"],
        "syscall log changed",
    )
    return normalize(SCENARIOS[meta["case"]], log, trace, meta["returncode"])


def acquire(root: Path, spec: owners.Scenario, out: Path) -> dict[str, Any]:
    """Run the new test client once. Neither the tracer nor caller inherits test preloads."""
    tracer = shutil.which("strace")
    if tracer is None:
        raise RuntimeError("strace is required to collect RELRO evidence")
    root = root.resolve(strict=True)
    out = out.resolve()
    require(os.sysconf("SC_PAGE_SIZE") == 4096, "requires 4096-byte pages")
    require(not any(c in str(root) for c in ":; \t\r\n$"), "unexpected loader path")
    require(SCENARIOS.get(spec.name) == spec, spec.name)
    out.mkdir(parents=True)
    env = owners.environment(root, spec)
    env["LD_DEBUG"] = DEBUG
    # Pass LD_* to the tracee alone, with no ambient library paths. Only
    # syscall return counts matter, so abbreviate strace's string arguments.
    trace = out / "syscalls.log"
    run = subprocess.run(
        [
            tracer,
            "-qq",
            "-s",
            "1",
            "-e",
            "trace=" + SYSCALLS,
            "-o",
            trace,
            *(arg for k, v in env.items() for arg in ("-E", f"{k}={v}")),
            root / "client",
        ],
        env={"LC_ALL": "C"},
        capture_output=True,
        timeout=15,
        check=False,
    )
    require(not run.stdout, "unexpected test output")
    require(
        trace.is_file() and trace.stat().st_size > 0,
        run.stderr.decode(errors="replace"),
    )
    (out / "loader.log").write_bytes(run.stderr)
    meta = dict(
        case=spec.name,
        returncode=run.returncode,
        loader_sha256=hashlib.sha256(run.stderr).hexdigest(),
        syscalls_sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),
    )
    (out / "capture.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="ascii"
    )
    return replay(out)
