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
