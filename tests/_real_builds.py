# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Build two real source trees and run ``abicheck compare`` on them.

Shared by the ``test_change_kind_real_*`` modules, whose tables name one tree
per side and the change kinds the pair must produce.
"""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from tests._explanation_checks import explanation_problems

#: Only Homebrew-style and Debian-style installs put this one off PATH.
_LD64 = ("ld64.lld", "/usr/lib/llvm-18/bin/ld64.lld", "/usr/lib/llvm-19/bin/ld64.lld")


@dataclass(frozen=True)
class Tree:
    """Files of one side, and the commands (no shell) that build them in place."""

    files: dict[str, str] = field(default_factory=dict)
    commands: tuple[str, ...] = ()

    def build(self, root: Path) -> Path:
        for name, text in self.files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for command in self.commands:
            built = subprocess.run(
                shlex.split(command),
                cwd=root,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert built.returncode == 0, f"{command}\n{built.stderr}"
        return root


@dataclass(frozen=True)
class Pair:
    old: Tree
    new: Tree
    #: The compared file in each tree. ``""`` compares the directories.
    artifact: str = "l.so"
    #: The new side's file, when a rename is the change.
    new_artifact: str | None = None
    #: Extra arguments; ``{old}`` and ``{new}`` are the tree roots.
    args: tuple[str, ...] = ()
    #: Programs the build runs. The case skips when one is missing.
    needs: tuple[str, ...] = ()


def ld64() -> str:
    return next((p for p in _LD64 if shutil.which(p)), _LD64[0])


def case(*kinds: str, id: str | None = None, **pair: Any) -> Any:
    return pytest.param(kinds, Pair(**pair), id=id or kinds[0])


def _kinds(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        if isinstance(node.get("kind"), str):
            yield node["kind"]
        for value in node.values():
            yield from _kinds(value)
    elif isinstance(node, list):
        for value in node:
            yield from _kinds(value)


def run_compare(args: Sequence[str]) -> dict[str, Any]:
    result = CliRunner().invoke(main, ["compare", *args, "-o", "json=-"])
    assert result.exit_code in (0, 1, 2, 4, 8), result.output
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def require(*programs: str) -> None:
    missing = [p for p in programs if shutil.which(p) is None]
    if missing:
        pytest.skip(f"needs {', '.join(missing)}")


def compare_pair(pair: Pair, tmp: Path) -> dict[str, Any]:
    require(*pair.needs)
    old, new = tmp / "old", tmp / "new"
    old.mkdir()
    new.mkdir()
    pair.old.build(old)
    pair.new.build(new)
    new_artifact = pair.artifact if pair.new_artifact is None else pair.new_artifact
    extra = [a.format(old=old, new=new) for a in pair.args]
    return run_compare([str(old / pair.artifact), str(new / new_artifact), *extra])


def check(report: dict[str, Any], kinds: Sequence[str]) -> None:
    """The report carries every kind and explains each finding it lists."""
    seen = set(_kinds(report))
    assert set(kinds) <= seen, sorted(seen)
    problems = explanation_problems(report)
    for library in report.get("libraries") or ():
        problems += explanation_problems(library)
    assert not problems, "\n".join(problems)
