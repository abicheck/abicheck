# SPDX-License-Identifier: Apache-2.0
"""Exercise the public runner with an upstream and a fork with different tags."""

from __future__ import annotations

import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ACTION = Path(__file__).resolve().parents[1] / "actions/check-libraries"
RUN = ACTION / "check.py"
select_release = runpy.run_path(str(RUN))["select_release"]


@pytest.mark.parametrize("prefix", ["", "v"])
def test_peel_tags_and_ignore_unreachable_and_unstable_releases(prefix: str) -> None:
    tags = f"""outside\trefs/tags/9.0.0
new\trefs/tags/2.0.0-rc1
annotated\trefs/tags/{prefix}1.2.3
base\trefs/tags/{prefix}1.2.3^{{}}
old\trefs/tags/1.2.2"""
    history = "new\nbase\nold"
    assert select_release(tags, history, "previous-release") == (
        prefix + "1.2.3",
        "base",
    )
    assert select_release(tags, history, "1.2.2") == ("1.2.2", "old")
    for requested in ("2.0.0-rc1", "9.0.0", "1.2", "missing"):
        with pytest.raises(ValueError, match="No reachable"):
            select_release(tags, history, requested)


def test_ambiguous_release_requires_explicit_tag() -> None:
    tags = "same\trefs/tags/1.0.0\nsame\trefs/tags/v1.0.0"
    with pytest.raises(ValueError, match="Ambiguous"):
        select_release(tags, "same", "previous-release")
    assert select_release(tags, "same", "v1.0.0") == ("v1.0.0", "same")


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


