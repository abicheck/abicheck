# SPDX-License-Identifier: Apache-2.0
"""A comparison starts at most one ``c++filt`` per batch, never one per name.

On a 2,500-class library the L0 export check built
``qualified_name_table`` before any detector had batch-demangled the
names, and started 7,500 ``c++filt`` processes, about 30% of the compare.
Invariant: the number of processes does not grow with the number of
names. Oracle: a count of real ``c++filt`` invocations, taken at the
subprocess boundary rather than from the cache's own bookkeeping.
"""

from __future__ import annotations

import shutil

import pytest

from abicheck import demangle
from abicheck.compare.demangle_warm import (
    comparison_demangle_scope,
    comparison_mangled_names,
)
from abicheck.compare.template_surface import qualified_name_table
from abicheck.model import AbiSnapshot, Function, Variable, Visibility
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol

pytestmark = pytest.mark.skipif(
    shutil.which("c++filt") is None, reason="needs binutils c++filt"
)


def _mangled(i: int, tag: str) -> str:
    leaf = f"{tag}f{i}"
    return f"_ZN3lib{len(leaf)}{leaf}Ei"


def _snapshot(n: int, tag: str, *, name_is_symbol: bool) -> AbiSnapshot:
    """*n* functions whose names need demangling: the bare leaf a header
    dump records, or (the L0 symbols-only view) the symbol itself."""
    functions = [
        Function(
            name=_mangled(i, tag) if name_is_symbol else f"{tag}f{i}",
            mangled=_mangled(i, tag),
            return_type="int",
            visibility=Visibility.ELF_ONLY if name_is_symbol else Visibility.PUBLIC,
        )
        for i in range(n)
    ]
    leaf = f"{tag}v"
    variables = [Variable(name=leaf, mangled=f"_ZN3lib{len(leaf)}{leaf}E", type="int")]
    elf = ElfMetadata(symbols=[ElfSymbol(name=f.mangled) for f in functions])
    return AbiSnapshot(
        library="libw.so",
        version="1",
        functions=functions,
        variables=variables,
        elf=elf,
    )


