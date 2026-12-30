# SPDX-License-Identifier: Apache-2.0
"""Which jobs of a campaign workflow a pull request runs.

The jobs of ``formal-lean.yml`` and ``compatibility-assurance.yml`` replay long
campaigns, and almost any change to ``abicheck/`` or ``abiforge/`` starts them.
A pull request runs the jobs whose own files it changes, and one more, taken in
turn by its number. Their schedules run them all, and so does ``ci:full``.

A job takes part when its ``if:`` reads ``needs.plan.outputs.jobs``. Its own
files are the modules, scripts and tests its steps name. A change to a path of
``_SHARED`` runs every job. A job of ``_CLOSED`` reads nothing but its own files
and the shared ones, so without a change to them it repeats the result of ``main``
and its turn runs nothing.

Run with the changed paths on stdin; prints ``jobs=[...]``::

    git diff --name-only HEAD^1 HEAD |
        python tests/pr_job_turns.py formal-lean.yml 2430
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
_JOB = re.compile(r"^  ([\w-]+):\n((?:(?:    .*|\s*|  #.*)\n)+)", re.M)
_MODULE = re.compile(r"-m ((?:abiforge|formal|tests)(?:\.\w+)+)")
_FILE = re.compile(
    r"(?<![\w/$}])((?:tests|scripts|research|formal)/[\w/.-]+\.(?:py|sh))"
)
#: Compiles and evaluates the models under ``formal/``; it neither installs
#: abicheck nor runs a compiler. With what the module that its step names imports.
_CLOSED = {
    "lean-and-tla": {
        "abiforge/model/c_protocols.py",
        "abiforge/model/sysv_contextual_contracts.py",
        "tests/_sysv_contextual_facts.py",
    },
}
_DETECTORS = {
    "linux-coverage-map": {
        "abiforge/checkers/sysv_contextual.py",
        "abiforge/checkers/sysv_contextual_control.py",
        "abiforge/checkers/sysv_contextual_destructors.py",
        "abiforge/checkers/sysv_contextual_elf.py",
        "abiforge/checkers/sysv_contextual_exceptions.py",
        "abiforge/checkers/sysv_contextual_guards.py",
        "abiforge/checkers/sysv_contextual_source.py",
        "abiforge/checkers/sysv_contextual_tls.py",
        "abiforge/model/sysv_contextual.py",
        "abiforge/model/sysv_contextual_contracts.py",
        "abiforge/model/sysv_contextual_scenarios.py",
        "abiforge/model/sysv_contextual_source_rules.py",
        "abiforge/run/sysv_contextual_checks.py",
        "abiforge/run/sysv_cxx_tls_hook_versions.py",
        "tests/_sysv_contextual_controls.py",
        "tests/_sysv_contextual_facts.py",
        "tests/_sysv_contextual_lifetime.py",
        "tests/_sysv_contextual_loader.py",
    },
    "linux-native-witness-coverage": {
        ".github/coverage-subprocess.ini",
        "abicheck/buildsource/source_extractors/clang_variadic.py",
        "abicheck/buildsource/source_extractors/clang_variadic_selectors.py",
        "abicheck/compare/covariant_vbase.py",
        "abicheck/compare/secondary_destructor_slots.py",
        "abicheck/compare/secondary_method_vcalls.py",
        "abicheck/compare/vector_calling_convention.py",
        "abicheck/compare/vector_registers.py",
        "abicheck/extract/elf_rtti_access.py",
        "abicheck/extract/elf_secondary_destructors.py",
    },
}
_SHARED = re.compile(
    r"formal/(?!.*\.md$)|research/standard-space/|\.github/actions/|action/install-castxml\.sh$"
    r"|pyproject\.toml$|tests/pr_job_turns\.py$|tests/data/sysv_contextual/"
)


def jobs_with_turns(text: str) -> dict[str, set[str]]:
    """The own files of each job of the workflow *text* that takes turns."""
    _, _, jobs = text.partition("\njobs:\n")
    return {
        name: _CLOSED.get(name, set())
        | _DETECTORS.get(name, set())
        | {module.replace(".", "/") + ".py" for module in _MODULE.findall(body)}
        | set(_FILE.findall(body))
        for name, body in _JOB.findall(jobs + "\n")
        if "needs.plan.outputs.jobs" in body
    }


def chosen(workflow: str, text: str, number: int, changed: Iterable[str]) -> list[str]:
    """The jobs pull request *number* runs; every job for an empty *changed*,
    which means that the difference could not be read."""
    jobs, paths = jobs_with_turns(text), {path for path in changed if path}
    if (
        not paths
        or f".github/workflows/{workflow}" in paths
        or any(map(_SHARED.match, paths))
    ):
        return list(jobs)
    turn = list(jobs)[number % len(jobs)]
    return [
        name
        for name, own in jobs.items()
        if own & paths or (name == turn and name not in _CLOSED)
    ]


if __name__ == "__main__":
    name, pull = sys.argv[1:]
    source = (WORKFLOWS / name).read_text(encoding="utf-8")
    names = chosen(name, source, int(pull), sys.stdin.read().splitlines())
    print(f"jobs={json.dumps(names)}")
