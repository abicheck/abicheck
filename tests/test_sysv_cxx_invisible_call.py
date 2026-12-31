# SPDX-License-Identifier: Apache-2.0
"""Verify Itanium invisible reference and result-buffer composition."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_call_allocation import allocate
from abiforge.model.sysv_cxx_invisible_call import EXPORT, Fixture, certified_fixtures
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_invisible_call import compare_nested, replay


def _key(f: Fixture) -> tuple[object, ...]:
    _, before = allocate((*f.hidden(), *f.prefix()))
    suffix, _ = allocate(f.suffix(), initial=before)
    origins = {"g": before.gp, "x": before.sse, "m": before.stack}
    relative = tuple(
        tuple((s[0], int(s[1:]) - origins[s[0]]) for s in words) for words in suffix
    )
    return f.receiver, f.copy, f.destructor, relative


def test_sysv_cxx_invisible_call_certificate() -> None:
    fixtures = certified_fixtures()
    by_case = {
        (int(f.receiver), int(f.copy), int(f.destructor), f.gp, f.sse): f
        for f in fixtures
    }
    assert len(by_case) == 504
    with EXPORT.with_stem(f"{EXPORT.stem}_basis").open(
        encoding="utf-8", newline=""
    ) as stream:
        representatives = list(csv.reader(stream))
    assert len(representatives) == 52
    selected = []
    for member, copy, dtor, gp, fp, *trace in representatives:
        f = by_case[int(member), int(copy), int(dtor), int(gp), int(fp)]
        assert trace == ["+".join(words) for words in f.trace()[0]]
        selected.append(f)
    assert {_key(f) for f in selected} == {_key(f) for f in fixtures}
    assert tuple(selected) == certified_fixtures(compact=True)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("g++", "castxml"), ("clang++", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(
        which(tool)
        for tool in ("g++", "clang++", "clang", "castxml", "readelf", "strip")
    ),
    reason="requires Linux AMD64, GCC, Clang, CastXML and GNU binutils",
)
def test_sysv_cxx_invisible_call_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    native = replay(tmp_path / "native", compiler)
    assert native["checks"] == 504
    shifted = [
        replay(
            tmp_path / f"shifted-{words}",
            compiler,
            compact=True,
            spill_words=words,
            extended=extended,
        )
        for words, extended in ((3, True), (4, True), (13, False))
    ]
    assert [receipt["checks"] for receipt in shifted] == [52, 52, 52]
    boundary = compare_nested(tmp_path / "compare", compiler, frontend)
    assert boundary["frozen_exits"] == [11, 23, 11]
    assert boundary["control"] == "NO_CHANGE"
    matrix = boundary["minimal_profiles"]
    profiles = matrix["profiles"]
    table = (
        Path(__file__).resolve().parents[1] / "research/standard-space/sysv-traits.csv"
    )
    with table.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row, findings in zip(rows, matrix["observations"], strict=True):
        if row["route"] == "missing":
            assert not findings
            continue
        text = boundary[
            "L1_trait_diagnostic" if row["route"] == "debug" else "L2_trait_diagnostic"
        ]
        assert findings == [
            {
                "kind": "VALUE_ABI_TRAIT_CHANGED",
                "symbol": "receive",
                "field_name": None,
                "old_value": "p0:trivial",
                "new_value": "p0:nontrivial",
                "description": text,
            }
        ]
    assert all(result["valid_pairs"] == 16 for result in profiles.values())
    assert profiles["DWARF"]["minimal_exact_profiles"] == [["new.DWARF", "old.DWARF"]]
    assert profiles["headers"]["minimal_exact_profiles"] == [
        ["new.DWARF", "old.headers"],
        ["new.headers", "old.DWARF"],
        ["new.headers", "old.headers"],
    ]
    assert profiles["DWARF"]["exact_matches"] == 4
    assert profiles["headers"]["exact_matches"] == 5
    assert (
        boundary["L1_trait_diagnostic"]
        == "DWARF value-ABI trait changed: receive (p0:trivial → p0:nontrivial)"
    )
    assert (
        boundary["L2_trait_diagnostic"]
        == "C++ by-value parameter passing changed for receive: p0:trivial → p0:nontrivial"
    )
    _check_prefixes(rows, matrix["prefixes"])
    _check_stored_projection(tmp_path / "compare")
    (tmp_path / "sysv-cxx-invisible-call-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "native": native,
                "shifted": shifted,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _check_stored_projection(root: Path) -> None:
    from click.testing import CliRunner

    from abicheck.cli import main

    runner = CliRunner()
    old, new = root / "released", root / "replacement"
    left, right = root / "header.json", root / "debug.json"
    for library, output, options in (
        (
            old / "libpilot.so",
            left,
            ["-H", str(old / "api.h"), "--set", "compile.lang=c++"],
        ),
        (new / "debug.so", right, []),
    ):
        dump = runner.invoke(main, ["dump", str(library), *options, "-o", str(output)])
        assert dump.exit_code == 0, dump.output
    report = root / "report.json"
    for flags, expected in (([], True), (["--depth", "binary"], False)):
        run = runner.invoke(
            main, ["compare", str(left), str(right), *flags, "-o", f"json={report}"]
        )
        assert run.exit_code == 4 if expected else run.exit_code in (0, 1), run.output
        payload = json.loads(report.read_text(encoding="utf-8"))
        assert (payload["verdict"] == "BREAKING") == expected
        assert sorted(
            c["symbol"]
            for c in payload["changes"]
            if c["kind"] == "value_abi_trait_changed"
        ) == (
            sorted(
                [
                    "receive",
                    *(f"prefix_{g}_{f}" for g in (*range(7), 9, 10) for f in range(9)),
                ]
            )
            if expected
            else []
        )


def _check_prefixes(rows, observations):
    expected = {"debug": {}, "declaration": {}, "missing": {}}
    table = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_prefix.tsv"
    lines = table.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 243
    for line in lines:
        g, f, route, symbol, *fields = line.split("\t")
        assert symbol == f"prefix_{g}_{f}"
        if route == "missing":
            assert not fields
            continue
        kind, old, new, text = fields
        expected[route][symbol] = {
            "kind": kind.upper(),
            "old_value": old,
            "new_value": new,
            "description": text,
            "field_name": None,
            "symbol": symbol,
        }
    for row, findings in zip(rows, observations, strict=True):
        want = expected[row["route"]]
        assert len(findings) == len(want) == (81 if row["route"] != "missing" else 0)
        assert {f["symbol"]: f for f in findings} == want
