# SPDX-License-Identifier: Apache-2.0
"""``abicheck`` as a process with its own cache, for equivalence checks.

Everything that could leak from the caller is set here: the cache directory,
the working directory, the hash seed and the reference switch. An answer is
the raw report together with the exit code, never a summary of them.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from abiforge.checkers import warm_cli

#: Runs the command line several times in one interpreter.
_REPEAT = """
import json, sys
from abicheck.cli import main
for argv in json.loads(sys.argv[1]):
    try:
        main(argv, standalone_mode=False)
    except SystemExit as stop:
        print("exit", stop.code or 0)
    else:
        print("exit", 0)
"""

#: An abicheck whose cache entries carry another version.
OTHER_VERSION = """
import abicheck.workflows.dump.cache.salt as salt
salt.SNAPSHOT_CACHE_VERSION = "another-version"
"""
#: A broken abicheck, for the negative control: its caches look at the names of
#: the headers and never at what is in them.
BLIND_CACHE = """
import abicheck.extract.cache_dep_manifest as deps
import abicheck.workflows.dump.cache.key as key
key.root_digest = str
deps.entry_valid = lambda entry: True
"""


@dataclass(frozen=True)
class Answer:
    exit: int
    report: dict[str, Any]


@dataclass(frozen=True)
class Session:
    """One way to start abicheck."""

    cache: Path
    cwd: Path
    reference: bool = False
    hash_seed: str = "0"
    extra: dict[str, str] = field(default_factory=dict)

    def environment(self) -> dict[str, str]:
        # Without the server's variable every command is a process of its own.
        env = {k: v for k, v in os.environ.items() if not k.startswith("ABICHECK_")}
        env.update(XDG_CACHE_HOME=str(self.cache), PYTHONHASHSEED=self.hash_seed)
        env["ABICHECK_PERSISTENT_CACHE"] = "1"  # the runs share `cache`
        if self.reference:
            env["ABICHECK_REFERENCE_MODE"] = "1"
        return env | self.extra

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            argv,
            env=self.environment(),
            cwd=self.cwd,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )

    def compare(self, arguments: list[str], report: Path) -> Answer:
        done = self._run(_compare_command(arguments, report))
        return _answer(done.returncode, report, done.stderr)

    def dump(self, arguments: list[str], snapshot: Path) -> Path:
        done = self._run(warm_cli.command("dump", *arguments, "-o", str(snapshot)))
        if done.returncode:
            raise RuntimeError(f"dump failed: {done.stderr[-800:]}")
        return snapshot

    def repeated(
        self, arguments: list[str], reports: list[Path], *, prelude: str = ""
    ) -> list[Answer]:
        """The same comparison again and again in one process."""
        argvs = [["compare", *arguments, "-o", f"json={r}"] for r in reports]
        done = self._run([sys.executable, "-c", prelude + _REPEAT, json.dumps(argvs)])
        lines = done.stdout.splitlines()
        exits = [int(x.split()[1]) for x in lines if x.startswith("exit ")]
        if len(exits) != len(reports):
            raise RuntimeError(f"stopped early: {done.stderr[-800:]}")
        return [_answer(e, r, done.stderr) for e, r in zip(exits, reports, strict=True)]

    def interrupted(self, arguments: list[str], report: Path, after: float) -> bool:
        """Kill a comparison after *after* seconds. False if it had finished."""
        child = subprocess.Popen(
            _compare_command(arguments, report),
            env=self.environment(),
            cwd=self.cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        time.sleep(after)
        running = child.poll() is None
        if running:
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
        return running


def _compare_command(arguments: list[str], report: Path) -> list[str]:
    return warm_cli.command("compare", *arguments, "-o", f"json={report}")


def _answer(code: int, report: Path, log: str) -> Answer:
    if code not in (0, 1, 2, 4) or not report.exists():
        raise RuntimeError(f"no answer, exit {code}: {log[-800:]}")
    return Answer(code, json.loads(report.read_text(encoding="utf-8")))


def reserialize(snapshot: Path, output: Path) -> Path:
    """Load a stored snapshot and store it again."""
    from abicheck.serialization import load_snapshot, save_snapshot

    save_snapshot(load_snapshot(snapshot), output)
    return output
