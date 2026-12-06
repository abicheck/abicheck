"""A cheap probe drives the header-graph bisection; the answer is unchanged.

Oracle: the depth-first serial bisection with full parses only
(``_serial_reference``), merged. A probe that agrees with the parse must
give the same failed headers and the same merged projection for one full
parse; a probe that misses a failure the parse hits must still give the
probe-less answer.
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from abicheck.buildsource.header_graph_ast_projection import (
    merge_header_graph_ast_projections,
    parse_header_groups_bisecting,
)
from tests.test_header_graph_partial_parse import (
    _Boom,
    _cases,
    _parser,
    _serial_reference,
)


def _merged(parts):
    m = merge_header_graph_ast_projections(parts)
    return (
        m.type_files,
        sorted(map(repr, m.type_edges)),
        sorted(map(repr, m.call_edges)),
        m.special_member_names,
    )


def _probe(bad: set[str], calls: list[list[str]]):
    def probe(group: list[str]) -> None:
        calls.append(list(group))
        if bad.intersection(group):
            raise _Boom(group)

    return probe


@pytest.mark.parametrize("jobs", ["1", "4"])
def test_an_agreeing_probe_gives_the_same_answer_for_one_full_parse(
    monkeypatch, jobs
) -> None:
    monkeypatch.setenv("ABICHECK_HEADER_GRAPH_BISECT_JOBS", jobs)
    for headers, bad in _cases():
        expected = _serial_reference(headers, _parser(bad, []), (_Boom,))
        parses: list[list[str]] = []
        parts, failed = parse_header_groups_bisecting(
            headers, _parser(bad, parses), (_Boom,), probe=_probe(bad, [])
        )
        assert failed == expected[1]
        assert _merged(parts) == _merged(expected[0])
        good = [h for h in headers if h not in bad]
        assert parses == ([good] if good else [])


@pytest.mark.parametrize("seed", range(30))
def test_a_probe_that_misses_a_failure_still_gives_the_probe_less_answer(
    seed,
) -> None:
    """The parse can fail where ``-fsyntax-only`` passed (an AST the reader
    rejects, say). Those headers are then found by full parses."""
    rng = random.Random(seed)
    n = rng.randint(2, 60)
    headers = [f"h{i}.h" for i in range(n)]
    bad = set(rng.sample(headers, rng.randint(0, min(n - 1, 5))))
    hidden = set(rng.sample(sorted(set(headers) - bad), 1))
    truth = bad | hidden
    expected = _serial_reference(headers, _parser(truth, []), (_Boom,))
    parts, failed = parse_header_groups_bisecting(
        headers, _parser(truth, []), (_Boom,), probe=_probe(bad, [])
    )
    assert failed == expected[1]
    assert _merged(parts) == _merged(expected[0])


def test_known_failed_headers_still_cost_one_parse_before_any_probe() -> None:
    headers = [f"h{i}.h" for i in range(8)]
    parses: list[list[str]] = []
    probes: list[list[str]] = []
    parts, failed = parse_header_groups_bisecting(
        headers,
        _parser({"h3.h"}, parses),
        (_Boom,),
        known_failed=["h3.h"],
        probe=_probe({"h3.h"}, probes),
    )
    assert failed == ["h3.h"] and probes == [] and len(parses) == 1


@pytest.mark.integration
def test_real_clang_probe_fails_exactly_where_the_dump_fails(tmp_path: Path) -> None:
    import shutil

    from abicheck.errors import SnapshotError
    from abicheck.extract.headers.clang.backend import clang_header_dump

    if shutil.which("clang++") is None:
        pytest.skip("clang++ not installed")
    good = tmp_path / "good.h"
    good.write_text("struct G { int v; };\nint g(struct G);\n")
    bad = tmp_path / "bad.h"
    bad.write_text("unknown_type_t x;\n")
    tree, _k, _f = clang_header_dump([good], [tmp_path], memoize=False)
    assert tree.get("inner")
    assert (
        clang_header_dump([good], [tmp_path], memoize=False, _probe_only=True)[0] == {}
    )
    for probe_only in (False, True):
        with pytest.raises(SnapshotError) as info:
            clang_header_dump(
                [good, bad], [tmp_path], memoize=False, _probe_only=probe_only
            )
        assert "bad.h" in info.value.stderr
