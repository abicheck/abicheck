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

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "inc"
    (root / "sub").mkdir(parents=True)
    (root / "api.h").write_text("int f(void);\n")
    (root / "sub" / "impl.hpp").write_text("int g(void);\n")
    return root


def _no_depfile_manifest(roots: list[Path]) -> cdm.DepManifest:
    deps = cdm.ParseDeps(enabled=False, project_roots=roots)
    try:
        manifest = deps.manifest(search_dirs=("/usr/include",), exclude=lambda _: False)
    finally:
        deps.close()
    assert manifest is not None
    return manifest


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
    manifest = _no_depfile_manifest([root, root / "api.h"])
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


def test_a_run_output_keys_by_name_and_appearance(tmp_path: Path) -> None:
    """A run's own `-o` under a root: its rewritten content is ignored, but
    its appearance changes the key (a header may `__has_include` it)."""
    from abicheck.extract.cache_input_digest import excluding_run_outputs

    root = _root(tmp_path)
    out = root / "out.h"
    with excluding_run_outputs([out]):
        absent = root_digest(root)
        out.write_text("1")
        present = root_digest(root)
        out.write_text("2, rewritten")
        assert root_digest(root) == present != absent


def test_fallback_validation_sees_a_run_output_rewrite(tmp_path: Path) -> None:
    """With no depfile, a run output under a root may be an included file:
    the manifest witnesses its content even while outputs are excluded."""
    from abicheck.extract.cache_input_digest import excluding_run_outputs

    root = _root(tmp_path)
    out = root / "detail.inc"
    out.write_text("int a;")
    with excluding_run_outputs([out]):
        manifest = _no_depfile_manifest([root])
        out.write_text('{"snapshot": 1}')
        assert not cdm.verify(manifest)


def test_a_fallback_parse_whose_root_changed_mid_parse_stores_nothing(
    tmp_path: Path,
) -> None:
    root = _root(tmp_path)
    table = root / "table.txt"
    table.write_text("1")
    deps = cdm.ParseDeps(enabled=False, project_roots=[root])
    try:
        table.write_text("2, edited during the parse")
        assert deps.manifest(search_dirs=(), exclude=lambda _: False) is None
    finally:
        deps.close()
    stable = cdm.ParseDeps(enabled=False, project_roots=[root])
    try:
        manifest = stable.manifest(search_dirs=(), exclude=lambda _: False)
        assert manifest is not None and cdm.verify(manifest)
    finally:
        stable.close()


def test_a_depfile_parse_that_got_no_depfile_rejects_a_mid_parse_edit(
    tmp_path: Path,
) -> None:
    """Depfiles requested but none written (a runner ignoring the flags):
    a root edited during the parse stores nothing (review follow-up)."""
    import os

    root = _root(tmp_path)
    table = root / "table.txt"
    table.write_text("1")
    deps = cdm.ParseDeps(project_roots=[root])
    try:
        table.write_text("2, edited during the parse")
        os.utime(table, ns=(1, 1))
        assert deps.manifest(search_dirs=(), exclude=lambda _: False) is None
    finally:
        deps.close()
    stable = cdm.ParseDeps(project_roots=[root])
    try:
        manifest = stable.manifest(search_dirs=(), exclude=lambda _: False)
        assert manifest is not None and cdm.verify(manifest)
    finally:
        stable.close()


@pytest.mark.parametrize("depfile", [None, "", "target:"])
def test_required_depfile_cannot_be_replaced_by_the_project_witness(
    tmp_path: Path, depfile: str | None
) -> None:
    root = _root(tmp_path)
    deps = cdm.ParseDeps(project_roots=[root])
    try:
        deps.args()
        if depfile is not None:
            deps.depfile.write_text(depfile)
        assert (
            deps.manifest(search_dirs=(), exclude=lambda _: False, require_depfile=True)
            is None
        )
    finally:
        deps.close()


def test_a_depfile_less_manifest_records_the_pre_parse_content(tmp_path: Path) -> None:
    """The stored witness is the content the parse started from, so an edit
    landing after the parse (between check and store) fails `verify` rather
    than being certified beside the older AST (review follow-up)."""
    root = _root(tmp_path)
    table = root / "table.txt"
    table.write_text("1")
    deps = cdm.ParseDeps(project_roots=[root])
    try:
        manifest = deps.manifest(search_dirs=(), exclude=lambda _: False)
    finally:
        deps.close()
    assert manifest is not None
    table.write_text("2, written after the parse")
    assert not cdm.verify(manifest)
