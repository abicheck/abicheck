from __future__ import annotations

import threading

import pytest

from abicheck.extract import cache_input_digest as cid


@pytest.fixture
def tree(tmp_path):
    for name in ("a.h", "sub/b.h", "sub/c.inc"):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name)
    return tmp_path


def _count_walks(monkeypatch):
    walks: list[str] = []
    real = cid._walk_tree_digest

    def counting(root, *args):
        walks.append(str(root))
        return real(root, *args)

    monkeypatch.setattr(cid, "_walk_tree_digest", counting)
    return walks


@pytest.mark.parametrize(
    "digest", [cid.content_tree_digest, cid.tree_digest, cid.root_digest]
)
def test_inside_the_scope_each_tree_is_walked_once_with_the_same_answer(
    tree, monkeypatch, digest
):
    unscoped = digest(tree)
    walks = _count_walks(monkeypatch)
    with cid.tree_digest_scope():
        answers = [digest(tree) for _ in range(3)]
        answers += [digest(str(tree) + "/")]  # another spelling of the same root
        worker: list[str] = []
        t = threading.Thread(target=lambda: worker.append(digest(tree)))
        t.start()
        t.join()
    assert answers + worker == [unscoped] * 5
    assert len(walks) == 1


def test_an_edit_after_the_scope_is_seen(tree, monkeypatch):
    with cid.tree_digest_scope():
        before = cid.content_tree_digest(tree)
    (tree / "sub" / "new.h").write_text("x")
    walks = _count_walks(monkeypatch)
    assert cid.content_tree_digest(tree) != before
    with cid.tree_digest_scope():
        assert cid.content_tree_digest(tree) != before
    assert len(walks) == 2


def test_each_digest_kind_keeps_its_own_unscoped_answer_inside_the_scope(tree):
    kinds = (cid.tree_digest, cid.root_digest, cid.content_tree_digest)
    unscoped = [kind(tree) for kind in kinds]
    with cid.tree_digest_scope():
        scoped = [kind(tree) for kind in kinds]
        again = [kind(tree) for kind in reversed(kinds)][::-1]
    assert scoped == again == unscoped
    assert unscoped[0].startswith("dir:") and unscoped[1].startswith("root:")