@pytest.fixture
def spawns(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    demangle._reset_demangle_batch_cache()
    monkeypatch.setattr(demangle, "_cxxfilt_import_confirmed_missing", True)
    # Force the c++filt process path even where the optional in-process
    # cxxfilt module is installed: the batch tries it first.
    monkeypatch.setattr(
        demangle, "_batch_phase2_cxxfilt", lambda uncached, result: list(uncached)
    )
    calls: list[int] = []
    real = demangle._run_cppfilt

    def counting(cmd, names):
        calls.append(len(names))
        return real(cmd, names)

    monkeypatch.setattr(demangle, "_run_cppfilt", counting)
    yield calls
    demangle._reset_demangle_batch_cache()


@pytest.mark.parametrize("n", [1, 40, 320])
@pytest.mark.parametrize("name_is_symbol", [False, True])
def test_qualified_name_table_demangles_in_one_batch(spawns, n, name_is_symbol):
    snap = _snapshot(n, f"q{n}{int(name_is_symbol)}", name_is_symbol=name_is_symbol)
    table = qualified_name_table(snap)
    assert len(spawns) <= 1
    # The names are the demangled, namespace-qualified spellings.
    tag = f"q{n}{int(name_is_symbol)}"
    assert {table[id(f)] for f in snap.declarations.functions} == {
        f"lib::{tag}f{i}(int)" for i in range(n)
    }


@pytest.mark.parametrize("n", [1, 40, 320])
def test_after_the_warm_no_single_name_lookup_starts_a_process(spawns, n):
    old = _snapshot(n, f"o{n}", name_is_symbol=False)
    new = _snapshot(n, f"n{n}", name_is_symbol=True)
    with comparison_demangle_scope(old, new):
        assert len(spawns) == 1
        for name in comparison_mangled_names(old, new):
            assert demangle.demangle(name) is not None
            assert demangle.demangle_one_batched(name) is not None
    assert len(spawns) == 1


def test_warm_collects_declarations_and_exports_once(spawns):
    snap = _snapshot(5, "c", name_is_symbol=False)
    names = comparison_mangled_names(snap, snap, None)
    assert len(names) == len(set(names)) == 6  # 5 functions + 1 variable


def test_oversized_batch_stays_available_only_during_comparison(spawns, monkeypatch):
    monkeypatch.setattr(demangle, "_BATCH_CACHE_MAX", 3)
    snap = _snapshot(5, "s", name_is_symbol=False)
    names = comparison_mangled_names(snap)
    with comparison_demangle_scope(snap):
        demangle._reset_demangle_batch_cache()  # simulate process-cache eviction
        assert len(demangle.demangle_batch(names)) == len(names)
        assert all(demangle.demangle_one_batched(name) for name in names)
        assert all(demangle.demangle(name) for name in names)
        assert spawns == [len(names)]
    assert demangle.demangle_one_batched(names[0])
    assert spawns == [len(names), 1]


def test_warm_is_skipped_above_the_comparison_bound(spawns, monkeypatch):
    monkeypatch.setattr(demangle, "_BATCH_CACHE_MAX", 3)
    monkeypatch.setattr("abicheck.compare.demangle_warm._COMPARISON_CACHE_MAX", 4)
    with comparison_demangle_scope(_snapshot(5, "s", name_is_symbol=False)):
        pass
    assert spawns == []


@pytest.mark.parametrize("count", [4, 29])
def test_compare_retains_the_batch_through_disposition(spawns, monkeypatch, count):
    from abicheck.checker import compare
    from abicheck.post_processing import DetectCppPatterns

    old = _snapshot(count, "old", name_is_symbol=True)
    new = _snapshot(count, "new", name_is_symbol=True)
    names = comparison_mangled_names(old, new)
    monkeypatch.setattr(demangle, "_BATCH_CACHE_MAX", 3)
    run = DetectCppPatterns.run
    observed = []

    def inspect_batch(step, changes, context):
        demangle._reset_demangle_batch_cache()
        start = len(spawns)
        assert all(demangle.demangle_one_batched(name) for name in names)
        observed.append(len(spawns) - start)
        return run(step, changes, context)

    monkeypatch.setattr(DetectCppPatterns, "run", inspect_batch)
    compare(old=old, new=new)
    assert observed == [0]
    demangle._reset_demangle_batch_cache()
    start = len(spawns)
    assert demangle.demangle_one_batched(names[0])
    assert spawns[start:] == [1]


def test_warm_is_skipped_in_reference_mode(spawns, monkeypatch):
    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    with comparison_demangle_scope(_snapshot(5, "r", name_is_symbol=False)):
        pass
    assert spawns == []


def test_report_keeps_its_batch_through_finding_serialization(spawns, monkeypatch):
    from abicheck.checker import Change, DiffResult, Verdict
    from abicheck.model.change_catalog.kinds import ChangeKind
    from abicheck.report import change_json
    from abicheck.report.document_builder import build_report_document

    changes = [
        Change(
            kind=ChangeKind.FUNC_REMOVED, symbol=_mangled(i, "r"), description="removed"
        )
        for i in range(9)
    ]
    result = DiffResult(
        library="lib.so",
        old_version="1",
        new_version="2",
        changes=changes,
        verdict=Verdict.BREAKING,
    )
    prewarm = change_json.prewarm_change_demangling

    def evict(result):
        names = prewarm(result)
        demangle._reset_demangle_batch_cache()
        return names

    monkeypatch.setattr(change_json, "prewarm_change_demangling", evict)
    document = build_report_document(result).to_mapping()
    assert [row["demangled_symbol"] for row in document["changes"]] == [
        f"lib::rf{i}(int)" for i in range(len(changes))
    ]
    assert spawns == [len(changes)]


@pytest.mark.parametrize("brk", ["\n", "\r", "\r\n"])
@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_name_with_a_line_break_never_shifts_other_answers(
    spawns: list[int], position: int, brk: str
) -> None:
    good = ["_Z3foov", "_Z3barv", "_Z3bazv"]
    bad = f"_Z3quxv{brk}_Z3zapv"
    names = list(good)
    names.insert(position, bad)
    out = demangle.demangle_batch(names)
    assert bad not in out
    assert [out[n] for n in good] == ["foo()", "bar()", "baz()"]
