"""One request's unparseable-header search is shared by its sibling parses.

Oracle: a fake frontend that fails whenever a group holds a "bad" header and
blames it, as castxml does. The excluded set must equal that bad set on every
call, whether it came from a search or from the memo; the memo only changes
how many parses it took.
"""

from __future__ import annotations

import random
import threading
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract.headers.castxml.probe import _search_memo_key
from abicheck.extract.unparseable_header_fallback import (
    parse_excluding_unparseable_headers,
)
from abicheck.extract.unparseable_header_memo import unparseable_header_scope


def _frontend(bad: set[Path], calls: list[list[Path]]):
    lock = threading.Lock()

    def parse(active: list[Path]) -> tuple[str, ...]:
        with lock:
            calls.append(list(active))
        hit = [h for h in active if h in bad]
        if hit:
            exc = SnapshotError("castxml failed")
            exc.stderr = "".join(f"{h}:1:2: error: nope\n" for h in hit)
            raise exc
        return tuple(h.name for h in active)

    return parse


def _headers(tmp_path: Path, n: int) -> list[Path]:
    out = []
    for i in range(n):
        h = tmp_path / f"h{i}.h"
        h.write_text(f"int f{i}(void);\n")
        out.append(h)
    return out


@pytest.mark.parametrize("seed", range(12))
def test_a_sibling_reuses_the_search_and_gets_the_same_answer(tmp_path, seed):
    rng = random.Random(seed)
    headers = _headers(tmp_path, rng.randint(3, 24))
    bad = set(rng.sample(headers, rng.randint(1, len(headers) - 1)))
    good = tuple(h.name for h in headers if h not in bad)
    first_calls: list[list[Path]] = []
    second_calls: list[list[Path]] = []
    with unparseable_header_scope():
        first = parse_excluding_unparseable_headers(
            headers, _frontend(bad, first_calls), memo_key="k"
        )
        second = parse_excluding_unparseable_headers(
            headers, _frontend(bad, second_calls), memo_key="k"
        )
    assert set(first[1]) == bad and first[0] == good
    assert second == first
    # One full parse of the survivors, no search.
    assert second_calls == [[h for h in headers if h not in bad]]


def test_without_a_scope_or_key_every_parse_searches(tmp_path):
    headers = _headers(tmp_path, 8)
    bad = {headers[1], headers[5]}
    counts = []
    for key, scoped in (("k", False), (None, True)):
        for _ in range(2):
            calls: list[list[Path]] = []
            if scoped:
                with unparseable_header_scope():
                    parse_excluding_unparseable_headers(
                        headers, _frontend(bad, calls), memo_key=key
                    )
            else:
                parse_excluding_unparseable_headers(
                    headers, _frontend(bad, calls), memo_key=key
                )
            counts.append(len(calls))
    assert all(c > 1 for c in counts)


def test_a_stale_answer_falls_back_to_a_fresh_search(tmp_path):
    """A sibling whose own parse fails a header the first one could parse
    still gets its own correct answer, not the remembered one."""
    headers = _headers(tmp_path, 10)
    with unparseable_header_scope():
        parse_excluding_unparseable_headers(
            headers, _frontend({headers[2]}, []), memo_key="k"
        )
        result, excluded = parse_excluding_unparseable_headers(
            headers, _frontend({headers[2], headers[7]}, []), memo_key="k"
        )
    assert set(excluded) == {headers[2], headers[7]}
    assert result == tuple(h.name for h in headers if h not in set(excluded))


def test_different_keys_do_not_share(tmp_path):
    headers = _headers(tmp_path, 6)
    with unparseable_header_scope():
        parse_excluding_unparseable_headers(
            headers, _frontend({headers[0]}, []), memo_key="a"
        )
        calls: list[list[Path]] = []
        _r, excluded = parse_excluding_unparseable_headers(
            headers, _frontend({headers[4]}, calls), memo_key="b"
        )
    assert excluded == [headers[4]]
    assert calls[0] == headers  # searched from the whole set, not the memo


def test_concurrent_siblings_search_once(tmp_path):
    import contextvars

    headers = _headers(tmp_path, 16)
    bad = {headers[3], headers[11]}
    calls: list[list[Path]] = []
    results = []
    with unparseable_header_scope():

        def sibling():
            results.append(
                parse_excluding_unparseable_headers(
                    headers, _frontend(bad, calls), memo_key="k"
                )[1]
            )

        threads = [
            threading.Thread(target=contextvars.copy_context().run, args=(sibling,))
            for _ in range(3)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert [set(r) for r in results] == [bad] * 3
    full_survivor_parses = [
        c for c in calls if c == [h for h in headers if h not in bad]
    ]
    # One search ends in a survivor parse; each waiting sibling adds one.
    assert len(full_survivor_parses) == 3


def test_the_castxml_key_ignores_symbols_but_not_what_the_parse_reads(tmp_path):
    headers = _headers(tmp_path, 2)
    base = {"lang": "c++", "gcc_options": None, "gcc_option_tokens": ()}
    key = _search_memo_key(
        headers, ([tmp_path],), {**base, "exported_symbols": frozenset({"a"})}
    )
    assert key == _search_memo_key(
        headers, ([tmp_path],), {**base, "exported_symbols": frozenset({"b"})}
    )
    assert key != _search_memo_key(headers, ([tmp_path],), {**base, "lang": "c"})
    assert key != _search_memo_key(
        headers, ([tmp_path],), {**base, "gcc_option_tokens": ("-DX",)}
    )
    assert key != _search_memo_key(headers, ([tmp_path / "other"],), base)
    headers[0].write_text("int changed_and_longer(void);\n")
    assert key != _search_memo_key(headers, ([tmp_path],), base)
