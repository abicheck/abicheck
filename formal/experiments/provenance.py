# SPDX-License-Identifier: Apache-2.0
"""Record the tools and actual compiler/checker invocations of a collection."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from importlib import metadata
from pathlib import Path
from typing import Any

from formal.experiments.certificates import encode

_active: ContextVar[list[list[str]] | None] = ContextVar("commands", default=None)
_installed = False
MANIFEST = "collection.json"


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _record(event: str, args: tuple[Any, ...]) -> None:
    commands = _active.get()
    if commands is None or event != "subprocess.Popen":
        return
    argv = args[1]
    if not isinstance(argv, (list, tuple)) or not argv:
        return
    if Path(str(argv[0])).name in {
        "gcc",
        "clang",
        "g++",
        "clang++",
        "abicheck",
    } or list(argv[1:3]) == ["-m", "abicheck"]:
        commands.append(list(map(str, argv)))


def inventory(path: Path) -> dict[str, str]:
    return {
        p.name: digest(p)
        for p in sorted(path.iterdir())
        if p.is_file() and p.name != MANIFEST
    }


@contextmanager
def capture(
    path: Path, fragment: str, compiler: str, limit: int | None = None
) -> Iterator[None]:
    # Python audit hooks cannot be removed. Install once and collect only
    # explicit tool invocations in this context, never environment variables.
    global _installed
    if not _installed:
        sys.addaudithook(_record)
        _installed = True
    commands: list[list[str]] = []
    token = _active.set(commands)
    try:
        yield
    finally:
        _active.reset(token)
    root = Path(__file__).resolve().parents[2]
    revision = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    packages = {
        d.metadata["Name"]: d.version
        for d in metadata.distributions()
        if d.metadata.get("Name")
    }
    tools = {
        name: digest(Path(exe))
        for name in (compiler, "abicheck", "castxml")
        if (exe := shutil.which(name))
    }
    sources = {
        str(p.relative_to(root)): digest(p)
        for parent in ("abicheck", "formal/experiments")
        for p in (root / parent).rglob("*.py")
    }
    manifest = dict(
        schema=1,
        fragment=fragment,
        compiler=compiler,
        limit=limit,
        revision=revision,
        source_sha256=hashlib.sha256(encode(sources)).hexdigest(),
        python=sys.version,
        packages=packages,
        tools=tools,
        commands=commands,
        files=inventory(path),
    )
    (path / MANIFEST).write_bytes(encode(manifest))


def verify(path: Path, fragment: str, compiler: str, limit: int | None) -> str:
    manifest = path / MANIFEST
    raw = manifest.read_bytes()
    d = json.loads(raw)
    if raw != encode(d) or (d["schema"], d["fragment"], d["compiler"], d["limit"]) != (
        1,
        fragment,
        compiler,
        limit,
    ):
        raise ValueError("collection identity mismatch")
    if not d["files"] or d["files"] != inventory(path):
        raise ValueError("collection files changed")
    if (
        not d["tools"].get(compiler)
        or not d["packages"].get("abicheck")
        or not d["source_sha256"]
    ):
        raise ValueError("missing tool identity")
    if not any(
        Path(cmd[0]).name == compiler and "-shared" in cmd for cmd in d["commands"]
    ):
        raise ValueError("missing compiler command")
    return hashlib.sha256(raw).hexdigest()
