"""``check_ai_readiness.py``'s ``generation-corpus`` gate
(``scripts/generation_corpus_gate.py``): the extractor generation head is
``max(SPELLING_MIGRATIONS)``, so bumping it means appending an audited row
and freezing a corpus entry (or skip note) for the generation being retired."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "generation_corpus_gate.py"
_SPEC = importlib.util.spec_from_file_location("generation_corpus_gate", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
gate = importlib.util.module_from_spec(_SPEC)
sys.modules["generation_corpus_gate"] = gate
_SPEC.loader.exec_module(gate)

_MIGRATIONS = gate.MIGRATIONS.read_text(encoding="utf-8")
_MANIFEST = json.loads((gate.CORPUS / "manifest.json").read_text(encoding="utf-8"))
_HEAD = max(gate._rows(ast.parse(_MIGRATIONS)))


def _with_row(migrations: str, generation: int, reason: str) -> str:
    """*migrations* with one more literal row appended to SPELLING_MIGRATIONS."""
    anchor = "\n}\n"
    assert anchor in migrations
    row = f"\n    {generation}: GenerationSpellingChange({reason!r}),"
    head, _, tail = migrations.rpartition(anchor)
    return head + row + anchor + tail


def _without_row(migrations: str, generation: int) -> str:
    """*migrations* with the literal row for *generation* removed (a row may
    span several lines; it ends before the next row or the closing brace)."""
    out: list[str] = []
    skipping = False
    for line in migrations.splitlines(keepends=True):
        if line.startswith(f"    {generation}: "):
            skipping = True
            continue
        if skipping:
            if re.match(r"    \d+: |\}", line):
                skipping = False
            else:
                continue
        out.append(line)
    result = "".join(out)
    assert result != migrations, f"no row for generation {generation} to remove"
    return result


def _frozen(manifest: dict, generation: int) -> dict:
    out = json.loads(json.dumps(manifest))
    out["entries"][str(generation)] = {"snapshot": "gen1/corpus.json.gz"}
    return out


def test_repository_state_passes() -> None:
    assert gate.evaluate(_MIGRATIONS, _MANIFEST, gate.CORPUS) == []


def test_head_is_derived_from_the_rows_and_matches_the_runtime_ledger() -> None:
    from abicheck.storage.generation_ledger import EXTRACTOR_GENERATION

    assert _HEAD == EXTRACTOR_GENERATION


def test_row_gap_is_reported() -> None:
    gap = 2
    problems = gate.evaluate(_without_row(_MIGRATIONS, gap), _MANIFEST, gate.CORPUS)
    assert problems == [
        f"SPELLING_MIGRATIONS has a gap: no row for generation {gap} "
        f"(head is {_HEAD}): audit that bump's extractor diff and "
        "record the spelling rewrites it introduced, or why there are none"
    ]


@pytest.mark.parametrize(
    "reason",
    [
        "",
        "  ",
        "TODO",
        "no change.",
        "No stored type spelling changed in this generation",
    ],
)
def test_bump_with_a_placeholder_reason_fails(reason: str) -> None:
    problems = gate.evaluate(
        _with_row(_MIGRATIONS, _HEAD + 1, reason),
        _frozen(_MANIFEST, _HEAD),
        gate.CORPUS,
    )
    assert [p for p in problems if "placeholder reason" in p], problems


def test_bump_without_freezing_the_retired_generation_fails() -> None:
    problems = gate.evaluate(
        _with_row(_MIGRATIONS, _HEAD + 1, "abc1234: new fact X, no respelling"),
        _MANIFEST,
        gate.CORPUS,
    )
    assert len(problems) == 1
    assert re.search(rf"generation {_HEAD} is retired", problems[0])


def test_complete_bump_passes_with_a_snapshot_or_a_skip_note() -> None:
    migrations = _with_row(_MIGRATIONS, _HEAD + 1, "abc1234: new fact X, no respelling")
    assert gate.evaluate(migrations, _frozen(_MANIFEST, _HEAD), gate.CORPUS) == []
    skipped = json.loads(json.dumps(_MANIFEST))
    skipped["skipped"][str(_HEAD)] = "its code cannot run any more on this toolchain"
    assert gate.evaluate(migrations, skipped, gate.CORPUS) == []


def test_entry_naming_a_missing_file_fails() -> None:
    manifest = json.loads(json.dumps(_MANIFEST))
    first = min(manifest["entries"], key=int)
    manifest["entries"][first]["snapshot"] = "gen999/absent.json.gz"
    problems = gate.evaluate(_MIGRATIONS, manifest, gate.CORPUS)
    assert problems == [
        f"frozen corpus entry for generation {first} names a missing file absent.json.gz"
    ]


def test_missing_manifest_fails() -> None:
    problems = gate.evaluate(_MIGRATIONS, None, gate.CORPUS)
    assert any("manifest.json is missing" in p for p in problems)


def test_gate_placeholders_agree_with_the_runtime_predicate() -> None:
    """The stdlib gate reads PLACEHOLDER_REASONS from source; the runtime
    helper must refuse the same set."""
    from abicheck.storage.generation_spelling_types import (
        PLACEHOLDER_REASONS,
        is_placeholder_reason,
    )

    types = gate.TYPES.read_text(encoding="utf-8")
    assert gate._placeholders(ast.parse(types)) == set(PLACEHOLDER_REASONS)
    assert all(is_placeholder_reason(r.upper() + ".") for r in PLACEHOLDER_REASONS)
    assert not is_placeholder_reason("abc1234: new fact X, no respelling")
