#!/usr/bin/env python3
"""The real-compiler SYCL lane: run the ``sycl`` tests, then check the floor.

Runs the ``integration and sycl`` tests of ``tests/test_sycl_icpx.py`` and
``tests/test_sycl_acpp.py`` with ``ABICHECK_EDIT_CORPUS_COVERAGE_DIR`` set, so
each judged edit writes its ``sycl``-tier coverage cell, then checks those
cells against ``verified_floor["sycl"]`` in ``abiforge/coverage_ledger.json``.
A kind a real compiler build verified before and no longer does fails the
lane, as a failing test does. Extra arguments go to pytest.

Raise the floor from such a run with
``python -m abiforge.coverage report DIR --raise-floor sycl``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

TESTS = ("tests/test_sycl_icpx.py", "tests/test_sycl_acpp.py")


def main(argv: list[str]) -> int:
    with tempfile.TemporaryDirectory(prefix="sycl-coverage-") as cells:
        env = {**os.environ, "ABICHECK_EDIT_CORPUS_COVERAGE_DIR": cells}
        pytest = [sys.executable, "-m", "pytest", *TESTS, "-m", "integration and sycl"]
        tests = subprocess.run([*pytest, *argv], env=env, check=False).returncode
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
    floor = report.returncode
    return tests or floor


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
