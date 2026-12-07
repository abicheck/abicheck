# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""A before-parse witness may be shared within one request; the after-parse
check never is, so an edit made after the shared witness still stores
nothing."""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.extract import cache_dep_manifest as cdm, cache_input_digest as cid


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "include"
    (root / "sub").mkdir(parents=True)
    (root / "a.h").write_text("int a;\n", encoding="utf-8")
    (root / "sub" / "b.h").write_text("int b;\n", encoding="utf-8")
    return root


def _counting(monkeypatch) -> list[str]:
    walks: list[str] = []
    real = cid._walk_tree_digest

    def walk(root, *a, **kw):
        walks.append(str(root))
        return real(root, *a, **kw)

    monkeypatch.setattr(cid, "_walk_tree_digest", walk)
    return walks


def test_the_witness_equals_the_content_digest(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    with cid.tree_digest_scope():
        assert cid.content_tree_witness(root) == cid.content_tree_digest(root)
    assert cid.content_tree_witness(root) == cid.content_tree_digest(root)


def test_one_walk_per_request_for_every_before_parse_witness(
    tmp_path: Path, monkeypatch
) -> None:
    root = _tree(tmp_path)
    walks = _counting(monkeypatch)
    with cid.tree_digest_scope():
        first = cdm.ParseDeps(enabled=False, project_roots=[root])
        second = cdm.ParseDeps(enabled=False, project_roots=[root])
    assert first.witness == second.witness
    assert walks == [str(root)]
    for deps in (first, second):
        deps.close()


def test_outside_a_request_every_witness_walks(tmp_path: Path, monkeypatch) -> None:
    root = _tree(tmp_path)
    walks = _counting(monkeypatch)
    a = cdm.ParseDeps(enabled=False, project_roots=[root])
    b = cdm.ParseDeps(enabled=False, project_roots=[root])
    assert walks == [str(root), str(root)]
    a.close()
    b.close()


def test_an_edit_after_the_shared_witness_stores_nothing(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    with cid.tree_digest_scope():
        early = cdm.ParseDeps(enabled=False, project_roots=[root])
        assert early.manifest(search_dirs=[], exclude=lambda p: False) is not None
        # Edited after the request's witness, before a later parse starts.
        (root / "a.h").write_text("int a; int edited;\n", encoding="utf-8")
        late = cdm.ParseDeps(enabled=False, project_roots=[root])
        assert late.witness == early.witness, "the shared witness predates the edit"
        # The after-parse side walks the tree as it is now: no manifest.
        assert late.manifest(search_dirs=[], exclude=lambda p: False) is None
    for deps in (early, late):
        deps.close()


def test_the_after_parse_check_is_never_served_from_the_scope(
    tmp_path: Path, monkeypatch
) -> None:
    root = _tree(tmp_path)
    with cid.tree_digest_scope():
        deps = cdm.ParseDeps(enabled=False, project_roots=[root])
        walks = _counting(monkeypatch)
        manifest = deps.manifest(search_dirs=[], exclude=lambda p: False)
    assert manifest is not None and manifest.trees == deps.witness
    assert walks == [str(root)], "the after-parse side walks afresh"
    deps.close()


def test_include_resolution_is_shared_per_scope_and_falls_back_on_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.extract import quoted_include_expansion as qie

    header = tmp_path / "a.h"
    header.write_text('#include "b.h"\n', encoding="utf-8")
    (tmp_path / "b.h").write_text("int b;\n", encoding="utf-8")
    calls: list[Path] = []
    real = Path.resolve

    def resolve(self: Path, *a: object, **k: object) -> Path:
        calls.append(self)
        if self.name == "b.h":
            raise OSError("unreadable link")
        return real(self)

    monkeypatch.setattr(Path, "resolve", resolve)
    with qie.include_resolution_scope():
        first = qie._expand_with_quoted_includes([header])
        second = qie._expand_with_quoted_includes([header])
    assert [p.name for p in first] == ["a.h", "b.h"] == [p.name for p in second]
    assert len(calls) == 2, "each path resolved once per scope"
