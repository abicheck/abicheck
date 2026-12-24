#!/usr/bin/env python3
"""Plan full AbiForge matrix jobs for a Git diff or a scheduled run."""

from __future__ import annotations

import argparse
import ast
import json
import math
import shlex
import subprocess
from functools import cache
from importlib.util import resolve_name
from pathlib import Path, PurePosixPath

from tests.pytest_shards import assign_files, load_weights

ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = Path(__file__).with_name("shard_weights_abiforge_matrices.json")
MARKER = "pytest.mark.abiforge_full"
WORKFLOW = ".github/workflows/abiforge-matrices.yml"
SHARED = {
    WORKFLOW,
    "pyproject.toml",
    "action/install-castxml.sh",
    "scripts/verify.py",
    "tests/conftest.py",
    "tests/plan_abiforge_matrices.py",
    "tests/pytest_marker_prefilter.py",
    "tests/pytest_shards.py",
    "tests/shard_weights_abiforge_matrices.json",
}


@cache
def syntax(root: Path, path: str) -> ast.Module:
    source = root / path
    return ast.parse(source.read_bytes(), filename=path)


def discover(root: Path) -> dict[str, set[str]]:
    """Find explicitly marked tests and any CLI-only modules named on the mark."""
    campaigns = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        if MARKER not in path.read_text(encoding="utf-8"):
            continue
        relative = path.relative_to(root).as_posix()
        markers = [
            decorator
            for node in ast.walk(syntax(root, relative))
            if isinstance(node, (ast.FunctionDef, ast.ClassDef))
            for decorator in node.decorator_list
            if ast.unparse(
                decorator.func if isinstance(decorator, ast.Call) else decorator
            )
            == MARKER
        ]
        if markers:
            campaigns[relative] = {
                ast.literal_eval(argument)
                for marker in markers
                if isinstance(marker, ast.Call)
                for argument in marker.args
            }
    return campaigns


def module_paths(name: str) -> set[str]:
    parts = name.split(".")
    if parts[0].startswith("_"):
        parts.insert(0, "tests")  # pytest also exposes tests/ as an import root.
    if parts[0] not in {"abiforge", "tests"}:
        return set()
    path = "/".join(parts)
    return {f"{path}.py"} | {
        "/".join([*parts[:end], "__init__.py"]) for end in range(1, len(parts) + 1)
    }


def imports(tree: ast.Module, path: str) -> set[str]:
    package = ".".join(PurePosixPath(path).parent.parts)
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = resolve_name("." * node.level + module, package)
            modules.add(module)
            modules.update(f"{module}.{alias.name}" for alias in node.names)
    return modules


@cache
def imported_paths(root: Path, path: str) -> set[str]:
    if not (root / path).is_file():
        return set()
    return {
        dependency
        for module in imports(syntax(root, path), path)
        for dependency in module_paths(module)
    }


def dependencies(root: Path, test: str, extra_modules: set[str]) -> set[str]:
    pending = {test} | {
        path for module in extra_modules for path in module_paths(module)
    }
    seen = set()
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        pending.update(imported_paths(root, path) - seen)
    # Keep absent paths too: deleting a previously imported module must rerun
    # its campaign and expose the broken import.
    return seen


def select(root: Path, changed: set[str] | None) -> list[str]:
    campaigns = discover(root)
    if not campaigns:
        raise ValueError("no complete AbiForge matrices found")
    if (
        changed is None
        or changed & SHARED
        or any(
            path.startswith(".github/actions/")
            or path.startswith("tests/")
            and path.endswith("/conftest.py")
            # Non-Python assets may be loaded at runtime and have no import edge.
            or path.startswith("abiforge/")
            and not path.endswith((".py", ".md"))
            for path in changed
        )
    ):
        return sorted(campaigns)
    if any(
        path.startswith("research/standard-space/single-factors/") for path in changed
    ):
        changed = changed | {"abiforge/run/compiler_option_coverage.py"}
    return sorted(
        test
        for test, extra in campaigns.items()
        if changed & dependencies(root, test, extra)
    )


def select_changed_tests(root: Path, changed: set[str]) -> list[str]:
    """Only the campaigns whose own test file changed."""
    return sorted(changed & discover(root).keys())


def matrix(files: list[str], recorded: dict[str, float]) -> dict:
    weights = {path: recorded.get(path) or 300.0 for path in files}
    count = min(6, len(files), math.ceil(sum(weights.values()) / 1800))
    if not count:
        return {"include": []}
    assignment = assign_files(weights, count)
    return {
        "include": [
            {
                "shard": shard,
                "tests": shlex.join(
                    [path for path in files if assignment[path] == shard]
                ),
            }
            for shard in range(1, count + 1)
        ]
    }


def changed_since(base: str) -> set[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return set(result.stdout.split("\0")) - {""}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", help="Compare this revision with HEAD; omit to run all"
    )
    parser.add_argument(
        "--changed-tests-only",
        action="store_true",
        help="With --base, skip campaigns affected only through shared code",
    )
    args = parser.parse_args()
    if args.changed_tests_only and not args.base:
        parser.error("--changed-tests-only needs --base")
    changed = changed_since(args.base) if args.base else None
    if args.changed_tests_only and changed is not None:
        files = select_changed_tests(ROOT, changed)
    else:
        files = select(ROOT, changed)
    print(json.dumps(matrix(files, load_weights(WEIGHTS))))


if __name__ == "__main__":
    main()
