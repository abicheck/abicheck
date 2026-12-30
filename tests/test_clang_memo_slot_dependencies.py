"""The in-process AST memo handoff is gated by the parse's own dependency
manifest (review finding on PR 2257).

After a C-to-C++ self-heal the disk entry is written under the post-retry
key while the memo slot keeps the pre-retry key, so a lookup has no entry
to validate. A non-header file under an include root is not in the key
(`root_digest`), so editing it between the handoff's two calls must make
the follow-up miss and re-run clang; leaving it alone must keep the hit.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from _strict_process import StrictProcessRunner
from test_clang_self_heal_cache_key import (
    _as_runner,
    _fake_proc,
    _write_stdout_file,
)

from abicheck.extract import cache_dep_manifest, compiler_driver
from abicheck.extract.headers import toolchain
from abicheck.extract.headers.clang.backend import clang_header_dump
from abicheck.storage import cache_integrity, header_ast_cache as dumper_cache

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")


@pytest.mark.parametrize("handoff", ["memo-slot", "acquisition-table"])
@pytest.mark.parametrize("depfile", [False, True], ids=["root-witness", "depfile"])
@pytest.mark.parametrize("edit", [False, True])
def test_a_self_healed_memo_handoff_revalidates_its_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    edit: bool,
    depfile: bool,
    handoff: str,
) -> None:
    """Both in-request handoffs -- the thread's memo slot and the request's
    acquisition table -- serve a parse to a later consumer of the same key;
    each must re-check the parse's dependencies first."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    monkeypatch.setattr(compiler_driver, "clang_available", lambda *a, **k: True)
    monkeypatch.setattr(toolchain, "_detect_cpp_headers", lambda *a, **k: False)
    monkeypatch.setenv("ABICHECK_AUTO_SYSTEM_INCLUDES", "0")
    inc = tmp_path / "inc"
    inc.mkdir()
    table = inc / "table.txt"
    table.write_text("1\n")
    header = inc / "umbrella.h"
    header.write_text('#include "detail/impl.h"\n#include "table.txt"\n')

    def _lang(lang: str):
        return lambda argv: argv[argv.index("-x") + 1] == lang

    def _cxx_ok(argv, kwargs):
        if depfile and "-MF" in argv:
            # What clang writes: the parse read the header and the
            # included non-header `table.txt`.
            paths = " ".join(p.as_posix().replace(" ", "\\ ") for p in (header, table))
            Path(argv[argv.index("-MF") + 1]).write_text(f"out.o: {paths}\n")
        _write_stdout_file(kwargs, '{"kind": "TranslationUnitDecl", "inner": []}')
        return _fake_proc(returncode=0)

    c_fails = _fake_proc(stderr="fatal error: 'cstddef' file not found", returncode=1)
    strict = StrictProcessRunner()
    strict.expect(argv_matches=_lang("c"), returns=c_fails, label="C attempt")
    strict.expect(argv_matches=_lang("c++"), returns=_cxx_ok, label="C++ retry")
    runner = _as_runner(strict)
    memo = handoff == "memo-slot"
    scope = (
        dumper_cache.ast_memoize_scope()
        if memo
        else dumper_cache.ast_acquisition_scope()
    )
    with scope:
        clang_header_dump([header], [inc], memoize=memo, run_ast=runner)
        strict.assert_exhausted()
        if edit:  # stale handoff: the follow-up re-parses, healing again
            table.write_text("2, an included non-header changed\n")
            os.utime(table, ns=(1, 1))
            strict.expect(argv_matches=_lang("c"), returns=c_fails, label="C again")
            strict.expect(argv_matches=_lang("c++"), returns=_cxx_ok, label="C++ again")
        clang_header_dump([header], [inc], memoize=False, run_ast=runner)
    strict.assert_exhausted()
    strict.assert_call_count(4 if edit else 2)
    if depfile:  # the manifest is the depfile's, naming the read non-header
        from abicheck.storage.cache_integrity import DEPS_SUFFIX

        sidecars = cache.rglob(f"*{DEPS_SUFFIX}")
        assert any(str(table) in json.loads(f.read_text())["files"] for f in sidecars)


@pytest.mark.parametrize("valid", [True, False])
def test_a_slot_without_a_disk_entry_is_gated_by_its_own_check(
    tmp_path: Path, valid: bool
) -> None:
    root = {"tree": 1}
    dumper_cache.store_cached_ast("k", "clang", root, still_valid=lambda: valid)
    try:
        got = dumper_cache.load_cached_ast("k", "clang", tmp_path / "absent.json")
        assert (got is root) is valid
    finally:
        dumper_cache._ast_memo_slot.value = None


