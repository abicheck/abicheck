# SPDX-License-Identifier: Apache-2.0
"""The joins of one CastXML dump read one clang tree, probed once."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract import cache_dep_manifest
from abicheck.extract.cache_dep_manifest import DepManifest
from abicheck.extract.headers.castxml.shared_clang_tree import SharedClangTree
from abicheck.storage import header_ast_cache
from abicheck.storage.ast_handoff import AstHandoff, ast_handoff_scope

_H = [Path("a.hpp")]


class _Clang:
    """Stands for ``clang_header_dump``: a new tree and a manifest per call."""

    def __init__(self, failures: int = 0) -> None:
        self.calls: list[dict[str, Any]] = []
        self.failures = failures

    def __call__(self, headers: list[Path], *args: Any, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if len(self.calls) <= self.failures:
            raise SnapshotError("clang failed")
        cache_dep_manifest.note(DepManifest(files={str(headers[0]): "digest"}))
        kwargs["_surface_key_out"].append(f"key{len(self.calls)}")
        return {"kind": "TranslationUnitDecl"}, None, True


def test_every_later_reader_gets_the_first_tree_and_its_dependencies() -> None:
    clang, tree = _Clang(), SharedClangTree()
    roots, manifests = [], []
    for memoize in (True, None, False):
        with cache_dep_manifest.recording() as rec:
            roots.append(tree.acquire(clang, _H, "c++", memoize=memoize, lang="c++")[0])
        manifests.append(rec.manifest())
    assert len(clang.calls) == 1
    assert all(root is roots[0] for root in roots)
    assert manifests == [DepManifest(files={"a.hpp": "digest"})] * 3
    assert tree.stored_as == ["key1"]


@pytest.mark.parametrize(
    ("headers", "args", "kwargs"),
    [
        ([Path("b.hpp")], ("c++",), {"lang": "c++"}),
        (_H, ("g++",), {"lang": "c++"}),
        (_H, ("c++",), {"lang": "c"}),
        (_H, ("c++",), {"lang": "c++", "sysroot": Path("/s")}),
    ],
)
def test_other_inputs_are_another_parse(
    headers: list[Path], args: tuple[str, ...], kwargs: dict[str, Any]
) -> None:
    clang, tree = _Clang(), SharedClangTree()
    first = tree.acquire(clang, _H, "c++", lang="c++")[0]
    assert tree.acquire(clang, headers, *args, **kwargs)[0] is not first
    assert tree.stored_as == ["key2"]


def test_the_first_reader_waits_for_the_graphs_document() -> None:
    """Whichever join is first: the vector join did not wait, and a ``dump`` of
    SVS ran the same clang command twice, 18 s each."""
    done: list[str] = []

    class Handoff(AstHandoff):
        def wait_stored(self) -> None:
            done.append("stored")

    def clang(*args: Any, **kwargs: Any) -> Any:
        done.append("read")
        return _Clang()(*args, **kwargs)

    tree = SharedClangTree()
    with ast_handoff_scope(Handoff()):
        tree.acquire(clang, _H)
        tree.acquire(clang, _H)
    assert done == ["stored", "read"]


def test_a_failure_is_not_kept() -> None:
    clang, tree = _Clang(failures=1), SharedClangTree()
    with pytest.raises(SnapshotError):
        tree.acquire(clang, _H)
    assert tree.acquire(clang, _H)[0] is tree.acquire(clang, _H)[0]
    assert len(clang.calls) == 2


def test_a_dropped_tree_is_held_by_neither_the_joins_nor_the_memo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clang, tree = _Clang(), SharedClangTree()
    slot = header_ast_cache._ast_memo_slot
    root = tree.acquire(clang, _H)[0]
    slot.value = ("clang", "key", root)
    tree.drop()
    assert slot.value is None
    assert tree.acquire(clang, _H)[0] is not root

    other = ("clang", "key", {"kind": "TranslationUnitDecl"})
    slot.value = other
    tree.drop()
    assert slot.value is other
    slot.value = None


@pytest.mark.integration
@pytest.mark.parametrize("prefetched", [False, True])
def test_a_dump_with_every_join_probes_the_tree_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefetched: bool
) -> None:
    from abicheck.extract.headers.castxml.backend import castxml_dump
    from abicheck.extract.headers.clang import backend as clang_backend

    rounds: list[int] = []
    probes = clang_backend.record_header_probes
    monkeypatch.setattr(
        clang_backend,
        "record_header_probes",
        lambda *a, **k: (rounds.append(1), probes(*a, **k))[1],
    )
    header = tmp_path / "api.hpp"
    header.write_text(
        "typedef float vec __attribute__((vector_size(32)));\n"
        "struct S { vec v; };\n"
        "template <class T> inline constexpr int size_v = sizeof(T);\n"
        "template <class T> struct Box { T t; };\n"
        "int f(const Box<int>&, vec) noexcept;\n"
    )
    # The vector join asks first. A wait only in the later semantic join
    # would let it launch clang while the graph was still writing its AST.
    handoff = AstHandoff()
    handoff.stored()
    before_wait: list[int] = []
    wait = handoff.wait_stored

    def record_wait() -> None:
        before_wait.append(len(rounds))
        wait()

    monkeypatch.setattr(handoff, "wait_stored", record_wait)
    with ast_handoff_scope(handoff if prefetched else None):
        castxml_dump([header], [], compiler="c++")
    assert before_wait == ([0] if prefetched else [])
    assert rounds == [1]
