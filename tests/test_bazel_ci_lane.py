# SPDX-License-Identifier: Apache-2.0
"""The Bazel cases run in one CI job, on the current Bazel major."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from scripts import verify

ROOT = Path(__file__).resolve().parents[1]


def test_bazel_runs_in_its_own_job_on_the_current_major() -> None:
    """The shards leave the Bazel cases out, so this job must select them, and
    its version must float within one major instead of ageing on a pin."""
    workflow = (ROOT / ".github/workflows/integration.yml").read_text(encoding="utf-8")
    job = yaml.safe_load(workflow)["jobs"]["bazel"]
    steps = {step.name: step for step in verify.STEPS}

    assert re.fullmatch(r"\d+\.x", job["env"]["USE_BAZEL_VERSION"])
    assert any("--only bazel " in step.get("run", "") for step in job["steps"])
    assert "not bazel" in " ".join(steps["integration"].cmd)
    assert "not bazel" not in " ".join(steps["bazel"].cmd)