def test_a_disk_loaded_handoff_is_bound_to_the_manifest_it_was_loaded_with(
    tmp_path: Path,
) -> None:
    """AST A is loaded and handed off; an included non-header changes and AST
    B is published under the same key (the key ignores non-header content).
    The handoff must not serve A against B's fresh manifest."""
    inc = tmp_path / "inc"
    inc.mkdir()
    table = inc / "table.txt"
    table.write_text("1\n")
    entry = tmp_path / "entry.json"

    def publish(tree: dict[str, object]) -> None:
        entry.write_text(json.dumps(tree))
        cache_integrity.record_digest(entry)
        trees = cache_dep_manifest.project_root_trees([inc])
        cache_dep_manifest.write_sidecar(
            entry, cache_dep_manifest.DepManifest(trees=trees)
        )

    publish({"ast": "A"})
    gate = cache_dep_manifest.entry_gate
    with dumper_cache.ast_memoize_scope():
        first = dumper_cache.load_cached_ast("k", "clang", entry, entry_gate=gate)
        assert first == {"ast": "A"}
        table.write_text("2, changed\n")
        os.utime(table, ns=(1, 1))
        publish({"ast": "B"})
        again = dumper_cache.load_cached_ast("k", "clang", entry, entry_gate=gate)
    assert again == {"ast": "B"}


@pytest.mark.parametrize("valid", [True, False])
def test_the_acquisition_table_re_acquires_a_result_that_is_no_longer_valid(
    valid: bool,
) -> None:
    produced: list[int] = []
    checked: list[int] = []

    def producer() -> int:
        produced.append(len(produced))
        return produced[-1]

    def witness(run):  # type: ignore[no-untyped-def]
        result = run()
        return result, lambda: checked.append(result) or valid

    with dumper_cache.ast_acquisition_scope():
        got = [
            dumper_cache.run_ast_acquisition("castxml", "k", producer, None, witness)
            for _ in range(3)
        ]
    # The producer's own result is never checked against itself; a shared one
    # is, against the check its own production bound, and a failed check
    # replaces it with a fresh acquisition.
    assert got == ([0, 0, 0] if valid else [0, 1, 2])
    assert produced == ([0] if valid else [0, 1, 2])
    assert checked == ([0, 0] if valid else [0, 1])


def _parse_noting(*deps: Path):  # type: ignore[no-untyped-def]
    """A producer whose parses read *deps*, one noted manifest per file --
    a raw parse plus a join's, say. ``None`` notes a failed capture."""

    def produce() -> str:
        for dep in deps:
            cache_dep_manifest.note(
                None if dep is None else cache_dep_manifest.build_manifest([str(dep)])
            )
        return "ast"

    return produce


@pytest.mark.parametrize("edited", [None, "raw", "join"])
def test_a_witness_covers_every_parse_its_producer_used(
    tmp_path: Path, edited: str | None
) -> None:
    files = {"raw": tmp_path / "raw.h", "join": tmp_path / "config.txt"}
    for f in files.values():
        f.write_text("1\n")
    _, gate = cache_dep_manifest.witnessed(_parse_noting(*files.values()))
    if edited is not None:
        files[edited].write_text("2, edited\n")
    with cache_dep_manifest.recording() as served:
        assert gate() is (edited is None)
    # A served result joins the caller's own recording only when it held.
    assert (served.items == []) is (edited is not None)


def test_a_witness_is_bound_to_its_own_parse_not_the_latest(tmp_path: Path) -> None:
    table = tmp_path / "table.txt"
    table.write_text("old\n")
    _, old_gate = cache_dep_manifest.witnessed(_parse_noting(table))
    table.write_text("new, longer\n")
    _, new_gate = cache_dep_manifest.witnessed(_parse_noting(table))
    assert (old_gate(), new_gate()) == (False, True)


@pytest.mark.parametrize(
    ("deps", "shared"), [((), True), ((None,), False), (("file", None), False)]
)
def test_a_failed_capture_is_never_shared_but_no_parse_is(
    tmp_path: Path, deps: tuple[str | None, ...], shared: bool
) -> None:
    f = tmp_path / "a.h"
    f.write_text("x\n")
    paths = [None if d is None else f for d in deps]
    _, gate = cache_dep_manifest.witnessed(_parse_noting(*paths))
    assert gate() is shared
