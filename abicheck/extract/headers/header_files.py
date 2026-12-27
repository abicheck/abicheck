# SPDX-License-Identifier: Apache-2.0
"""Which public headers a release has, and what each one brings with it.

A client names a file in ``#include``, and uses what that file includes in
turn. Neither is a declaration, so both are recorded by themselves: a header
that is gone, or no longer brings another, rejects a client although every
declaration is still there.
"""

from __future__ import annotations

import os
import re
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path

from ...model.public_macro_values import HEADER_FILE_PREFIX, REACHED_FILE_PREFIX

__all__ = ["file_includes", "header_entries", "include_targets"]

_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.DOTALL)
_DIRECTIVE = re.compile(r"\s*#\s*(\w+)\s*(.*)")
_TARGET = re.compile(r"[<\"]([^>\"]+)[>\"]")


def include_targets(source: str) -> list[str]:
    """What a header includes; ``?`` precedes a name the client's macros decide.

    A test that spans the file is its include guard, and ``__cplusplus`` is not
    the client's to define."""
    text = _COMMENT.sub(
        lambda m: m[0] if m[0][0] == '"' else " ", source.replace("\\\n", "")
    )
    found: list[tuple[str, tuple[int, ...]]] = []
    #: The open tests, and the number of the first line each one covers.
    tests: list[int] = []
    language: set[int] = set()
    spans: set[int] = set()
    lines = [line for line in text.splitlines() if line.strip()]
    lines = [x for x in lines if not re.fullmatch(r"\s*#\s*pragma\s+once\s*", x)]
    for at, line in enumerate(lines):
        match = _DIRECTIVE.match(line)
        if match is None:
            continue
        op, rest = match.groups()
        if op.startswith("if"):
            tests.append(at)
            if rest.strip() in ("__cplusplus", "defined(__cplusplus)"):
                language.add(at)
        elif op == "endif" and tests:
            opened = tests.pop()
            if opened == 0 and at == len(lines) - 1:
                spans.add(opened)
        elif op == "include" and (target := _TARGET.match(rest)):
            found.append((target[1], tuple(tests)))
    out: dict[str, None] = {}
    for name, under in found:
        open_ = all(at in language or at in spans for at in under)
        out[name if open_ else "?" + name] = None
    return list(out)


def file_includes(
    reached: Iterable[str], given: Collection[str]
) -> dict[str, list[str]]:
    """Path -> what it includes, for each header given or reached. One that was
    only reached starts with an empty name."""
    out: dict[str, list[str]] = {}
    for path in dict.fromkeys([*given, *reached]):
        try:
            source = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out[path] = [*([] if path in given else [""]), *include_targets(source)]
    return out


def _spelled(path: str, dirs: Collection[tuple[str, ...]]) -> str:
    """*path* as a client includes it: below the public root that holds it."""
    parts = Path(path).parts
    names = [p for p in parts if p != os.sep]
    for segs in sorted(dirs, key=len, reverse=True):
        if tuple(names[: len(segs)]) == tuple(segs) and len(names) > len(segs):
            return "/".join(names[len(segs) :])
    return names[-1]


def header_entries(
    files: Mapping[str, list[str]], dirs: Collection[tuple[str, ...]]
) -> dict[str, str]:
    """The inventory entries of the public headers in *files*."""
    out = {}
    for path, includes in sorted(files.items()):
        only_reached = includes[:1] == [""]
        prefix = REACHED_FILE_PREFIX if only_reached else HEADER_FILE_PREFIX
        out[prefix + _spelled(path, dirs)] = "\n".join(includes[only_reached:])
    return out
