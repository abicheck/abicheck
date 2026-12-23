# Copyright 2026 Nikolay Petrov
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

"""``project history`` refuses a chain it cannot compare, without a traceback.

The oracle is ``compare`` itself: a history composes pairwise comparisons, so
the pair it cannot establish is the pair ``compare`` refuses, with that
command's code (``docs/reference/exit-codes.md``: 16, or 64 for bad input).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function
from abicheck.model.extraction_contract import ExtractionContract
from abicheck.serialization import save_snapshot

_BASE = {"defines": "[]", "compiler_family": "gcc"}
_MACROS = {**_BASE, "defines": '["OTHER=1"]'}
_COMPILER = {**_BASE, "compiler_family": "clang"}


def _run(*args: str | Path) -> Result:
    return CliRunner().invoke(main, [str(a) for a in args])


def _dump(
    tmp_path: Path, version: str, profile: dict[str, str], scope: str = "lab.h"
) -> Path:
    scope_fields = {"public_headers": f'["{scope}"]'}
    snap = AbiSnapshot(
        library="libmath.so",
        version=version,
        functions=[Function(name="add", mangled="add", return_type="int")],
        contract=ExtractionContract(
            profile_fingerprint=repr(sorted(profile.items())),
            scope_fingerprint=repr(sorted(scope_fields.items())),
            profile_fields=dict(profile),
            scope_fields=scope_fields,
        ),
    )
    path = tmp_path / f"{version}.json"
    save_snapshot(snap, path)
    return path


def _chain(tmp_path: Path, profiles: list[dict[str, str]]) -> list[Path]:
    return [_dump(tmp_path, f"1.{i}.0", p) for i, p in enumerate(profiles)]


@pytest.mark.parametrize(
    ("profiles", "refused"),
    [
        ([_BASE, _MACROS], ("1.0.0", "1.1.0")),
        ([_BASE, _COMPILER], ("1.0.0", "1.1.0")),
        ([_BASE, _BASE, _MACROS], ("1.1.0", "1.2.0")),
        ([_MACROS, _BASE, _BASE], ("1.0.0", "1.1.0")),
    ],
    ids=["macros", "compiler", "last-pair", "first-of-three"],
)
def test_an_incomparable_pair_is_named_and_exits_as_compare_does(
    tmp_path: Path, profiles: list[dict[str, str]], refused: tuple[str, str]
) -> None:
    chain = _chain(tmp_path, profiles)
    pair = [p for p in chain if p.stem in refused]
    compared = _run("compare", *pair)
    assert compared.exit_code == 16, compared.output  # the oracle

    out = tmp_path / "history.json"
    result = _run("project", "history", *chain, "-o", f"json={out}")
    assert result.exit_code == 16, result.output
    assert isinstance(result.exception, SystemExit)
    assert "not comparable" in result.output
    assert all(str(p) in result.output for p in pair)
    assert not out.exists(), "a refused chain must not leave a partial history"


@pytest.mark.parametrize("profile", [_BASE, _MACROS], ids=["plain", "macros"])
def test_a_chain_dumped_alike_still_yields_a_history(
    tmp_path: Path, profile: dict[str, str]
) -> None:
    """Negative control: macros are fine when every release used the same."""
    result = _run("project", "history", *_chain(tmp_path, [profile, profile]))
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    "content",
    [
        '{"library": ',
        '{"library": "l", "version": "1", "functions": 7}',
        '{"library": "l", "version": "1", "schema_version": 9999}',
    ],
    ids=["cut-short", "wrong-shape", "newer-schema"],
)
def test_an_unreadable_snapshot_in_the_chain_is_a_usage_error(
    tmp_path: Path, content: str
) -> None:
    good = _dump(tmp_path, "1.0.0", _BASE)
    bad = tmp_path / "bad.json"
    bad.write_text(content, encoding="utf-8")
    result = _run("project", "history", good, bad)
    assert result.exit_code == 64, result.output
    assert "cannot load snapshot" in result.output
