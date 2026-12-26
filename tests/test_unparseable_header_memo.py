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
from abicheck.extract.headers.undecided_language import undecided_headers_are_cxx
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


def test_the_castxml_key_follows_what_the_parse_reads(tmp_path):
    headers = _headers(tmp_path, 2)
    base = {"lang": "c++", "gcc_options": None, "gcc_option_tokens": ()}
    key = _search_memo_key(
        headers, ([tmp_path],), {**base, "exported_symbols": frozenset({"_Z2f0v"})}
    )
    # An explicit language leaves nothing for the exports to decide.
    assert key == _search_memo_key(
        headers, ([tmp_path],), {**base, "exported_symbols": frozenset({"_Z2f1v"})}
    )
    assert key != _search_memo_key(headers, ([tmp_path],), {**base, "lang": "c"})
    assert key != _search_memo_key(
        headers, ([tmp_path],), {**base, "gcc_option_tokens": ("-DX",)}
    )
    assert key != _search_memo_key(headers, ([tmp_path / "other"],), base)
    undecided = {"lang": None, "exported_symbols": frozenset()}
    first = _search_memo_key(headers, ([tmp_path],), undecided)
    with undecided_headers_are_cxx():
        assert first != _search_memo_key(headers, ([tmp_path],), undecided)
    assert first == _search_memo_key(headers, ([tmp_path],), undecided)
    headers[0].write_text("int changed_and_longer(void);\n")
    assert key != _search_memo_key(headers, ([tmp_path],), base)


def _rand_ident(rng: random.Random) -> str:
    first = rng.choice("abcdefgh_")
    return first + "".join(rng.choice("abc0123_") for _ in range(rng.randint(0, 5)))


@pytest.mark.parametrize("seed", range(40))
def test_the_fast_correlation_agrees_with_the_original_rule(seed):
    """Oracle: the original whole-table rule asked about each symbol alone."""
    from abicheck.extract.headers.ast_config import _exported_symbols_indicate_cpp
    from abicheck.extract.unparseable_header_memo import exports_correlating_with

    rng = random.Random(seed)
    ids = frozenset(_rand_ident(rng) for _ in range(rng.randint(0, 6)))
    pool = sorted(ids) + [_rand_ident(rng) for _ in range(4)]
    symbols = set()
    for _ in range(30):
        name = rng.choice(pool)
        size = len(name)
        shape = rng.randrange(6)
        if shape == 0:
            symbols.add(f"_Z{size}{name}v")
        elif shape == 1:
            symbols.add(f"_ZN3foo{size}{name}Ei")
        elif shape == 2:
            symbols.add(f"_Z0{size}{name}v")  # leading zero: not a prefix
        elif shape == 3:
            symbols.add(f"_Z1{size}{name}v")  # digit run longer than the size
        elif shape == 4:
            symbols.add(f"?{name}@@YAHH@Z")
        else:
            symbols.add(rng.choice([name, f"__Z{size}{name}", f"?x@{name}@@Z"]))
    expected = frozenset(
        s for s in symbols if _exported_symbols_indicate_cpp(frozenset({s}), ids)
    )
    assert exports_correlating_with(frozenset(symbols), ids) == expected


def test_a_symbol_that_could_flip_a_subsets_language_splits_the_key(tmp_path):
    """A.h makes every set holding it C++; once it is excluded, B.h and C.h
    alone are C or C++ by whether an export names C.h's `api`. Libraries
    that differ there must not share a search; ones that differ only in
    exports naming nothing in B.h or C.h must."""
    a = tmp_path / "a.h"
    a.write_text("namespace n { int f(); }\n#include <missing.h>\n")
    b = tmp_path / "b.h"
    b.write_text("struct options { int new; };\n")
    c = tmp_path / "c.h"
    c.write_text("int api(void);\n")
    headers = [a, b, c]

    def key(symbols):
        return _search_memo_key(
            headers,
            ([tmp_path],),
            {"lang": None, "exported_symbols": frozenset(symbols)},
        )

    assert key({"_Z3apiv"}) != key(set())
    assert key({"_Z3apiv", "_Z5otherv"}) == key({"_Z3apiv", "_Z9unrelatedv"})
    assert key({"_ZN1n1fEv"}) == key(set())  # names only A.h, which decides itself


def test_a_missing_header_still_has_a_signature(tmp_path):
    from abicheck.extract.unparseable_header_memo import header_list_signature

    gone = tmp_path / "gone.h"
    assert header_list_signature([gone]) == ((str(gone), -1, -1),)


@pytest.mark.parametrize(
    "sym",
    ["_Z3apivé", "_Z4épi1v", "?api", "?x@@", "_Z3fooi"],
)
def test_edge_symbols_agree_with_the_original_rule(sym):
    """Non-ASCII Itanium names (checked by the original rule), an MSVC
    name with no closing ``@``, and a name naming nothing."""
    from abicheck.extract.headers.ast_config import _exported_symbols_indicate_cpp
    from abicheck.extract.unparseable_header_memo import exports_correlating_with

    ids = frozenset({"api", "x"})
    expected = frozenset(
        {sym} if _exported_symbols_indicate_cpp(frozenset({sym}), ids) else ()
    )
    assert exports_correlating_with(frozenset({sym}), ids) == expected


@pytest.mark.parametrize(
    ("deciders", "cancelled"),
    [
        # api.h is C++ alone only by its C++20 keyword, which compat.h's
        # typedef cancels in the aggregate: exports naming `api` decide.
        ({"compat.h": "typedef int constinit;\n"}, True),
        # A class keyword is read from api.h alone and cannot be cancelled.
        ({"compat.h": "class C;\n"}, False),
    ],
)
def test_only_uncancellable_signals_keep_a_headers_exports_out_of_the_key(
    tmp_path, deciders, cancelled
):
    """Oracle: `_resolve_force_cpp` on the subset {compat.h, api.h,
    options.h} with and without the export. When the export can flip that
    subset's language, the two libraries must not share a key."""
    from abicheck.extract.headers.toolchain import _resolve_force_cpp

    files = {
        **deciders,
        "api.h": "constinit api(void);\n"
        if cancelled
        else "class K;\nconstinit api(void);\n",
        "options.h": "struct options { int new; };\n",
    }
    headers = []
    for name, text in files.items():
        (tmp_path / name).write_text(text)
        headers.append(tmp_path / name)

    def key(symbols):
        return _search_memo_key(
            headers,
            ([tmp_path],),
            {"lang": None, "exported_symbols": frozenset(symbols)},
        )

    flips = _resolve_force_cpp(
        None, headers, None, (), frozenset({"_Z3apiv"})
    ) != _resolve_force_cpp(None, headers, None, ())
    assert flips == cancelled
    assert (key({"_Z3apiv"}) != key(set())) == flips


def test_a_digit_run_longer_than_int_allows_names_nothing():
    from abicheck.extract.unparseable_header_memo import exports_correlating_with

    sym = "_Z4401f" + "7" * 4400 + "v"
    assert exports_correlating_with(
        frozenset({sym, "_Z3apiv"}), frozenset({"api"})
    ) == {"_Z3apiv"}
