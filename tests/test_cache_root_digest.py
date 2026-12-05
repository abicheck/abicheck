"""Project include roots key on header content plus file names.

Bug class ``cache.key_identity_must_equal_parse_input_content``: a report,
log or snapshot written beside the headers changed every cache key that
folded the root, so the next dump/compare re-parsed everything. Such files
now enter the key by name; a parse that read one lists it in its depfile,
and a parse with no depfile records the root's full content instead.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.extract import cache_dep_manifest as cdm
from abicheck.extract.cache_input_digest import root_digest, tree_digest


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "inc"
    (root / "sub").mkdir(parents=True)
    (root / "api.h").write_text("int f(void);\n")
    (root / "sub" / "impl.hpp").write_text("int g(void);\n")
    return root


REWRITTEN = ["report.json", "out.abi.json.zst", "build.log", "sub/notes.md", "x.sarif"]


@pytest.mark.parametrize("rel", REWRITTEN)
def test_rewriting_an_existing_output_file_keeps_the_key(
    tmp_path: Path, rel: str
) -> None:
    root = _root(tmp_path)
    target = root / rel
    target.write_text("1")
    before = root_digest(root)
    target.write_text("2, and longer")
    assert root_digest(root) == before
    # The oracle: the full content digest sees the same edit.
    full_before = tree_digest(root)
    target.write_text("3")
    assert tree_digest(root) != full_before


@pytest.mark.parametrize(
    "rel",
    ["api.h", "sub/impl.hpp", "cfg.def", "vector", "x.inl", "y.tcc", "m.modulemap"],
)
def test_a_parse_readable_edit_changes_the_key(tmp_path: Path, rel: str) -> None:
    root = _root(tmp_path)
    target = root / rel
    target.write_text("// v1\n")
    before = root_digest(root)
    target.write_text("// v2\n")
    assert root_digest(root) != before


@pytest.mark.parametrize("rel", ["new.h", "new.json", "sub/new.log", "deep/a.txt"])
def test_a_file_appearing_or_disappearing_changes_the_key(
    tmp_path: Path, rel: str
) -> None:
    root = _root(tmp_path)
    before = root_digest(root)
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x")
    assert root_digest(root) != before
    target.unlink()
    assert root_digest(root) == before


def test_a_file_valued_include_still_digests_its_content(tmp_path: Path) -> None:
    forced = tmp_path / "force.json"
    forced.write_text("1")
    before = root_digest(forced)
    forced.write_text("2")
    assert root_digest(forced) != before


def test_a_parse_without_a_depfile_records_full_root_content(tmp_path: Path) -> None:
    root = _root(tmp_path)
    (root / "report.json").write_text("1")
    manifest = cdm.fallback_manifest(["/usr/include"], [root, root / "api.h"])
    assert set(manifest.trees) == {str(root)}
    assert cdm.verify(manifest)
    (root / "report.json").write_text("2")
    assert not cdm.verify(manifest)


def test_a_depfile_manifest_validates_a_read_non_header(tmp_path: Path) -> None:
    root = _root(tmp_path)
    data = root / "table.json"
    data.write_text("1")
    manifest = cdm.build_manifest([str(root / "api.h"), str(data)])
    assert manifest is not None and cdm.verify(manifest)
    data.write_text("2")
    assert not cdm.verify(manifest)
