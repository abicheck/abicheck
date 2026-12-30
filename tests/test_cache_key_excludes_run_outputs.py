"""A run's own output file never reaches its cache keys.

Bug class ``cache.key_identity_must_equal_parse_input_content`` (as in
``test_cache_walk_excludes_own_cache.py``): ``dump -H dir/api.h -o
dir/out.json`` makes ``dir`` an include root, and the output is rewritten
each run with a fresh ``created_at``. Folded into the key, it made every run
miss the entry the previous run stored, so the cache never served a hit and
storing it was pure cost (a 190 MB snapshot: 20 s per run instead of 8 s).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from abicheck.extract.cache_input_digest import excluding_run_outputs, tree_digest
from abicheck.workflows.dump.cache.key import _cache_key

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")


def _tree(root: Path) -> None:
    (root / "sub").mkdir(parents=True)
    (root / "api.h").write_text("int f(void);\n")
    (root / "sub" / "impl.h").write_text("int g(void);\n")


OUTPUTS = ["out.json", "out.json.zst", "sub/out.abi.json", "deep/a/b/snap.json"]


@pytest.mark.parametrize("rel", OUTPUTS)
@pytest.mark.parametrize("spelling", ["absolute", "relative"])
def test_rewriting_the_run_output_keeps_the_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rel: str, spelling: str
) -> None:
    _tree(tmp_path)
    out = tmp_path / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(tmp_path)
    named = out if spelling == "absolute" else Path(os.path.relpath(out))
    with excluding_run_outputs([named]):
        before = tree_digest(tmp_path)
        out.write_text('{"created_at": "1"}')
        first = tree_digest(tmp_path)
        out.write_text('{"created_at": "2"}')
        second = tree_digest(tmp_path)
    # Its rewritten content is ignored; its appearance is not (a header may
    # `__has_include` the very path a run writes -- review finding).
    assert first == second != before


@pytest.mark.parametrize("rel", OUTPUTS)
def test_without_the_scope_the_same_file_is_hashed(tmp_path: Path, rel: str) -> None:
    # The oracle the exclusion is measured against: the file is a real
    # member of the walk, so only the scope removes it.
    _tree(tmp_path)
    out = tmp_path / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("1")
    before = tree_digest(tmp_path)
    out.write_text("2")
    assert tree_digest(tmp_path) != before


@pytest.mark.parametrize("edited", ["api.h", "sub/impl.h", "sub/new.def"])
def test_a_real_input_edit_still_changes_the_key(tmp_path: Path, edited: str) -> None:
    _tree(tmp_path)
    binary = tmp_path / "lib.so"
    binary.write_bytes(b"\x7fELF")
    out = tmp_path / "out.json"

    def key() -> str:
        with excluding_run_outputs([out]):
            return _cache_key(binary, [tmp_path / "api.h"], [tmp_path], "1", "c++")

    out.write_text("anything")
    before = key()
    out.write_text("anything else, rewritten")
    assert key() == before
    target = tmp_path / edited
    target.write_text(target.read_text() + "int h;\n" if target.exists() else "x\n")
    assert key() != before


@pytest.mark.parametrize("given", [None, "-"])
def test_no_output_or_stdout_excludes_nothing(
    tmp_path: Path, given: str | None
) -> None:
    _tree(tmp_path)
    (tmp_path / "-").write_text("1")
    with excluding_run_outputs([given]):
        before = tree_digest(tmp_path)
        (tmp_path / "-").write_text("2")
        assert tree_digest(tmp_path) != before


def test_the_scope_ends_with_the_block(tmp_path: Path) -> None:
    _tree(tmp_path)
    out = tmp_path / "out.json"
    out.write_text("1")
    with excluding_run_outputs([out]):
        pass
    before = tree_digest(tmp_path)
    out.write_text("2")
    assert tree_digest(tmp_path) != before
