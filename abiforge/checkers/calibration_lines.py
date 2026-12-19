# SPDX-License-Identifier: Apache-2.0
"""Executed Python lines for the L2 checker comparison in a fresh process.

Measure functions in the detector, comparison and policy paths on the calling
thread. Exclude module/class initialization, extraction and native subprocesses.
Compare unions across a campaign to avoid attributing shared cache warmup to
a single input. Line-set equality alone says nothing about branch coverage.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import cache
from inspect import CO_OPTIMIZED
from pathlib import Path
from types import FrameType
from typing import Any

import abicheck

_PACKAGE = Path(abicheck.__file__).parent
_Trace = Callable[[FrameType, str, object], Any]


@contextmanager
def trace_checker() -> Iterator[dict[str, set[int]]]:
    """Collect repository-relative source locations without replacing a debugger."""
    if sys.gettrace() is not None:
        raise RuntimeError(
            "checker line tracing requires a process without an active trace hook"
        )
    lines: dict[str, set[int]] = {}

    @cache
    def hook(filename: str) -> _Trace | None:
        path = Path(filename)
        if path.suffix != ".py" or not path.is_relative_to(_PACKAGE):
            return None
        relative = path.relative_to(_PACKAGE)
        if relative.parts[0] not in {"compare", "policy"} and not (
            len(relative.parts) == 1
            and path.name.startswith(("checker", "detector", "diff_", "classify.py"))
        ):
            return None
        key = f"abicheck/{relative.as_posix()}"
        seen: set[int] = set()

        def record(frame: FrameType, event: str, arg: object) -> _Trace:
            if event == "line":
                if not seen:
                    lines[key] = seen
                seen.add(frame.f_lineno)
            return record

        return record

    def dispatch(frame: FrameType, event: str, arg: object) -> _Trace | None:
        code = frame.f_code
        if code.co_flags & CO_OPTIMIZED:
            return hook(code.co_filename)
        return None

    sys.settrace(dispatch)
    try:
        yield lines
        if sys.gettrace() is not dispatch:
            raise RuntimeError("checker line tracing was interrupted")
    finally:
        if sys.gettrace() is dispatch:
            sys.settrace(None)
