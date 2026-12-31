"""The base commit of a stacked pull request, through both fetch Actions.

GitHub builds each merge commit of a stack on the merge commit of the pull
request below it. The histories here are built the same way and checked out
with ``fetch-depth: 2``; a ``gh`` stub answers the compare and commits
endpoints from the full history with plain git. The oracle is the ``main``
commit the scenario merged the whole stack onto.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_action_fetch_base_artifact as base_artifact
import test_action_main_snapshot as main_snapshot
from click.testing import CliRunner
from test_action_fetch_base_artifact import needs_git
from test_action_main_snapshot import _outputs, _Repo

from abicheck.frontends.action.cli import action_cli

_API = """\
#!/usr/bin/env bash
# GET compare/<ref>...<sha> and commits/<sha>, answered from the full history.
echo "$1" >> "$STACK_CALLS"
[[ -z "${STACK_FAIL:-}" || "$1" != *"$STACK_FAIL"* ]] || { echo "HTTP 403" >&2; exit 1; }
path=${1%%\\?*}; sha=${path##*[./]}
g() { git -C "$STACK_FULL" "$@"; }
case "$path" in
  */compare/*)
    ref=${path#*/compare/}; ref=${ref%...*}; ref=$(printf '%b' "${ref//%/\\\\x}")
    if [[ "$(g rev-parse "$ref")" == "$sha" ]]; then echo identical
    elif g merge-base --is-ancestor "$sha" "$ref"; then echo behind
    elif g merge-base --is-ancestor "$ref" "$sha"; then echo ahead
    else echo diverged; fi ;;
  */commits/*) g rev-list --parents -n1 "$sha" | cut -s -d' ' -f2 ;;
esac
"""


def _stack(tmp_path: Path, size: int, trunk: str = "main") -> tuple[_Repo, str]:
    """A stack of *size* PRs, HEAD at the top one's merge commit; its trunk base."""
    r = _Repo(tmp_path / "full")
    r.commit("a")
    if trunk != "main":
        r.git("checkout", "-q", "-b", trunk)
    for n in range(1, size + 1):
        r.git("checkout", "-q", "-b", f"pr{n}")
        r.commit(f"change{n}")
    r.git("checkout", "-q", trunk)
    base = r.commit("trunk-moved-before-the-merge-commits")
    r.git("checkout", "-q", "--detach", trunk)
    for n in range(1, size + 1):
        r.git("merge", "-q", "--no-ff", "-m", f"Merge pr{n}", f"pr{n}")
    r.git("branch", "merge-ref")
    return r, base


def _checkout(
    tmp_path: Path,
    full: _Repo,
    monkeypatch: pytest.MonkeyPatch,
    size: int,
    trunk: str = "main",
) -> _Repo:
    """``actions/checkout`` with ``fetch-depth: 2``, plus the event's fields."""
    clone = _Repo.__new__(_Repo)
    clone.path = tmp_path / "checkout"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "2", "--branch", "merge-ref"]
        + [full.path.as_uri(), str(clone.path)],
        check=True,
        capture_output=True,
    )
    api = tmp_path / "stack-api.sh"
    api.write_text(_API, encoding="utf-8")
    monkeypatch.setenv("STACK_API", str(api))
    monkeypatch.setenv("STACK_FULL", str(full.path))
    monkeypatch.setenv("STACK_CALLS", str(tmp_path / "stack-calls"))
    monkeypatch.setenv("STACK_BASE_REF", trunk)
    monkeypatch.setenv("PULL_BASE_REF", trunk if size == 1 else f"pr{size - 1}")
    return clone


def _artifact(tmp_path: Path, repo: _Repo, base: str) -> dict[str, str]:
    return base_artifact._fetch(
        tmp_path,
        repo,
        "auto",
        [base_artifact._art(7, 70)],
        [base_artifact._producer(70, base)],
    )


def _snapshot(tmp_path: Path, repo: _Repo, base: str) -> dict[str, str]:
    return main_snapshot._fetch(tmp_path, repo, "auto", publish_for=base)


_ACTIONS = pytest.mark.parametrize("fetch", [_artifact, _snapshot])


@needs_git
@_ACTIONS
@pytest.mark.parametrize("size", [1, 2, 3, 5])
@pytest.mark.parametrize("later", ["nothing", "trunk-moved", "lower-pr-landed"])
def test_every_level_of_a_stack_uses_the_commit_the_stack_is_merged_onto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetch, size: int, later: str
) -> None:
    full, base = _stack(tmp_path, size)
    if later != "nothing":
        full.git("checkout", "-q", "main")
        full.commit("trunk-moved-during-ci")
    if later == "lower-pr-landed":
        # The merge-base of main and the checkout is now pr1's own commit.
        full.git("merge", "-q", "--no-ff", "-m", "land pr1", "pr1")
        bases = full.git("merge-base", "--all", "main", "merge-ref").split()
        assert full.git("rev-parse", "pr1") in bases
    fields = fetch(tmp_path, _checkout(tmp_path, full, monkeypatch, size), base)
    assert (fields["outcome"], fields["base-sha"]) == ("resolved", base)
    # The bottom pull request already sits on the trunk: no API call for it.
    assert (tmp_path / "stack-calls").exists() == (size > 1)


@needs_git
@_ACTIONS
@pytest.mark.parametrize(
    "trunk",
    [
        "release/1.0",
        "a#b%2Fc&d",
        "x$(touch${IFS}pwned)",
        "x`touch${IFS}pwned`",
        "x';touch${IFS}pwned;'",
    ],
)
def test_the_stack_base_name_is_data_in_the_shell_and_the_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetch, trunk: str
) -> None:
    full, base = _stack(tmp_path, 3, trunk)
    repo = _checkout(tmp_path, full, monkeypatch, 3, trunk)
    assert fetch(tmp_path, repo, base)["base-sha"] == base
    assert not list(tmp_path.rglob("pwned"))


@needs_git
@_ACTIONS
@pytest.mark.parametrize("endpoint", ["/compare/", "/commits/"])
def test_a_failed_stack_lookup_is_not_an_absent_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetch, endpoint: str
) -> None:
    full, base = _stack(tmp_path, 3)
    repo = _checkout(tmp_path, full, monkeypatch, 3)
    monkeypatch.setenv("STACK_FAIL", endpoint)
    fields = fetch(tmp_path, repo, base)
    assert (fields["outcome"], fields["base-sha"]) == ("lookup_failed", "")
    assert "contents: read" in fields["message"]


@needs_git
@_ACTIONS
def test_a_chain_that_never_reaches_the_stack_base_is_base_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetch
) -> None:
    full, base = _stack(tmp_path, 2)
    full.git("checkout", "-q", "--orphan", "unrelated")
    full.git("commit", "-q", "--allow-empty", "-m", "unrelated")
    full.git("branch", "-f", "main", "unrelated")
    fields = fetch(tmp_path, _checkout(tmp_path, full, monkeypatch, 2), base)
    assert (fields["outcome"], fields["base-sha"]) == ("base_unknown", "")
    assert "is on `main`" in fields["message"]


@pytest.mark.parametrize(
    ("chain", "code", "outcome", "base"),
    [
        ("t2:ahead t1:diverged m:behind", 0, "resolved", "m"),
        ("m:identical", 0, "resolved", "m"),
        ("t2:ahead t1:ahead", 3, "base_unknown", ""),
        ("t2:ahead t1:lookup-failed", 3, "lookup_failed", ""),
        ("t2:something-new m:behind", 3, "lookup_failed", ""),
    ],
)
def test_select_base_reads_the_chain(
    tmp_path: Path, chain: str, code: int, outcome: str, base: str
) -> None:
    out = tmp_path / "o"
    args = ["select-base", "--mode", "merge-commit", "--head-parents", "t2 pr"]
    result = CliRunner().invoke(
        action_cli, [*args, "--stack-chain", chain, "--github-output", str(out)]
    )
    fields = _outputs(out)
    assert (result.exit_code, fields["outcome"], fields["base-sha"]) == (
        code,
        outcome,
        base,
    )


def test_a_stack_chain_needs_merge_commit_mode() -> None:
    result = CliRunner().invoke(
        action_cli, ["select-base", "--mode", "head", "--stack-chain", "m:behind"]
    )
    assert result.exit_code == 2
