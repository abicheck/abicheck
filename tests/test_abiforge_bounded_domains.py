# SPDX-License-Identifier: Apache-2.0
"""The bounded domains are complete, and a wrong model or a lost case fails."""

from __future__ import annotations

import platform
import shutil
import sys
from pathlib import Path

import pytest

from abiforge.model import bounded_domains as model
from abiforge.run import bounded_domains as run

_COMPILERS = [c for c in ("gcc", "clang") if shutil.which(c)]
_NATIVE = pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64" or not _COMPILERS,
    reason="requires a C compiler on Linux x86-64",
)


def test_every_ordered_pair_of_records_and_its_reverse() -> None:
    pairs, claims = run.check_record_pairs()
    assert (pairs, claims) == (28_224, 142_230)


def test_every_ordered_pair_of_calls() -> None:
    pairs, preserved, declined = run.check_call_pairs()
    # A list of length n has n + 1 prefixes: the sum of (n + 1) * 2^n to n = 9.
    assert (pairs, preserved) == (1_046_529, sum((n + 1) * 2**n for n in range(10)))
    assert declined > 0


@pytest.mark.integration
@_NATIVE
def test_compilers_and_lean_agree_with_both_models(tmp_path: Path) -> None:
    assert run.check_records(_COMPILERS, tmp_path) == 168
    assert run.check_calls(_COMPILERS, tmp_path) == 1023


@pytest.mark.integration
@_NATIVE
@pytest.mark.parametrize("fault", ["layout", "locations"])
def test_a_wrong_model_is_caught_by_the_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    if fault == "layout":
        right = model.Record.layout
        monkeypatch.setattr(
            model.Record,
            "layout",
            lambda self: (
                right(self)
                if len(self.fields) < 3
                else (right(self)[0] + 1, *right(self)[1:])
            ),
        )
        with pytest.raises(ValueError, match="compiled"):
            run.check_records(_COMPILERS[:1], tmp_path)
    else:
        monkeypatch.setattr(run, "locations", lambda words: tuple(range(len(words))))
        with pytest.raises(ValueError, match="received"):
            run.check_calls(_COMPILERS[:1], tmp_path)


def test_a_shrunken_domain_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "records", lambda: model.records(2))
    with pytest.raises(ValueError, match="40 cases, expected 168"):
        run.check_records([], tmp_path)
    monkeypatch.setattr(run, "calls", lambda: model.calls(8))
    with pytest.raises(ValueError, match="511 cases, expected 1023"):
        run.check_calls([], tmp_path)


def test_a_lean_export_of_another_domain_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = (run.FIXTURES / "bounded_calls.csv").read_text().splitlines()
    short = tmp_path / "short.csv"
    short.write_text("\n".join(lines[:-1]) + "\n")
    monkeypatch.setattr(run, "lean_calls", lambda: _read(short))
    with pytest.raises(ValueError, match="another call domain"):
        run.check_calls([], tmp_path)


def _read(path: Path) -> dict[str, tuple[int, ...]]:
    import csv

    with path.open(newline="") as stream:
        return {
            r["arguments"]: tuple(map(int, r["locations"].split()))
            for r in csv.DictReader(stream)
        }


@pytest.mark.slow
@pytest.mark.integration
@_NATIVE
def test_abicheck_states_every_compiled_ordered_pair(tmp_path: Path) -> None:
    result = run.check_compiled_pairs("gcc", tmp_path)
    assert (result["pairs"], result["changed"]) == (1600, 1556)
    assert result["counts"]["omitted"] == result["counts"]["contradicted"] == 0
