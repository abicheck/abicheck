# SPDX-License-Identifier: Apache-2.0
"""Which test files a gate that judges each test file by itself has to read.

Such a gate finds in an unchanged file what it found on the base revision, so a
pull request asks it about the changed files alone. ``ABICHECK_CHANGED_TESTS_ONLY=1``
turns that on, with ``ARCHITECTURE_BASE`` as the base; a push to ``main`` sets
no such variable and reads every file. A change under ``scripts/`` can change the
rule itself, so it reads every file too, and so does a difference that git cannot
tell.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

ENV = "ABICHECK_CHANGED_TESTS_ONLY"
ROOT = Path(__file__).resolve().parent.parent


def changed_paths(root: Path = ROOT) -> frozenset[str] | None:
    """The paths that differ from the base; ``None`` to read every file."""
    base = os.environ.get("ARCHITECTURE_BASE")
    if os.environ.get(ENV) != "1" or not base:
        return None
    diff = subprocess.run(
        ["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", base],
        capture_output=True,
        text=True,
        check=False,
    )
    paths = frozenset(path for path in diff.stdout.split("\0") if path)
    if diff.returncode or not paths or any(p.startswith("scripts/") for p in paths):
        return None
    return paths


def to_read(files: Iterable[Path], root: Path = ROOT) -> list[Path]:
    """*files*, sorted, without those that this run need not read. A file outside
    *root*, as a gate's own tests pass, is always read."""
    changed = changed_paths(root)
    return [
        file
        for file in sorted(files)
        if changed is None
        or not file.is_relative_to(root)
        or file.relative_to(root).as_posix() in changed
    ]


def baseline_to_check(
    baseline: dict[str, set[str]], root: Path = ROOT
) -> dict[str, set[str]]:
    """*baseline* (rule -> ``file::test``) without the files :func:`to_read` leaves
    out: this run cannot tell whether their entries still hold."""
    changed = changed_paths(root)
    if changed is None:
        return baseline
    return {
        rule: {key for key in keys if key.partition("::")[0] in changed}
        for rule, keys in baseline.items()
    }
