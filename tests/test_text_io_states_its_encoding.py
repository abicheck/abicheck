# SPDX-License-Identifier: Apache-2.0
"""abicheck's own text files are UTF-8 on every host.

A read or write with no ``encoding`` follows the host's locale: ``cp1252`` on
Windows. The Linux lanes cannot see that, so the shape itself is refused, and
one public reader is run under a locale that is not UTF-8.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_NAMES = ["libé", "библиотека", "lib\U0001f600"]


def _unstated(*targets: str | Path) -> subprocess.CompletedProcess[str]:
    # A preview rule. On the command line, so that no other rule changes.
    flags = ("--isolated", "--preview", "--select", "PLW1514")
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", *flags, *targets],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.repo_scan
def test_text_io_states_its_encoding() -> None:
    result = _unstated("abicheck", "abiforge", "scripts")
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_scan_sees_an_unstated_encoding(tmp_path: Path) -> None:
    source = tmp_path / "m.py"
    source.write_text(
        "from pathlib import Path\nPath('a').read_text()\n", encoding="utf-8"
    )
    assert _unstated(source).returncode == 1


@pytest.mark.parametrize("name", _NAMES)
def test_aggregate_reads_a_report_alike_under_any_locale(
    tmp_path: Path, name: str
) -> None:
    report = {"verdict": "NO_CHANGE", "library": name, "changes": []}
    text = json.dumps(report, ensure_ascii=False)
    (tmp_path / "report-a.json").write_text(text, encoding="utf-8")
    code = (
        "import sys; from pathlib import Path\n"
        "from abicheck.workflows.aggregate.load import _load_report_file\n"
        "print(ascii(_load_report_file(Path(sys.argv[1]), prefix='report-')))"
    )
    answers = []
    for utf8 in ("1", "0"):
        env = os.environ | {"PYTHONUTF8": utf8, "PYTHONCOERCECLOCALE": "0"}
        env |= {"LC_ALL": "C"}
        answers.append(
            subprocess.run(
                [sys.executable, "-c", code, str(tmp_path / "report-a.json")],
                capture_output=True,
                check=True,
                env=env,
            ).stdout
        )
    assert answers[0] == answers[1]
    assert b"unreadable" not in answers[0]
