"""Build and inspect a named C++ module interface with GCC or Clang."""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from pathlib import Path

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.run.single_factors import run


def compile_interface(
    root: Path,
    source: Path,
    module: str,
    standard: str,
    compiler: str,
    *,
    imports: Sequence[str] = (),
    output: str = "provider",
) -> list[str]:
    flag = f"-std={standard}"
    object_file = f"{output}.o"
    if "clang" in run([compiler, "--version"], root).stdout.lower():
        pcm = root / f"{output}.pcm"
        flags = [flag, *imports]
        run(
            [
                compiler,
                *flags,
                "-pedantic-errors",
                "-fPIC",
                "--precompile",
                source,
                "-o",
                pcm,
            ],
            root,
        )
        run([compiler, *flags, "-fPIC", "-c", pcm, "-o", object_file], root)
        return [*flags, f"-fmodule-file={module}={pcm}"]
    flags = [flag, "-fmodules-ts"]
    run(
        [
            compiler,
            *flags,
            "-pedantic-errors",
            "-fPIC",
            "-x",
            "c++",
            "-c",
            source,
            "-o",
            object_file,
        ],
        root,
    )
    return flags


def capture_interface(
    root: Path,
    source: Path,
    library: Path,
    standard: str,
    *,
    imports: Sequence[str] = (),
) -> Path:
    snap = snapshot(
        library,
        [source],
        version="1",
        is_cxx=True,
        backend="clang",
        gcc_options=shlex.join([f"-std={standard}", *imports]),
    )
    if not snap.from_headers or snap.ast_producer != "clang":
        raise ValueError(f"{root}: Clang header data unavailable")
    path = root / "snapshot.json"
    save_snapshot(snap, path)
    return path
