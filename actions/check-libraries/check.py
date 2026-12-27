# SPDX-License-Identifier: Apache-2.0
"""GitHub runner adapter for a set of installed ELF libraries."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from abicheck.frontends.action.library_selection import (
    ResolvedLibrary,
    SelectionError,
    resolve_library_set,
)
from abicheck.frontends.action.main_snapshot import select_base_commit
from abicheck.frontends.action.report_publication import (
    PublicationIdentity,
    render_report,
    render_summary,
)
from abicheck.model.yaml_strict import load_strict_yaml
from abicheck.workflows.aggregate.collection import (
    AggregateValidationError,
    CollectionError,
    collect_reports,
    parse_check_declaration,
    validate_aggregate_document,
)

STABLE = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")
ENV = os.environ


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


def select_release(tags: str, history: str, requested: str) -> tuple[str, str]:
    """Prefer the closest first-parent release, peeling annotated tags."""
    refs = {}
    for line in tags.splitlines():
        sha, ref = line.split("\t")
        refs[ref.removeprefix("refs/tags/")] = sha
    by_commit: dict[str, list[str]] = {}
    for tag, sha in refs.items():
        if STABLE.fullmatch(tag) and requested in ("previous-release", tag):
            by_commit.setdefault(refs.get(tag + "^{}", sha), []).append(tag)
    for commit in history.splitlines():
        matches = by_commit.get(commit, [])
        if len(matches) > 1:
            raise ValueError(
                f"Ambiguous release tags at {commit}: {matches}. Set baseline explicitly."
            )
        if matches:
            return matches[0], commit
    raise ValueError(
        f"No reachable stable tag for {requested!r}. Check baseline-repository and fetch-depth: 0."
    )


def pull_request_base() -> str:
    """The base-branch commit under the PR merge commit; empty outside a PR.

    The event's own ``base.sha`` is not used: GitHub builds the merge commit on
    the current tip, while the event may still state an older one.
    """
    if not ENV.get("ABICHECK_CTX_PR_BASE_SHA"):
        return ""
    parents = git("rev-list", "--parents", "-n1", "HEAD").split()[1:]
    selected = select_base_commit("merge-commit", head_parents=parents)
    # The second parent tells this PR's merge from any other merge commit,
    # such as the base tip that pull_request_target checks out.
    if not selected.ok or parents[1] != ENV["ABICHECK_CTX_PR_HEAD_SHA"]:
        raise ValueError(
            "HEAD is not the merge commit of this pull request. Run on "
            "pull_request and keep the default ref of actions/checkout."
        )
    return selected.sha


def baseline(head: str, base: str) -> tuple[str, str]:
    choice = ENV["INPUT_BASELINE"]
    if choice == "pr-base":
        if not base:
            raise ValueError("pr-base requires a pull_request event")
        return base, base
    repo = ENV["INPUT_REPOSITORY"]
    if repo and not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Expected baseline-repository in owner/repo form")
    remote = f"{ENV['GITHUB_SERVER_URL']}/{repo}.git" if repo else "origin"
    # A tagged push must compare with its predecessor. A tagged PR base
    # itself is eligible. Never mix the fork's tags into the upstream set.
    history = git("rev-list", "--first-parent", base or head)
    if not base:
        history = history.partition("\n")[2]
    return select_release(git("ls-remote", "--tags", remote), history, choice)


@contextmanager
def checkout(path: Path, sha: str) -> Iterator[Path]:
    git("worktree", "add", "--detach", str(path), sha)
    try:
        if ENV["INPUT_SUBMODULES"] == "true":
            git("submodule", "update", "--init", "--recursive", cwd=path)
        yield path
    finally:
        # Only the private, newly allocated build tree is disposable.
        git("worktree", "remove", "--force", str(path))


def select_libraries(
    root: Path, label: str, spec: list[dict[str, Any]]
) -> list[ResolvedLibrary]:
    try:
        return resolve_library_set(spec, root=root)
    except SelectionError:
        # Retain reports for available siblings, but validate them as a set.
        available = []
        for entry in spec:
            try:
                resolve_library_set([entry], root=root)
            except SelectionError as exc:
                print(f"::error::{label} {entry['name']}: {exc}")
            else:
                available.append(entry)
        return resolve_library_set(available, root=root) if available else []


def capture(
    root: Path, dest: Path, label: str, spec: list[dict[str, Any]], config: list[str]
) -> dict[str, Path]:
    dest.mkdir()
    print(f"::group::Build and capture {label}", flush=True)
    snapshots = {}
    try:
        subprocess.run(
            ["bash", "-eo", "pipefail", "-c", ENV["INPUT_BUILD"]], cwd=root, check=True
        )
        for lib in select_libraries(root, label, spec):
            name = lib.name
            try:
                target = dest / f"{name}.json"
                args = [
                    "abicheck",
                    "dump",
                    str(lib.artifact),
                    "--label",
                    label,
                    *config,
                ]
                for header in lib.headers:
                    args.extend(["-H", str(header)])
                for include in lib.includes:
                    args.extend(["-I", str(include)])
                subprocess.run([*args, "-o", str(target)], cwd=root, check=True)
                snapshots[name] = target
            except subprocess.CalledProcessError as exc:
                print(f"::error::{label} {name}: {exc}")
    finally:
        print("::endgroup::", flush=True)
    return snapshots


def compare(
    work: Path,
    old: dict[str, Path],
    new: dict[str, Path],
    names: list[str],
    config: list[str],
    context: dict[str, str],
) -> tuple[Path, dict[str, Any], int]:
    work.mkdir()
    reports = work / "reports"
    manifest = work / "manifest.json"
    checks = []
    codes = []
    for name in names:
        raw = work / f"{name}.json"
        md = work / f"{name}.md"
        if name in old and name in new:
            result = subprocess.run(
                [
                    "abicheck",
                    "compare",
                    str(old[name]),
                    str(new[name]),
                    *config,
                    "-o",
                    f"json={raw}",
                    "-o",
                    f"markdown={md}",
                ]
            )
            codes.append(result.returncode)
        checks.append(
            {"id": name, "required": True, "report": str(raw) if raw.is_file() else ""}
        )
    collect_reports(
        parse_check_declaration(checks), reports_dir=reports, manifest_path=manifest
    )
    ctx = work / "context.json"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "abicheck.frontends.action.cli",
            "record-analysis-context",
            str(ctx),
        ],
        env={**ENV, **context},
        check=True,
    )
    result = subprocess.run(
        [
            "abicheck",
            "aggregate",
            ".",
            "--manifest",
            str(manifest),
            "--analysis-context",
            str(ctx),
            "-o",
            "json=aggregate.json",
        ],
        cwd=reports,
    )
    data = json.loads((reports / "aggregate.json").read_text())
    validate_aggregate_document(data, expected=len(names))
    for md in work.glob("*.md"):
        shutil.copyfile(md, reports / md.name)
    # A command failure must survive even if it wrote a readable report.
    failed = result.returncode or any(codes) or len(codes) != len(names)
    return reports, data, int(bool(failed))


def output(key: str, value: str) -> None:
    with Path(ENV["GITHUB_OUTPUT"]).open("a") as f:
        print(f"{key}={value}", file=f)


def run() -> int:
    head = git("rev-parse", "HEAD")
    if head != ENV["ABICHECK_CTX_TESTED_SHA"]:
        raise ValueError("Checkout must match github.sha")
    for key in ("INPUT_SUBMODULES", "INPUT_PR_DELTA"):
        if ENV[key] not in ("true", "false"):
            raise ValueError(f"{key} must be true or false")
    if git("rev-parse", "--is-shallow-repository") != "false":
        raise ValueError("Check out full history with fetch-depth: 0")
    base = pull_request_base()
    # Reports record the base that was compared.
    ENV["ABICHECK_CTX_PR_BASE_SHA"] = base
    label, sha = baseline(head, base)
    output("baseline-sha", sha)
    output("baseline-label", label)
    title = f"ABICheck | {ENV['INPUT_REPOSITORY'] or ENV['GITHUB_REPOSITORY']} | {label} ({sha}) -> {head}"
    print(title, flush=True)
    spec = load_strict_yaml(ENV["INPUT_SPEC"], error=ValueError)
    if (
        not isinstance(spec, list)
        or not spec
        or not all(isinstance(e, dict) for e in spec)
    ):
        raise ValueError(
            "library-spec must be a non-empty list of library declarations"
        )
    names = [e.get("name") for e in spec]
    if not all(
        isinstance(n, str)
        and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", n)
        and ".." not in n
        and n not in ("aggregate", "manifest", "context", "baseline")
        for n in names
    ) or len(set(names)) != len(names):
        raise ValueError("Expected unique, filename-safe library names")
    common = [
        str(Path(p.strip()).expanduser())
        for p in ENV["INPUT_INCLUDE"].splitlines()
        if p.strip()
    ]
    for entry in spec:
        roots = entry.get("include", [])
        if isinstance(roots, str):
            roots = [roots]
        if not isinstance(roots, list):
            raise ValueError("include must be a path or list of paths")
        entry["include"] = [*roots, *common]
    cfg = ENV["INPUT_CONFIG"]
    config = ["--config", str(Path(cfg).resolve(strict=True))] if cfg else []
    tmp = Path(tempfile.mkdtemp(prefix="abicheck-", dir=ENV["RUNNER_TEMP"]))
    current = capture(Path.cwd(), tmp / "current", head, spec, config)
    with checkout(tmp / "release-tree", sha) as tree:
        previous = capture(tree, tmp / "previous", label, spec, config)
    delta_context: dict[str, str] = {}
    before = None
    if base and base != sha and ENV["INPUT_PR_DELTA"] == "true":
        try:
            with checkout(tmp / "base-tree", base) as tree:
                snapshots = capture(tree, tmp / "base", base, spec, config)
            # Keep partial deltas when a sibling can still be compared.
            if current and current.keys().isdisjoint(snapshots):
                print(
                    "::warning::No comparable PR base snapshots. Publishing the release comparison."
                )
                delta_context = {
                    "ABICHECK_CTX_DELTA_OUTCOME": "base_dump_failed",
                    "ABICHECK_CTX_DELTA_BASE_SHA": base,
                }
            else:
                before = snapshots
        except (SelectionError, subprocess.CalledProcessError, OSError) as exc:
            print(
                f"::warning::PR base unavailable ({exc}). Publishing the release comparison."
            )
            delta_context = {
                "ABICHECK_CTX_DELTA_OUTCOME": "base_build_failed",
                "ABICHECK_CTX_DELTA_BASE_SHA": base,
            }
    reports, data, failed = compare(
        tmp / "gate", previous, current, names, config, delta_context
    )
    rendered = render_report(
        data,
        identity=PublicationIdentity("abicheck"),
        report_dir=reports,
        gate_api_break=True,
        on="always",
        sha=head,
    )
    with Path(ENV["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        print(render_summary(f"## {title}\n\n{rendered.full_body}")[0], file=summary)
    (reports / "baseline.md").write_text(title + "\n")
    if before is not None:
        verdict = data["compatibility"]["verdict"]
        if data["coverage"]["blocking"] or not verdict:
            verdict = "INCOMPLETE"
        elif failed and not data["gate"]["exit_code"]:
            verdict = "ERROR"
        try:
            delta, _, _ = compare(
                tmp / "delta",
                before,
                current,
                names,
                config,
                {
                    "ABICHECK_CTX_DELTA_OUTCOME": "base_built",
                    "ABICHECK_CTX_DELTA_BASE_SHA": base,
                    "ABICHECK_CTX_GATE_VERDICT": verdict,
                },
            )
        except (
            AggregateValidationError,
            CollectionError,
            OSError,
            ValueError,
            subprocess.CalledProcessError,
        ) as exc:
            print(
                f"::warning::PR comparison failed ({exc}). Publishing the release comparison."
            )
            data["analysis_context"].update(
                delta_outcome="rerun_failed", delta_base_sha=base
            )
            validate_aggregate_document(data, expected=len(names))
            (reports / "aggregate.json").write_text(json.dumps(data) + "\n")
        else:
            shutil.move(str(reports), delta / "release")
            reports = delta
    output("reports", str(reports))
    return failed


if __name__ == "__main__":
    sys.exit(run())
