"""The in-process AST memo handoff is gated by the parse's own dependency
manifest (review finding on PR 2257).

After a C-to-C++ self-heal the disk entry is written under the post-retry
key while the memo slot keeps the pre-retry key, so a lookup has no entry
to validate. A non-header file under an include root is not in the key
(`root_digest`), so editing it between the handoff's two calls must make
the follow-up miss and re-run clang; leaving it alone must keep the hit.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_clang_self_heal_cache_key import (
    _as_runner,
    _fake_proc,
    _write_stdout_file,
)

from abicheck.extract import compiler_driver
from abicheck.extract.headers import toolchain
from abicheck.extract.headers.clang.backend import clang_header_dump
from abicheck.storage import header_ast_cache as dumper_cache


@pytest.mark.parametrize("depfile", [False, True], ids=["root-witness", "depfile"])
@pytest.mark.parametrize("edit", [False, True])
def test_a_self_healed_memo_handoff_revalidates_its_dependencies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, edit: bool, depfile: bool
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(compiler_driver, "clang_available", lambda *a, **k: True)
    monkeypatch.setattr(toolchain, "_detect_cpp_headers", lambda *a, **k: False)
    monkeypatch.setenv("ABICHECK_AUTO_SYSTEM_INCLUDES", "0")
    inc = tmp_path / "inc"
    inc.mkdir()
    table = inc / "table.txt"
    table.write_text("1\n")
    header = inc / "umbrella.h"
    header.write_text('#include "detail/impl.h"\n#include "table.txt"\n')
    calls = {"n": 0}

    def _run(cmd, **kwargs):
        calls["n"] += 1
        if cmd[cmd.index("-x") + 1] == "c":
            return _fake_proc(
                stderr="fatal error: 'cstddef' file not found", returncode=1
            )
        if depfile and "-MF" in cmd:
            # What clang writes: the parse read the header and the
            # included non-header `table.txt`.
            Path(cmd[cmd.index("-MF") + 1]).write_text(f"out.o: {header} {table}\n")
        _write_stdout_file(kwargs, '{"kind": "TranslationUnitDecl", "inner": []}')
        return _fake_proc(returncode=0)

    runner = _as_runner(_run)
    with dumper_cache.ast_memoize_scope():
        clang_header_dump([header], [inc], memoize=True, run_ast=runner)
        assert calls["n"] == 2  # C attempt + C++ retry
        if edit:
            table.write_text("2, an included non-header changed\n")
            os.utime(table, ns=(1, 1))
        clang_header_dump([header], [inc], memoize=False, run_ast=runner)
    if depfile:  # the manifest is the depfile's, naming the read non-header
        from abicheck.storage.cache_integrity import DEPS_SUFFIX

        sidecars = list((tmp_path / "cache").rglob(f"*{DEPS_SUFFIX}"))
        assert sidecars and any(str(table) in f.read_text() for f in sidecars)
    # Unchanged: the handoff is served. Edited: it is stale and clang reruns.
    assert (calls["n"] > 2) is edit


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
