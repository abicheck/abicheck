"""Semantic edits accumulate at the current generation until release preparation."""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.storage import generation_scope as scope
from scripts import record_generation_fingerprints as script
from tests._generation_axis_patch import patch_generation_axis


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scope, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(scope, "RECORD_PATH", tmp_path / "generation_fingerprints.json")
    monkeypatch.setattr(scope, "scope_files", lambda axis: [f"{axis}.py"])
    for axis in ("extractor", "resolver", "source"):
        patch_generation_axis(monkeypatch, f"{axis.upper()}_GENERATION", 85)
        (tmp_path / f"{axis}.py").write_text("# initial source\n", encoding="utf-8")
        assert _record(axis, "--no-semantic-change", "initial source") == 0
    return tmp_path


def _record(axis: str, mode: str, reason: str) -> int:
    return script.main(["--axis", axis, mode, "--reason", reason])


def test_two_semantic_edits_use_one_release_bump(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert script.main(["--check-release"]) == 0
    source = repo / "extractor.py"
    for i in (1, 2):
        source.write_text(f"facts = {i}\n", encoding="utf-8")
        assert _record("extractor", "--defer-to-release", f"change {i}") == 0
        entry = scope.load_record()["extractor"]
        assert entry["generation"] == 85
        assert entry["reason"] == f"change {i}"
        assert entry["pending_release"] is True

    source.write_text("facts = 2  # comment\n", encoding="utf-8")
    assert _record("extractor", "--no-semantic-change", "comment") == 0
    assert scope.load_record()["extractor"]["pending_release"] is True
    assert script.main(["--check-release"]) == 1
    assert (
        "extractor: semantic changes pending at generation 85"
        in capsys.readouterr().err
    )

    patch_generation_axis(monkeypatch, "EXTRACTOR_GENERATION", 86)
    assert script.main(["--axis", "extractor", "--bump"]) == 0
    record = scope.load_record()
    assert record["extractor"]["generation"] == 86
    assert "pending_release" not in record["extractor"]
    assert record["resolver"]["generation"] == record["source"]["generation"] == 85
    assert script.main(["--check-release"]) == 0
    patch_generation_axis(monkeypatch, "EXTRACTOR_GENERATION", 87)
    assert script.main(["--axis", "extractor", "--bump"]) == 2
    assert scope.load_record() == record


@pytest.mark.parametrize("axis", ["extractor", "resolver", "source"])
def test_release_rejects_drift_on_any_axis(
    repo: Path, capsys: pytest.CaptureFixture[str], axis: str
) -> None:
    (repo / f"{axis}.py").write_text("facts = 2\n", encoding="utf-8")
    assert script.main(["--check-release"]) == 1
    assert f"{axis}: fingerprint does not match the source" in capsys.readouterr().err


def test_defer_requires_a_reason_and_the_current_generation(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = scope.load_record()
    assert _record("extractor", "--defer-to-release", "") == 2
    patch_generation_axis(monkeypatch, "EXTRACTOR_GENERATION", 86)
    assert _record("extractor", "--defer-to-release", "changed facts") == 2
    assert scope.load_record() == before
