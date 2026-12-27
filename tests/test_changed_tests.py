# SPDX-License-Identifier: Apache-2.0
"""``scripts/changed_tests.py``: a gate skips only what the base already passed."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import audit_test_quality, changed_tests

WEAK = "def test_nothing():\n    value = 1\n"


def _git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(
        ["git", "-C", str(root), *identity, "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("tests/test_old.py", "tests/test_new.py", "scripts/rule.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("X = 1\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    monkeypatch.setenv(changed_tests.ENV, "1")
    monkeypatch.setenv("ARCHITECTURE_BASE", "HEAD")
    return tmp_path


def _read(root: Path) -> list[str]:
    files = changed_tests.to_read((root / "tests").glob("*.py"), root)
    return [file.name for file in files]


def test_only_the_changed_files_are_read(repo: Path) -> None:
    (repo / "tests/test_new.py").write_text("X = 2\n")
    assert _read(repo) == ["test_new.py"]
    _git(repo, "commit", "-qam", "change")
    assert changed_tests.changed_paths(repo) is None, "nothing differs: read all"


@pytest.mark.parametrize("why", ["rule", "base", "off", "no base"])
def test_every_file_is_read_when_the_base_says_nothing(
    repo: Path, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / "tests/test_new.py").write_text("X = 2\n")
    if why == "rule":
        (repo / "scripts/rule.py").write_text("X = 2\n")
    elif why == "base":
        monkeypatch.setenv("ARCHITECTURE_BASE", "0" * 40)
    elif why == "off":
        monkeypatch.setenv(changed_tests.ENV, "")
    else:
        monkeypatch.delenv("ARCHITECTURE_BASE")
    assert _read(repo) == ["test_new.py", "test_old.py"]


def test_the_quality_gate_judges_a_changed_file_and_its_baseline(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new finding still fails, a removed one is still stale, and an entry of an
    unread file is neither."""
    monkeypatch.setattr(audit_test_quality, "ROOT", repo)
    baseline = repo / "baseline.json"
    baseline.write_text(
        '{"no_assert": ["tests/test_old.py::test_kept", "tests/test_new.py::test_gone"]}'
    )
    monkeypatch.setattr(audit_test_quality, "_base_baseline", lambda base: None)
    (repo / "tests/test_new.py").write_text(WEAK)
    args = ["--check", "--tests-dir", str(repo / "tests"), "--baseline", str(baseline)]
    assert audit_test_quality.main(args) == 1
    out = capsys.readouterr().out
    assert "NEW: tests/test_new.py::test_nothing" in out
    assert "still baselined (run --update): tests/test_new.py::test_gone" in out
    assert "test_old.py" not in out