@pytest.fixture
def fork(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "checkout"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.name", "Example")
    git(root, "config", "user.email", "test@example.org")
    git(root, "config", "commit.gpgsign", "false")
    for idx, symbol in enumerate(("older", "removed", "replacement", "replacement")):
        (root / "lib.c").write_text(f"void {symbol}(void) {{}}\n")
        git(root, "add", ".")
        git(root, "commit", "--allow-empty", "-qm", str(idx))
        if idx < 2:
            git(root, "tag", f"1.0.{idx}")
    (tmp_path / "upstream").mkdir()
    git(root, "clone", "-q", "--bare", ".", str(tmp_path / "upstream/project.git"))
    git(root, "tag", "-d", "1.0.1")
    git(root, "tag", "2.0.0", "HEAD^")
    meta = yaml.safe_load((ACTION / "action.yml").read_text())
    for key, value in meta["runs"]["steps"][2]["env"].items():
        if value.startswith("${{ inputs."):
            name = value.removeprefix("${{ inputs.").removesuffix(" }}")
            monkeypatch.setenv(key, meta["inputs"][name].get("default", ""))
        else:
            monkeypatch.setenv(key, "")
    monkeypatch.setenv("INPUT_REPOSITORY", "upstream/project")
    monkeypatch.setenv("GITHUB_SERVER_URL", tmp_path.as_uri())
    monkeypatch.setenv("ABICHECK_CTX_TESTED_SHA", git(root, "rev-parse", "HEAD"))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    monkeypatch.chdir(root)
    return root


def test_upstream_only_and_tag_push(
    fork: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resolve = runpy.run_path(str(RUN))["baseline"]
    head = git(fork, "rev-parse", "HEAD")
    parent = git(fork, "rev-parse", "HEAD^")
    assert resolve(head, "") == ("1.0.1", git(fork, "rev-parse", "HEAD^^"))
    monkeypatch.setenv("INPUT_REPOSITORY", "")
    git(fork, "remote", "add", "origin", str(fork))
    git(fork, "tag", "3.0.0")
    assert resolve(head, "") == ("2.0.0", parent)
    assert resolve(head, parent) == ("2.0.0", parent)
    monkeypatch.setenv("INPUT_BASELINE", "pr-base")
    assert resolve(head, parent) == (parent, parent)
    with pytest.raises(ValueError, match="requires"):
        resolve(head, "")
    with pytest.raises(ValueError, match="first parent"):
        resolve(head, git(fork, "rev-parse", "HEAD^^"))


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux", reason="requires a native Linux ELF toolchain"
)
@pytest.mark.parametrize("missing", [0, 1, 2])
def test_gate_and_pr_report(fork: Path, missing: int) -> None:
    if not shutil.which("gcc") or not shutil.which("abicheck"):
        pytest.skip("needs gcc and installed abicheck")
    base = git(fork, "rev-parse", "HEAD^")
    spec = [
        {"name": name, "artifact": name + ".so", "require_headers": False}
        for name in ("core", "ioc")
    ]
    if missing == 2:
        spec[1]["artifact"] = "missing.so"
    if missing:
        spec[0]["artifact"] = "absent.so"
    env = dict(
        os.environ,
        INPUT_BUILD="gcc -g -fPIC -shared lib.c -o core.so\necho 'void constant(void) {}' | gcc -x c -g -shared -fPIC - -o ioc.so",
        INPUT_SPEC=json.dumps(spec),
        INPUT_PR_DELTA="true",
        ABICHECK_CTX_PR_BASE_SHA=base,
        ABICHECK_CTX_PR_BASE_REF="master",
        ABICHECK_CTX_EVENT="pull_request",
    )
    result = subprocess.run([sys.executable, "-I", str(RUN)], env=env)
    assert result.returncode == 1
    output = dict(
        line.split("=", 1) for line in (fork.parent / "output").read_text().splitlines()
    )
    assert output["baseline-label"] == "1.0.1"
    reports = Path(output["reports"])
    release = json.loads((reports / "release/aggregate.json").read_text())
    delta = json.loads((reports / "aggregate.json").read_text())
    assert delta["analysis_context"]["delta_base_sha"] == base
    assert delta["analysis_context"]["tested_sha"] == git(fork, "rev-parse", "HEAD")
    if missing < 2:
        assert (reports / "release/ioc.md").read_text().startswith("# ABI Report")
    assert "1.0.1" in (fork.parent / "summary").read_text()
    if missing:
        assert delta["analysis_context"]["gate_verdict"] == "INCOMPLETE"
        assert (
            release["coverage"]["missing_required_targets"] == ["core", "ioc"][:missing]
        )
        assert release["compatibility"]["analyzed_targets"] == 2 - missing
    else:
        assert release["gate"]["exit_code"] == 4
        assert delta["gate"]["exit_code"] == 0
        assert "removed" in (reports / "release/core.md").read_text()
    assert git(fork, "worktree", "list").count("\n") == 0


@pytest.mark.parametrize("alias", [True, False])
def test_invalid_set_is_rejected_before_dump(fork: Path, alias: bool) -> None:
    from abicheck.frontends.action.library_selection import SelectionError

    core = fork / "core.so"
    ioc = fork / "ioc.so"
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    header[16:20] = b"\x03\x00\x3e\x00"
    core.write_bytes(header)
    if alias:
        if os.name != "nt":
            ioc.symlink_to(core)
    else:
        header[18:20] = b"\xb7\x00"
        ioc.write_bytes(header)
    spec = [
        {"name": name, "artifact": name + ".so", "require_headers": False}
        for name in ("core", "missing", "ioc")
    ]
    if alias and os.name == "nt":
        spec[2]["artifact"] = "core.so"
    select = runpy.run_path(str(RUN))["select_libraries"]
    with pytest.raises(
        SelectionError, match="same artifact" if alias else "same machine"
    ):
        select(fork, "candidate", spec)


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux", reason="requires a native Linux ELF toolchain"
)
@pytest.mark.parametrize(
    "outcome", ["rerun_failed", "base_dump_failed", "base_build_failed"]
)
def test_delta_failure_keeps_clean_release(
    fork: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    if not shutil.which("gcc") or not shutil.which("abicheck"):
        pytest.skip("needs gcc and installed abicheck")
    base = git(fork, "rev-parse", "HEAD^")
    monkeypatch.setenv("ABICHECK_CTX_PR_BASE_SHA", base)
    monkeypatch.setenv("ABICHECK_CTX_EVENT", "pull_request")
    monkeypatch.setenv("ABICHECK_CTX_PR_BASE_REF", "main")
    monkeypatch.setenv("INPUT_PR_DELTA", "true")
    monkeypatch.setenv(
        "INPUT_SPEC", '[{"name":"core","artifact":"core.so","require_headers":false}]'
    )
    build = "echo 'void same(void) {}' | gcc -x c -g -shared -fPIC - -o core.so"
    if outcome != "rerun_failed":
        # The exact base alone fails or builds without installing the library.
        code = 0 if outcome == "base_dump_failed" else 1
        build = (
            f'if [ "$(git rev-parse HEAD)" = "{base}" ]; then exit {code}; fi\n{build}'
        )
    monkeypatch.setenv("INPUT_BUILD", build)
    # Simulate an operational failure confined to the second aggregate.
    real = subprocess.run

    def invoke(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        if (
            kwargs.get("cwd") is not None
            and kwargs["cwd"].name == "reports"
            and kwargs["cwd"].parent.name == "delta"
        ):
            raise OSError("delta output unavailable")
        return real(*args, **kwargs)

    if outcome == "rerun_failed":
        monkeypatch.setattr(subprocess, "run", invoke)
    assert runpy.run_path(str(RUN))["run"]() == 0
    outputs = dict(
        line.split("=", 1) for line in (fork.parent / "output").read_text().splitlines()
    )
    reports = Path(outputs["reports"])
    aggregate = json.loads((reports / "aggregate.json").read_text())
    assert aggregate["analysis_context"]["delta_outcome"] == outcome
    assert aggregate["analysis_context"]["delta_base_sha"] == base
    assert aggregate["gate"]["exit_code"] == 0
    assert (reports / "core.md").is_file()
