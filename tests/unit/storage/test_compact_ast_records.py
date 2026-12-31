# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""A stored clang AST read a run of declarations at a time.

Oracle: ``json.loads`` of the document clang would have written.
"""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from abicheck import deadline
from abicheck.storage import json_compact, json_compact_stream
from abicheck.storage.json_compact import compacted_ast, load_compact_ast
from abicheck.storage.json_compact_stream import (
    RECORD_MARK,
    compact_json_stream,
    compact_slice,
)

_text = st.text(
    alphabet=st.sampled_from(list(' "\\:,{}[]\r\n\u00e9\U0001f600a')), max_size=8
)
_loc = st.fixed_dictionaries(
    {"offset": st.integers(0, 9)},
    optional={"includedFrom": st.fixed_dictionaries({"file": _text})},
)
_node = st.recursive(
    st.fixed_dictionaries({"kind": _text, "loc": _loc}),
    lambda inner: st.fixed_dictionaries(
        {"kind": _text, "loc": _loc, "inner": st.lists(inner, max_size=3)}
    ),
    max_leaves=6,
)
_root = st.fixed_dictionaries(
    {"id": _text, "kind": st.just("TranslationUnitDecl"), "inner": st.lists(_node)},
    optional={"after": _text},
)


def _bare(value: object) -> object:
    if isinstance(value, dict):
        return {k: _bare(v) for k, v in value.items() if k != "includedFrom"}
    return [_bare(v) for v in value] if isinstance(value, list) else value


def _clang_text(root: object) -> bytes:
    return json.dumps(root, indent=2, ensure_ascii=False).encode()


@settings(max_examples=250, deadline=None)
@given(root=_root, read=st.integers(1, 200), chunk=st.integers(1, 300))
def test_a_document_reads_back_whole(root: dict, read: int, chunk: int) -> None:
    out = io.BytesIO()
    compact_json_stream(
        io.BytesIO(_clang_text(root)), out, chunk, drop_included_from=True
    )
    with tempfile.TemporaryDirectory() as work, pytest.MonkeyPatch.context() as patch:
        stored = Path(work) / "ast.json"
        stored.write_bytes(out.getvalue())
        patch.setattr(json_compact, "_DECODE_CHARS", read)
        loaded = load_compact_ast(stored)
    # An `includedFrom` split between two blocks may stay; no reader uses it.
    assert _bare(loaded) == _bare(root)
    assert list(loaded) == list(root)


@settings(max_examples=150, deadline=None)
@given(root=_root, cuts=st.lists(st.floats(0, 1), max_size=4))
def test_slices_join_into_the_document(root: dict, cuts: list[float]) -> None:
    text = _clang_text(root)
    limits = [0, *sorted(int(c * len(text)) for c in cuts), len(text)]
    joined = b""
    with tempfile.TemporaryDirectory() as work:
        source, target = Path(work) / "in", Path(work) / "out"
        source.write_bytes(text)
        for start, end in zip(limits, limits[1:]):
            compact_slice(str(source), str(target), start, end)
            joined += target.read_bytes()
    assert _bare(json.loads(joined)) == _bare(root)


def _wide(count: int) -> dict:
    return {
        "kind": "TranslationUnitDecl",
        "inner": [{"kind": "VarDecl", "name": f"v{i}\u2014"} for i in range(count)],
    }


def test_records_are_marked_and_decoded_in_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "ast.json"
    source.write_bytes(_clang_text(_wide(500)))
    monkeypatch.setattr(json_compact, "_DECODE_CHARS", 1024)
    longest = 0
    real = json.loads

    def loads(text: str) -> object:
        nonlocal longest
        longest = max(longest, len(text))
        return real(text)

    with compacted_ast(source, None) as doc:
        size = doc.path.stat().st_size
        assert doc.path.read_bytes().count(RECORD_MARK) >= 498
        monkeypatch.setattr(json_compact.json, "loads", loads)
        assert load_compact_ast(doc.path) == _wide(500)
    assert longest < 2200 < size


@pytest.mark.parametrize("size", [0, 1, 3, 400])
def test_a_long_document_is_compacted_by_other_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    source = tmp_path / "ast.json"
    source.write_bytes(_clang_text(_wide(size)))
    monkeypatch.setattr(json_compact, "_OWN_PROCESS_BYTES", 0)
    monkeypatch.setattr(json_compact.os, "cpu_count", lambda: 4)

    def here(*_args: object, **_kwargs: object) -> int:
        raise AssertionError("compacted in this process")

    monkeypatch.setattr(json_compact, "compact_json_stream", here)
    with compacted_ast(source, None) as doc:
        assert doc.path != source
        assert load_compact_ast(doc.path) == _wide(size)
        assert {p.name for p in tmp_path.iterdir()} == {"ast.json", doc.path.name}


@pytest.mark.parametrize("executable", ["", "/nonexistent/python", "/bin/false"])
def test_a_child_that_cannot_run_is_done_without(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, executable: str
) -> None:
    source = tmp_path / "ast.json"
    source.write_bytes(_clang_text(_wide(40)))
    monkeypatch.setattr(json_compact, "_OWN_PROCESS_BYTES", 0)
    monkeypatch.setattr(json_compact.sys, "executable", executable)
    with compacted_ast(source, None) as doc:
        assert doc.path != source
        assert load_compact_ast(doc.path) == _wide(40)
    assert [p.name for p in tmp_path.iterdir()] == ["ast.json"]


@pytest.mark.parametrize("count", [1, 2, 5])
def test_parts_of_any_number_join_into_the_document(tmp_path: Path, count: int) -> None:
    source, target = tmp_path / "in", tmp_path / "out"
    source.write_bytes(_clang_text(_wide(30)))
    json_compact_stream.compact_in_parts(str(source), str(target), count)
    assert json.loads(target.read_bytes()) == _wide(30)


def test_a_failed_part_fails_the_whole(tmp_path: Path) -> None:
    source = tmp_path / "in"
    text = _clang_text(_wide(30))
    source.write_bytes(text + b'\n"\xff"\n')  # not UTF-8, in the last part
    with pytest.raises(OSError, match="cannot compact a part"):
        json_compact_stream.compact_in_parts(str(source), str(tmp_path / "out"), 2)


def test_an_expired_deadline_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "ast.json"
    source.write_bytes(_clang_text(_wide(40)))
    monkeypatch.setattr(json_compact, "_OWN_PROCESS_BYTES", 0)
    with deadline.deadline_scope(0.0), pytest.raises(deadline.DeadlineExceeded):
        with compacted_ast(source, None):
            pass
    assert [p.name for p in tmp_path.iterdir()] == ["ast.json"]


def test_a_damaged_document_is_refused_as_the_decoder_refuses_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = io.BytesIO()
    compact_json_stream(
        io.BytesIO(_clang_text(_wide(60))), out, drop_included_from=True
    )
    whole = out.getvalue()
    monkeypatch.setattr(json_compact, "_DECODE_CHARS", 256)
    stored = tmp_path / "ast.json"
    marks = [i for i, b in enumerate(whole) if b == RECORD_MARK[0]]
    damaged = [whole[:cut] for cut in range(0, len(whole), 97)]
    damaged += [whole[: at - 1] + whole[at:] for at in marks[::7]]  # a lost comma
    damaged += [whole + b"x", whole[: marks[5]] + b"," + whole[marks[5] :]]
    damaged += [
        b'{"inner": [{},\r]}',
        b'{"inner": [,\r{}]}',
        b'{"inner": [{},\r,\r{}]}',
    ]
    for text in damaged:
        stored.write_bytes(text)
        with pytest.raises(json.JSONDecodeError):
            load_compact_ast(stored)


def test_the_reencoder_runs_without_the_package() -> None:
    """The child interpreter starts bare, so the file may import only stdlib."""
    source = Path(json_compact_stream.__file__).read_text(encoding="utf-8")
    assert "from ." not in source and "abicheck." not in source.split('"""', 2)[2]
