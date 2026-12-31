# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Ask the preprocessor first whether a header set can parse at all.

The search for headers that do not compile asks dozens of times, and for most of
them the answer is an ``#include`` nothing provides: an optional dependency that
is not installed. The preprocessor gives that answer, with the same diagnostic,
without parsing what comes before it: 0.5 s against 8.5 s for Intel SVS.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from subprocess import CompletedProcess

__all__ = ["run_clang_probe", "run_missing_include_first"]

_Finished = CompletedProcess[str]


def run_clang_probe(
    command: list[str], run: Callable[[list[str]], _Finished]
) -> _Finished:
    """:func:`run_missing_include_first` for a clang syntax check, whose last
    argument is its input."""
    kept = [arg for arg in command[:-1] if arg != "-fsyntax-only"]
    preprocess = [*kept, "-E", "-o", os.devnull, command[-1]]
    return run_missing_include_first(command, preprocess, run)


def run_missing_include_first(
    command: list[str],
    preprocess: list[str] | None,
    run: Callable[[list[str]], _Finished],
) -> _Finished:
    """How *command* ends, for a caller that needs only that.

    *preprocess* is the same command without the parse, or ``None`` to parse at
    once. Any other outcome of it than a missing file says nothing."""
    if preprocess is not None:
        first = run(preprocess)
        if first.returncode and "file not found" in (first.stderr or ""):
            return first
    return run(command)
