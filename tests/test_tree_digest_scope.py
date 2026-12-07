from __future__ import annotations

import contextvars
import os
import threading

import pytest

from abicheck.extract import cache_input_digest as cid


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "root"
    for name in ("a.h", "sub/b.h", "sub/c.inc"):
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name)
    return root


def _count_walks(monkeypatch):
    walks: list[str] = []
    real = cid._walk_tree_digest

    def counting(root, *args):
        walks.append(str(root))
        return real(root, *args)

    monkeypatch.setattr(cid, "_walk_tree_digest", counting)
    return walks


def _in_copied_context(fn):
    out: list[str] = []
    ctx = contextvars.copy_context()
    t = threading.Thread(target=lambda: out.append(ctx.run(fn)))
    t.start()
    t.join()
    return out[0]


@pytest.mark.parametrize("digest", [cid.tree_digest, cid.root_digest])
def test_inside_the_scope_each_tree_is_walked_once_with_the_same_answer(
    tree, monkeypatch, digest
):
    unscoped = digest(tree)
    walks = _count_walks(monkeypatch)
    with cid.tree_digest_scope():
        answers = [digest(tree) for _ in range(3)]
        answers.append(digest(str(tree) + "/"))  # another spelling of the same root
        answers.append(_in_copied_context(lambda: digest(tree)))  # a request's worker
    assert answers == [unscoped] * 5
    assert len(walks) == 1


def test_a_parse_witness_digest_sees_an_edit_made_inside_the_scope(tree, monkeypatch):
    walks = _count_walks(monkeypatch)
    with cid.tree_digest_scope():
        before = cid.content_tree_digest(tree)
        (tree / "sub" / "b.h").write_text("edited mid-parse")
        after = cid.content_tree_digest(tree)
    assert before != after
    assert after == cid.content_tree_digest(tree)
    assert len(walks) == 3


def test_an_overlapping_request_never_reads_another_requests_digest(tree):
    """Request A's entry must not survive into request C just because an
    unrelated request B is still open."""
    a_started, a_done, edited = threading.Event(), threading.Event(), threading.Event()
    seen: dict[str, str] = {}

    def request(
        name: str, before: threading.Event | None, after: threading.Event
    ) -> None:
        with cid.tree_digest_scope():
            if before is not None:
                before.wait()
            seen[name] = cid.tree_digest(tree)
            after.set()

    def request_b() -> None:
        with cid.tree_digest_scope():
            a_started.set()
            edited.wait()  # stays open across A, the edit and C

    b = threading.Thread(target=request_b)
    b.start()
    a = threading.Thread(target=request, args=("a", a_started, a_done))
    a.start()
    a.join()
    (tree / "a.h").write_text("edited between requests")
    c_done = threading.Event()
    c = threading.Thread(target=request, args=("c", None, c_done))
    c.start()
    c.join()
    edited.set()
    b.join()
    assert seen["c"] != seen["a"]
    assert seen["c"] == cid.tree_digest(tree)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symlinks")
def test_a_dotdot_through_a_symlink_follows_filesystem_resolution(tmp_path, tree):
    other = tmp_path / "other"
    (other / "child").mkdir(parents=True)
    (other / "x.h").write_text("other tree")
    try:
        (tree / "link").symlink_to(other / "child", target_is_directory=True)
    except OSError:
        pytest.skip("cannot create a symlink here")
    through_link = os.path.join(str(tree), "link", "..")
    here, there = cid.tree_digest(tree), cid.tree_digest(other)
    assert here != there
    # Windows can resolve ".." before following the link. Compare with the
    # directory the host actually opens, outside and inside the memo scope.
    expected = here if os.path.samefile(tree, through_link) else there
    assert cid.tree_digest(through_link) == expected
    with cid.tree_digest_scope():
        assert (cid.tree_digest(tree), cid.tree_digest(through_link)) == (
            here,
            expected,
        )


def test_each_digest_kind_keeps_its_own_unscoped_answer_inside_the_scope(tree):
    kinds = (cid.tree_digest, cid.root_digest, cid.content_tree_digest)
    unscoped = [kind(tree) for kind in kinds]
    with cid.tree_digest_scope():
        scoped = [kind(tree) for kind in kinds]
        again = [kind(tree) for kind in reversed(kinds)][::-1]
    assert scoped == again == unscoped
    assert unscoped[0].startswith("dir:") and unscoped[1].startswith("root:")
