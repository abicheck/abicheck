# SPDX-License-Identifier: Apache-2.0
"""A probe answers from the preprocessor only when that settles the parse."""

from __future__ import annotations

import shutil
import subprocess
from subprocess import CompletedProcess

import pytest

from abicheck.extract.headers.castxml.preprocessed_text import preprocess_command
from abicheck.extract.missing_include_probe import (
    run_clang_probe,
    run_missing_include_first,
)

_MISSING = "a.h:1:10: fatal error: 'fmt/core.h' file not found\n"
_OTHER = "a.h:1:2: error: configure first\n"


def _runner(preprocessor: tuple[int, str], seen: list[list[str]]):
    def run(command: list[str]) -> CompletedProcess[str]:
        seen.append(command)
        code, text = preprocessor if "-E" in command else (3, "parsed")
        return CompletedProcess(command, code, "", text)

    return run


@pytest.mark.parametrize(
    ("preprocessor", "answer"),
    [
        ((1, _MISSING), (1, _MISSING)),
        ((1, _OTHER), (3, "parsed")),
        ((0, ""), (3, "parsed")),
        # A warning that names a file does not fail the run.
        ((0, _MISSING), (3, "parsed")),
        ((-9, ""), (3, "parsed")),
    ],
)
def test_only_a_missing_file_skips_the_parse(preprocessor, answer) -> None:
    for probe in (
        lambda run: run_clang_probe(["clang", "-fsyntax-only", "a.h"], run),
        lambda run: run_missing_include_first(["cx", "a.h"], ["cx", "-E", "a.h"], run),
    ):
        seen: list[list[str]] = []
        done = probe(_runner(preprocessor, seen))
        assert (done.returncode, done.stderr) == answer
        assert len(seen) == (1 if answer[1] == _MISSING else 2)


def test_without_a_preprocessor_command_only_the_parse_runs() -> None:
    seen: list[list[str]] = []
    run_missing_include_first(["cx", "a.h"], None, _runner((1, _MISSING), seen))
    assert seen == [["cx", "a.h"]]


def _run(command: list[str]) -> CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize(
    "tool",
    # The marker asks for CastXML and GCC, which the clang cases do not need.
    ["clang", pytest.param("castxml", marks=pytest.mark.integration)],
)
@pytest.mark.parametrize(
    ("text", "parses"),
    [
        ("int f(int);\n", True),
        ('#include "gone.h"\n', False),
        ('#if __has_include("gone.h")\n#include "gone.h"\n#endif\nint x;\n', True),
        ("#error no\n", False),
        ("int f(;\n", False),
    ],
)
def test_a_probe_ends_as_the_parse_does(tmp_path, tool, text, parses) -> None:
    """Oracle: the exit status and the diagnostic of the full command."""
    if shutil.which(tool) is None:
        pytest.skip(f"{tool} not installed")
    header = tmp_path / "a.hpp"
    header.write_text(text)
    if tool == "clang":
        command = ["clang", "-x", "c++", "-fsyntax-only", str(header)]
        done = run_clang_probe(command, _run)
    else:
        out = str(tmp_path / "a.xml")
        command = [tool, "--castxml-output=1", "-o", out, "-x", "c++", str(header)]
        done = run_missing_include_first(command, preprocess_command(command), _run)
    full = _run(command)
    assert (done.returncode == 0) == (full.returncode == 0) == parses
    first = [
        next((x for x in r.stderr.splitlines() if "error:" in x), "")
        for r in (done, full)
    ]
    assert first[0] == first[1]
