#!/usr/bin/env python3
# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Gate a pull request's mutants on the nearest tests before all of them.

mutmut traces its whole test selection once, serially, before it tests a
mutant: about 45 minutes for 800 files, whatever the diff. This runs the gate
(``check_mutation_score.py``, with the arguments after ``--``) on the test files
that import a changed module, or that the branch itself changed. A mutant that
one of them fails on is detected by the suite, so a pass is final. (The whole
selection can still report such a mutant as a survivor: it drops slow tests
where a fast one exists, ``mutmut_stable_param_ids.py``.) Any other answer says
nothing yet: a survivor, an unresolved mutant, a failed run, or a timeout,
since mutmut allows less time to fewer tests. Then the results are deleted and
the gate runs again on the whole selection.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from mutation_results import load_cicd_stats
from mutation_scope import REPO_ROOT, _git_changed_paths, _imports_any, _merge_base

GATE = Path(__file__).resolve().parent / "check_mutation_score.py"


def nearest_tests(
    selection: Iterable[str],
    changed: Iterable[str],
    only_mutate: Iterable[str],
    sources: Mapping[str, str],
) -> list[str]:
    """The files of *selection* that import a changed ``only_mutate`` module, or
    that the branch changed. Empty when it changed no such module."""
    touched = set(changed)
    modules = {
        path.removesuffix(".py").replace("/", ".")
        for path in only_mutate
        if path in touched
    }
    if not modules:
        return []
    return sorted(
        path
        for path in selection
        if path in touched or _imports_any(sources.get(path, ""), modules, set())
    )


def run_gate(
    gate: Callable[[], int],
    selection: Path,
    nearest: list[str],
    results: Path,
    receipt: Path | None = None,
) -> int:
    """*gate*'s exit code, from *nearest* alone when they are enough."""
    whole = selection.read_text(encoding="utf-8")
    if nearest and nearest != whole.split():
        print(f"mutation-quick-pass: {len(nearest)} nearest test file(s) first")
        try:
            selection.write_text("\n".join(nearest) + "\n", encoding="utf-8")
            code = gate()
            # Unreadable statistics leave the timeouts unknown, not zero.
            timeouts = (load_cicd_stats(results) or {}).get("timeout")
            if code == 0 and timeouts == 0:
                print("mutation-quick-pass: the nearest tests are enough")
                return 0
        finally:
            selection.write_text(whole, encoding="utf-8")
        print("mutation-quick-pass: not enough; running the whole selection")
        # A stored verdict would be reused, and these are not the answer.
        if results.exists():
            shutil.rmtree(results)
        if receipt is not None:
            receipt.unlink(missing_ok=True)
    return gate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-ref", required=True)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("gate_args", nargs="+", help="after --, the gate's own")
    args = parser.parse_args(argv)
    outputs = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    outputs.add_argument("--json", type=Path)
    receipt = outputs.parse_known_args(args.gate_args)[0].json
    from check_mutation_score import load_only_mutate_globs  # noqa: PLC0415

    base = _merge_base(args.base_ref)
    if base is None:
        print(f"ERROR: no merge base with {args.base_ref}")
        return 1
    selection = args.selection.read_text(encoding="utf-8").split()
    nearest = nearest_tests(
        selection,
        _git_changed_paths(base),
        load_only_mutate_globs() or [],
        {
            path: (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
            for path in selection
        },
    )
    command = [sys.executable, str(GATE), *args.gate_args]
    return run_gate(
        lambda: subprocess.run(command, check=False).returncode,  # noqa: S603
        args.selection,
        nearest,
        REPO_ROOT / "mutants",
        receipt,
    )


if __name__ == "__main__":
    raise SystemExit(main())
