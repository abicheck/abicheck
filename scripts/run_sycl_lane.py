#!/usr/bin/env python3
"""The real-compiler SYCL lane: run the ``sycl`` tests, then check the floor.

Runs the real-compiler integration tests with
``ABICHECK_EDIT_CORPUS_COVERAGE_DIR`` set, so
each judged edit writes its ``sycl``-tier coverage cell, then checks those
cells against ``verified_floor["sycl"]`` in ``abiforge/coverage_ledger.json``.
A kind a real compiler build verified before and no longer does fails the
lane, as a failing test does. A pull request runs one part of the edits
(``ABICHECK_TEST_SLICE``), which cannot reach the floor, so only a whole run is
held to it. Extra arguments go to pytest.

Raise the floor from such a run with
``python -m abiforge.coverage report DIR --raise-floor sycl``.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = (
    "tests/test_sycl_icpx.py",
    "tests/test_sycl_builtin_storage_icpx.py",
    "tests/test_sycl_acpp.py",
    "tests/test_sycl_rev13.py",
    "tests/test_sycl_surface_goal.py",
    "tests/test_sycl_evolution.py",
)
# verify.py's isolated launcher: under ``-I`` a repository-root ``pytest.py``
# cannot shadow the installed pytest.
_MODULE_RUNNER = Path(__file__).resolve().with_name("run_isolated_module.py")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="Unrecognized arguments (-n auto, --junitxml=FILE, ...) go to pytest.",
    )
    _, pytest_args = parser.parse_known_args(argv)
    with tempfile.TemporaryDirectory(prefix="sycl-coverage-") as cells:
        env = {**os.environ, "ABICHECK_EDIT_CORPUS_COVERAGE_DIR": cells}
        pytest = [sys.executable, "-I", str(_MODULE_RUNNER), "pytest", *TESTS]
        pytest += ["-m", "integration and sycl", *pytest_args]
        tests = subprocess.run(pytest, env=env, check=False).returncode
        if os.environ.get("ABICHECK_TEST_SLICE"):
            return tests
        report = subprocess.run(
            [
                sys.executable,
                "-m",
                "abiforge.coverage",
                "report",
                cells,
                "--check-floor",
                "sycl",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    # The report is the whole ledger table; the floor drops are its ::error:: lines.
    for line in (report.stdout + report.stderr).splitlines():
        if line.startswith("::error::"):
            print(line, file=sys.stderr)
    if report.returncode and report.stderr:
        for line in report.stderr.splitlines():
            if not line.startswith("::error::"):
                print(line, file=sys.stderr)
    return tests or report.returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
