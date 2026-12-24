"""Run several ``scripts/verify.py`` steps at the same time (``--jobs``).

Each step is its own ``verify.py --only <step>`` process, so a step behaves
exactly as it does alone, and its result is the check its own receipt states.
Output is held back and printed in one piece when the step ends, under the
same ``=== <step>: passed (Ns) ===`` line as a serial run; a line at the start
names each step, so a job cut off half-way still shows what was running.

A leaf module with no import back into ``verify.py``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

VERIFY = Path(__file__).resolve().with_name("verify.py")


class Step(Protocol):
    """What this module reads of ``verify.Step``."""

    @property
    def name(self) -> str: ...


RunStep = Callable[..., dict[str, object]]

#: Steps that get the machine to themselves, after the others: ``repo-facts``
#: already runs one collector per core under a per-collector time limit, and
#: the other two assert on measured time.
ALONE = frozenset({"repo-facts", "complexity-bench", "slow-perf"})


def _run_apart(name: str, argv: Sequence[str], folder: Path) -> dict[str, object]:
    receipt = folder / f"{name}.json"
    print(f"--- {name}: started", flush=True)
    proc = subprocess.run(
        [*argv, "--only", name, "--json", str(receipt)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    # Written whole, by one call: two steps that end together stay apart.
    sys.stdout.write(proc.stdout.decode("utf-8", "backslashreplace"))
    sys.stdout.flush()
    try:
        checks = json.loads(receipt.read_text(encoding="utf-8"))["checks"]
        return {**checks[0]} if len(checks) == 1 else _lost(name, proc.returncode)
    except (OSError, ValueError, KeyError):
        return _lost(name, proc.returncode)


def _lost(name: str, returncode: int) -> dict[str, object]:
    """A step whose process ended without a result has failed."""
    print(f"=== {name}: failed (no result; exit {returncode}) ===", flush=True)
    return {
        "name": name,
        "status": "failed",
        "duration_s": 0.0,
        "returncode": returncode,
    }


def run_steps(
    steps: Sequence[Step], args: argparse.Namespace, run_here: RunStep
) -> list[dict[str, object]]:
    """The result of every step, in the order of *steps*: at most ``args.jobs``
    at a time as processes of their own, then the :data:`ALONE` ones here."""
    if args.jobs < 2:
        return [run_here(step, args.junit_dir) for step in steps]
    argv = [sys.executable, str(VERIFY), "--profile", args.profile]
    if args.junit_dir:
        argv += ["--junit-dir", args.junit_dir]
    done: dict[str, dict[str, object]] = {}
    with tempfile.TemporaryDirectory(prefix="abicheck-verify-") as tmp:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            started = {
                step.name: pool.submit(_run_apart, step.name, argv, Path(tmp))
                for step in steps
                if step.name not in ALONE
            }
            done.update((name, future.result()) for name, future in started.items())
    for step in steps:
        if step.name in ALONE:
            done[step.name] = run_here(step, args.junit_dir)
    return [done[step.name] for step in steps]
