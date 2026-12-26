"""Tests for scripts/mutation_quick_pass.py.

The invariant: a mutant that no selected test kills always fails the gate, and
one that some test kills passes it, whichever tests those are.
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import mutation_quick_pass as quick  # noqa: E402

TESTS = ["tests/test_a.py", "tests/test_b.py"]


@pytest.mark.parametrize("nearest", [[], TESTS[:1], TESTS[1:], TESTS])
def test_the_verdict_is_the_whole_selections(tmp_path: Path, nearest) -> None:
    """Two mutants, two test files, every kill matrix. The gate is a model of
    mutmut that reuses a stored verdict, as mutmut does."""
    selection = tmp_path / "selection.txt"
    results = tmp_path / "mutants"
    committed = "\n".join(TESTS) + "\n"
    subsets = [set(c) for n in range(3) for c in itertools.combinations(TESTS, n)]
    for killers in itertools.product(subsets, repeat=2):
        selection.write_text(committed, encoding="utf-8")
        runs: list[list[str]] = []

        def gate(killers=killers, runs=runs) -> int:
            runs.append(selection.read_text(encoding="utf-8").split())
            results.mkdir(exist_ok=True)
            survived = False
            for index, kills in enumerate(killers):
                stored = results / str(index)
                if not stored.exists():
                    stored.write_text("killed" if kills & set(runs[-1]) else "survived")
                survived |= stored.read_text() == "survived"
            (results / "mutmut-cicd-stats.json").write_text('{"timeout": 0}')
            return int(survived)

        assert quick.run_gate(gate, selection, nearest, results) == int(
            not all(killers)
        )
        assert selection.read_text(encoding="utf-8") == committed
        settled = nearest and all(kills & set(nearest) for kills in killers)
        assert runs == (
            [nearest] if settled else [nearest, TESTS] if nearest not in ([], TESTS)
            else [TESTS]
        )  # fmt: skip
        for stored in results.iterdir():
            stored.unlink()


@pytest.mark.parametrize(
    ("stats", "reruns"),
    [
        ('{"total": 1, "survived": 0, "timeout": 0}', 0),
        ('{"total": 1, "survived": 0, "timeout": 1}', 1),
        ('{"total": 1, "survived": 0}', 1),
        ("{", 1),
        (None, 1),
    ],
)
def test_a_timeout_under_the_nearest_tests_is_not_an_answer(
    tmp_path: Path, stats: str | None, reruns: int
) -> None:
    """The gate counts a timeout as detected, but mutmut derives the limit from
    the selected tests' durations. Nothing of the first run may outlive it."""
    selection = tmp_path / "selection.txt"
    selection.write_text("a\nb\n", encoding="utf-8")
    results = tmp_path / "mutants"
    receipt = tmp_path / "receipt.json"
    leftovers = []

    def gate() -> int:
        leftovers.append((results.exists(), receipt.exists()))
        if len(leftovers) == 2:
            return 1
        results.mkdir()
        if stats is not None:
            (results / "mutmut-cicd-stats.json").write_text(stats)
        receipt.write_text("{}")
        return 0

    code = quick.run_gate(gate, selection, ["a"], results, receipt)
    assert code == reruns
    assert leftovers == [(False, False)] * (1 + reruns)


def test_the_selection_is_restored_when_the_gate_is_interrupted(tmp_path) -> None:
    selection = tmp_path / "selection.txt"
    selection.write_text("a\nb\n", encoding="utf-8")

    def gate() -> int:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        quick.run_gate(gate, selection, ["a"], tmp_path / "mutants")
    assert selection.read_text(encoding="utf-8") == "a\nb\n"


def test_the_nearest_tests_import_the_changed_module_or_are_changed() -> None:
    sources = {
        "tests/test_direct.py": "import abicheck.policy.classification\n",
        "tests/test_from.py": "def f():\n    from abicheck.policy import classification\n",
        "tests/test_name.py": "from abicheck.policy.classification import x\n",
        "tests/test_sibling.py": "from abicheck.policy import classification_table\n",
        "tests/test_other.py": "import abicheck.diff_types\n",
        "tests/test_edited.py": "import os\n",
        "tests/test_broken.py": "def (\n",
    }
    only = ["abicheck/policy/classification.py", "abicheck/diff_types.py"]
    changed = [only[0], "abicheck/cli.py", "tests/test_edited.py"]
    assert quick.nearest_tests(sorted(sources), changed, only, sources) == [
        "tests/test_broken.py",
        "tests/test_direct.py",
        "tests/test_edited.py",
        "tests/test_from.py",
        "tests/test_name.py",
    ]
    # No mutated module changed: nothing is nearest, so the gate runs as it is.
    assert quick.nearest_tests(sorted(sources), changed[1:], only, sources) == []
