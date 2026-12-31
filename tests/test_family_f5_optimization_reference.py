# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Harness H5: every optimization produces the reference answer (family F5).

Plan: ``docs/contribute/plans/defect-family-harnesses.md`` § H5. Family
members: #1336 (release-pool spelling caches), #1361 (gc census in workers),
#1340/#1357 (projection sidecar), #1331 (one of several equivalent paths),
#1306 (warm cache per member), #1245, #1371, #1359.

Each cell runs the real ``compare`` CLI in optimized and reference mode and
checks that the reports match after volatile fields are removed. Bypass, pool
grant and disk-cache counters verify that both configurations ran.

Reference mode is the production ``ABICHECK_REFERENCE_MODE=1`` switch
(design-hardening plan, Phase 4): every cache goes through ``execution_cache``,
which bypasses and counts in reference mode, and every pool runs inline.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _family_f5_coverage import COVERAGE, B, D, F, H, L, M, R
from _family_f5_support import (
    VOLATILE_FIELDS,
    DiskCacheSpy,
    GrantSpy,
    ReferenceMode,
    Site,
    cache_info_totals,
    canonical_report,
    clear_functools,
    first_difference,
    functools_objects,
    memoized_callable,
    scan_optimization_sites,
)
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)
from abicheck.model.macho_facts import MachoExport, MachoMetadata
from abicheck.serialization import save_snapshot, snapshot_to_json

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import example_catalog  # noqa: E402

from abicheck.workflows.dump.cache import api as dump_cache_api
from tests._abicheck_subprocess import abicheck_command

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")

_SITES = scan_optimization_sites()


def _cell_sites(cell: str) -> list[str]:
    return sorted(k for k, v in COVERAGE.items() if v == cell)


# ── inventory completeness ──────────────────────────────────────────────────


@pytest.mark.repo_scan
def test_inventory_has_no_unlisted_site() -> None:
    """A new cache/memo/pool under ``abicheck/`` must be placed in COVERAGE."""
    missing = sorted({s.key for s in _SITES} - COVERAGE.keys())
    assert not missing, (
        "new optimization site(s) with no H5 coverage entry:\n" + "\n".join(missing)
    )


@pytest.mark.repo_scan
def test_inventory_has_no_stale_entry() -> None:
    stale = sorted(COVERAGE.keys() - {s.key for s in _SITES})
    assert not stale, "COVERAGE names site(s) the scan no longer finds:\n" + "\n".join(
        stale
    )


def test_every_coverage_value_is_a_known_cell_or_a_reasoned_gap() -> None:
    cells = {R, B, H, D, L, F, M, "release.threads", "binary.sides"}
    bad = {
        k: v
        for k, v in COVERAGE.items()
        if v not in cells and not (v.startswith("UNCOVERED: ") and len(v) > 20)
    }
    assert not bad, bad
    # Most memo sites must be covered, or the harness is decorative.
    memo = [k for k in COVERAGE if "::pool::" not in k]
    covered = [k for k in memo if not COVERAGE[k].startswith("UNCOVERED")]
    assert len(covered) >= 29, (
        len(covered),
        len(memo),
    )  # floor: today's count; raise, never lower


def test_scanner_finds_each_site_kind_on_a_synthetic_module(tmp_path: Path) -> None:
    """The scanner's own contract, independent of today's tree (a scanner
    that found nothing would make both completeness tests vacuous)."""
    pkg = tmp_path / "abicheck"
    pkg.mkdir()
    (pkg / "m.py").write_text(
        "from abicheck.model.execution_cache import *\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "_MEM = MemoryCache('m.mem')\n_SC: ScopedCache = ScopedCache('m.sc')\n"
        "_SH = SharedScopedCache('m.sh')\n_IM = InstanceMemo('m.im', '_a')\n"
        "_DC = DiskCache('m.dc')\n_RS = register_cache('m.rs', 'registered')\n"
        "_NOT_A_CACHE = {'a': 1}\n"
        "@memoized(maxsize=4)\ndef f(x): return x\n"
        "@memoize_header_scan(len)\ndef g(x): return x\n"
        "def factory():\n    return MemoryCache('m.inner')\n"
        "class C:\n    @memoized_property\n    def p(self): return 1\n"
        "    def run(self):\n        with ThreadPoolExecutor(2) as a, ThreadPoolExecutor(3) as b: pass\n"
    )
    keys = {s.key for s in scan_optimization_sites(pkg)}
    assert keys == {
        "abicheck.m::memory_cache::_MEM",
        "abicheck.m::scoped_cache::_SC",
        "abicheck.m::shared_scoped_cache::_SH",
        "abicheck.m::instance_memo::_IM",
        "abicheck.m::disk_cache::_DC",
        "abicheck.m::registered::_RS",
        "abicheck.m::memoized::f",
        "abicheck.m::header_scan::g",
        "abicheck.m::memory_cache::factory->MemoryCache",
        "abicheck.m::memoized_property::C.p",
        "abicheck.m::pool::C.run->ThreadPoolExecutor",
        "abicheck.m::pool::C.run->ThreadPoolExecutor#2",
    }


def test_volatile_table_states_a_reason_for_every_field() -> None:
    assert VOLATILE_FIELDS
    assert all(len(reason) > 20 for reason in VOLATILE_FIELDS.values())
    # Only volatile keys are removed; everything else survives canonicalisation.
    doc = '{"verdict": "BREAKING", "elapsed_s": 1.5, "nested": [{"created_at": "x", "k": 1}]}'
    assert canonical_report(doc) == canonical_report(
        '{"verdict": "BREAKING", "nested": [{"k": 1}]}'
    )
    assert canonical_report(doc) != canonical_report(
        '{"verdict": "COMPATIBLE", "nested": [{"k": 1}]}'
    )


# ── fixtures ────────────────────────────────────────────────────────────────


def _release_dirs(root: Path, members: int = 4) -> tuple[Path, Path]:
    """A multi-member release whose members share type spellings (the
    contention #1336 needed), with a removal, a layout change and no-change
    members, so the report carries findings of several kinds."""
    old, new = root / "old", root / "new"
    old.mkdir(parents=True)
    new.mkdir(parents=True)

    def dense(extra: bool) -> RecordType:
        fields = [
            TypeField(name="r", type="int", offset_bits=0),
            TypeField(name="c", type="int", offset_bits=32),
        ]
        if extra:
            fields.append(TypeField(name="z", type="int", offset_bits=64))
        return RecordType(
            name="onemock::dense",
            kind="struct",
            size_bits=96 if extra else 64,
            fields=fields,
        )

    for i in range(members):
        lib = f"libm{i}.so"
        funcs = [
            Function(
                name=f"onemock::f{i}",
                mangled=f"_ZN7onemock2f{i}EPNS_5denseE",
                return_type="int",
                params=[Param(name="d", type="onemock::dense *")],
                visibility=Visibility.PUBLIC,
            ),
            Function(
                name=f"onemock::g{i}",
                mangled=f"_ZN7onemock2g{i}ERKNS_5denseE",
                return_type="const onemock::dense &",
                params=[Param(name="d", type="const onemock::dense &")],
                visibility=Visibility.PUBLIC,
            ),
            Function(
                name=f"h{i}",
                mangled=f"h{i}",
                return_type="unsigned long",
                params=[Param(name="n", type="unsigned long int")],
                visibility=Visibility.PUBLIC,
            ),
        ]
        new_funcs = funcs[:2] if i % 2 else list(funcs)
        if i == 0:
            # A parameter-type change whose two spellings share a prefix: a
            # type-spelling cache keyed on less than the whole spelling
            # (the #1331/#1336 shape) answers the second from the first.
            new_funcs.append(
                Function(
                    name="k0",
                    mangled="k0",
                    return_type="int",
                    params=[Param(name="n", type="unsigned long")],
                    visibility=Visibility.PUBLIC,
                )
            )
            funcs = [
                *funcs,
                Function(
                    name="k0",
                    mangled="k0",
                    return_type="int",
                    params=[Param(name="n", type="unsigned int")],
                    visibility=Visibility.PUBLIC,
                ),
            ]
        (old / f"{lib}.json").write_text(
            snapshot_to_json(
                AbiSnapshot(
                    library=lib,
                    version="1",
                    functions=funcs,
                    types=[dense(False)],
                    from_headers=True,
                )
            )
        )
        (new / f"{lib}.json").write_text(
            snapshot_to_json(
                AbiSnapshot(
                    library=lib,
                    version="2",
                    functions=new_funcs,
                    types=[dense(i == 2)],
                    from_headers=True,
                )
            )
        )
    return old, new


def _run(*args: str) -> str:
    result = CliRunner().invoke(main, ["compare", *args, "-o", "json=-"])
    assert result.exit_code in (0, 1, 2, 4), (
        result.exit_code,
        result.stdout[-2000:],
        result.stderr[-2000:] if result.stderr_bytes else "",
    )
    assert result.stdout.strip(), "compare wrote no JSON report"
    return canonical_report(result.stdout)


def _assert_same(optimized: str, reference: str, cell: str) -> None:
    assert optimized == reference, (
        f"H5 violation in cell {cell}: {first_difference(optimized, reference)}"
    )


def _memo_sites() -> list[Site]:
    return [s for s in _SITES if s.kind != "pool"]


def _import_all() -> dict[str, Any]:
    import importlib

    for s in _SITES:
        importlib.import_module(s.module)
    return functools_objects(_SITES)


@pytest.fixture
def release(tmp_path: Path) -> tuple[Path, Path]:
    return _release_dirs(tmp_path / "rel")


def _memo_cell(
    monkeypatch: pytest.MonkeyPatch,
    cell: str,
    args: tuple[str, ...],
    cache_root: Callable[[str], Path] | None = None,
) -> None:
    """Optimized vs every memo bypassed. When the operands are binaries,
    *cache_root* gives each configuration its own disk-cache root: sharing
    one would serve the reference run the optimized run's snapshot, so the
    reference would never parse anything (the AGENTS.md vacuous-differential
    hazard)."""
    objs = _import_all()
    if cache_root is not None:
        DiskCacheSpy().install(monkeypatch, cache_root("optimized"))
    clear_functools(objs)
    optimized = _run(*args)
    optimized_hits = sum(h for h, _ in cache_info_totals(objs).values())
    ref = ReferenceMode()
    ref.install(monkeypatch, _memo_sites())
    assert not ref.unpatchable, ref.unpatchable
    clear_functools(objs)
    if cache_root is not None:
        DiskCacheSpy().install(monkeypatch, cache_root("reference"))
    reference = _run(*args)
    # Optimized run hit real caches; reference run hit none and took every claimed bypass.
    assert optimized_hits > 0
    assert all(h + m == 0 for h, m in cache_info_totals(objs).values()), (
        "a real functools cache was consulted in reference mode"
    )
    unreached = [k for k in _cell_sites(cell) if not ref.calls.get(k)]
    assert not unreached, (
        f"COVERAGE claims cell {cell} reaches these sites, but their bypass was never called: {unreached}"
    )
    _assert_same(optimized, reference, cell)


# ── (a)/(b) memo caches bypassed ────────────────────────────────────────────


def test_release_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, release: tuple[Path, Path]
) -> None:
    old, new = release
    _memo_cell(monkeypatch, R, (str(old), str(new)))


def test_single_pair_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, release: tuple[Path, Path]
) -> None:
    old, new = release
    objs = _import_all()
    clear_functools(objs)
    args = (str(old / "libm2.so.json"), str(new / "libm2.so.json"))
    optimized = _run(*args)
    ref = ReferenceMode()
    ref.install(monkeypatch, _memo_sites())
    reference = _run(*args)
    # Single-pair path shares the release memos; reference mode bypasses the comparison-scoped ones.
    assert ref.calls.get("abicheck.model.comparison_memo::scoped_cache::_MEMO")
    _assert_same(optimized, reference, "single_pair.memo")


def test_macho_storage_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two retained exports cease to alias. Compare complete snapshot reports."""
    from abicheck.model.execution_cache import cache_stats, reset_cache_stats

    paths = []
    for version, groups in (("1", (("a", "b"),)), ("2", (("a",), ("b",)))):
        meta = MachoMetadata(
            cpu_type="ARM64",
            filetype="MH_DYLIB",
            exports=[MachoExport(name, is_data=True) for name in ("a", "b")],
            data_export_groups=groups,
        )
        path = tmp_path / f"{version}.json"
        save_snapshot(
            AbiSnapshot(
                library="lib.dylib", version=version, platform="macho", macho=meta
            ),
            path,
        )
        paths.append(str(path))
    reset_cache_stats()
    optimized = _run(*paths)
    optimized_stats = cache_stats()
    assert "exported_object_alias_changed" in optimized
    ref = ReferenceMode()
    ref.install(monkeypatch, _memo_sites())
    reference = _run(*paths)
    assert _cell_sites(M)
    for site in _cell_sites(M):
        assert optimized_stats[ref.names[site]]["stores"] >= 2, site
        assert ref.calls.get(site, 0) >= 2, site
    _assert_same(optimized, reference, M)


def test_same_content_digest_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, release: tuple[Path, Path]
) -> None:
    """The run-scoped digest memo (``storage.snapshot_digest_cache``),
    consulted inside the scope the front end opens: a stored snapshot
    compared with a byte-identical copy reaches ``snapshot_content_digest``
    for both sides, and reference mode must route those lookups through the
    bypass and still produce the same report."""
    import shutil

    old, _new = release
    twin = old.parent / "twin.json"
    shutil.copyfile(old / "libm2.so.json", twin)
    args = (str(old / "libm2.so.json"), str(twin))
    optimized = _run(*args)
    ref = ReferenceMode()
    ref.install(monkeypatch, _memo_sites())
    reference = _run(*args)
    unreached = [k for k in _cell_sites(D) if not ref.calls.get(k)]
    assert not unreached, (
        f"COVERAGE claims cell {D} reaches these sites, but their bypass was never called: {unreached}"
    )
    _assert_same(optimized, reference, D)


# ── (e) warm in-process memo vs fresh ───────────────────────────────────────


def test_warm_repeat_matches_fresh(release: tuple[Path, Path]) -> None:
    old, new = release
    objs = _import_all()
    clear_functools(objs)
    fresh = _run(str(old), str(new))
    before = sum(h for h, _ in cache_info_totals(objs).values())
    warm = _run(str(old), str(new))
    after = sum(h for h, _ in cache_info_totals(objs).values())
    assert after > before, "the second run was not served from a warm memo"
    _assert_same(warm, fresh, "release.warm")


def test_release_lazy_section_decode_matches_eager(
    release: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-062 D18 (bug class storage.lazy_decode_diverges_from_eager): the
    lazily decoded declaration store gives the eager decoder's report."""
    from abicheck.storage import snapshot_codec

    old, new = release
    lazy = _run(str(old), str(new))
    monkeypatch.setattr(snapshot_codec, "lazy_ir_eligible", lambda d, sv: False)
    _assert_same(lazy, _run(str(old), str(new)), "release.lazy_sections")


def test_release_lazy_graph_renumber_matches_eager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bug class storage.graph_closure_identity_not_renumbered: a stored
    graph's closure markers renumbered on first decode give the graphs and
    the report an eager decode-then-renumber gives."""
    from abicheck.model.graph_facts import GraphNode
    from abicheck.model.lazy_graph import PendingGraph
    from abicheck.model.source_graph import SourceGraphSummary
    from abicheck.serialization import load_snapshot, save_snapshot
    from abicheck.storage import closure_graph_renumber as cgr

    sides = {}
    for side, lines in (("old", (3, 9, 20)), ("new", (4, 9, 21))):
        root = tmp_path / side
        root.mkdir()
        for i in range(3):
            snap = AbiSnapshot(
                library=f"libg{i}.so",
                version=side,
                functions=[
                    Function(
                        name=f"f<(lambda:g.h:{lines[0]}:2)>",
                        mangled=f"_Zf{i}",
                        return_type="int",
                    )
                ],
            )
            snap.surface_graph = SourceGraphSummary(
                nodes=[
                    GraphNode(id=f"decl://f<(lambda:g.h:{line}:2)>", kind="source_decl")
                    for line in lines
                ]
            )
            save_snapshot(snap, root / f"libg{i}.so.abi.json")
        sides[side] = root

    def graphs() -> list[Any]:
        return [
            load_snapshot(p).surface_graph.to_dict()
            for root in sides.values()
            for p in sorted(root.iterdir())
        ]

    lazy_graphs, lazy = graphs(), _run(str(sides["old"]), str(sides["new"]))
    # Not vacuous: every stored :line:col closure was renumbered.
    ids = [n["id"] for g in lazy_graphs for n in g["nodes"]]
    assert ids and all("#" in i and ":2)" not in i for i in ids)
    monkeypatch.setattr(
        cgr,
        "_wrap",
        lambda cell, _decoder, make: PendingGraph.resolved(
            cgr.renumber_graph(cell.resolve(), make)
        ),
    )
    assert graphs() == lazy_graphs
    _assert_same(lazy, _run(str(sides["old"]), str(sides["new"])), "release.lazy_graph")


# ── (c) threads=1 vs threads=8 ──────────────────────────────────────────────


def _threads_run(
    monkeypatch: pytest.MonkeyPatch, old: Path, new: Path, threads: str
) -> tuple[str, list[int]]:
    spy = GrantSpy()
    with monkeypatch.context() as mp:
        mp.setenv("ABICHECK_MAX_THREADS", threads)
        # The thread budget is what this varies: keep members on the thread
        # fan-out whose pools the spy counts (a GIL build would fork them).
        mp.setenv("ABICHECK_MEMBER_PROCESSES", "0")
        mp.setattr(os, "cpu_count", lambda: 8)
        spy.install(mp)
        return _run(str(old), str(new)), spy.grants


def test_release_threads_1_matches_threads_8(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old, new = _release_dirs(tmp_path / "rel", members=8)
    serial, serial_grants = _threads_run(monkeypatch, old, new, "1")
    parallel, parallel_grants = _threads_run(monkeypatch, old, new, "8")
    assert serial_grants and max(serial_grants) <= 1, serial_grants
    assert parallel_grants and max(parallel_grants) > 1, parallel_grants
    _assert_same(parallel, serial, "release.threads")


def test_reference_mode_runs_every_pool_inline_and_matches_threads_8(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``ABICHECK_REFERENCE_MODE=1`` alone -- no ``ABICHECK_MAX_THREADS`` --
    takes the sequential path: every pool is granted no worker thread (runs
    inline) and the release report equals the pooled one."""
    from abicheck.model.execution_cache import REFERENCE_MODE_ENV_VAR

    old, new = _release_dirs(tmp_path / "rel", members=8)
    parallel, parallel_grants = _threads_run(monkeypatch, old, new, "8")
    spy = GrantSpy()
    with monkeypatch.context() as mp:
        mp.delenv("ABICHECK_MAX_THREADS", raising=False)
        mp.setenv(REFERENCE_MODE_ENV_VAR, "1")
        # Members stay in this process, as in the pooled run: a forked member
        # would build its pools in a child the spy cannot see.
        mp.setenv("ABICHECK_MEMBER_PROCESSES", "0")
        mp.setattr(os, "cpu_count", lambda: 8)
        spy.install(mp)
        # The forked member path borrows no thread in this process, so a
        # reference run that forked would also show zero grants: record it.
        from abicheck.workflows import release_member_processes as rmp

        forked: list[int] = []
        real_fork = rmp.compare_members_in_processes

        def _record_fork(*args: Any, **kwargs: Any) -> Any:
            forked.append(1)
            return real_fork(*args, **kwargs)

        mp.setattr(rmp, "compare_members_in_processes", _record_fork)
        reference = _run(str(old), str(new))
    assert not forked, "reference mode forked member processes"
    assert parallel_grants and max(parallel_grants) > 1, parallel_grants
    # The pooled run borrowed >1 thread; the reference run borrowed none --
    # any pool created on the way was granted zero threads and ran inline.
    # The reference run must have built a pool the spy saw, or ``all`` is vacuous.
    assert spy.grants, "reference run built no observable pool"
    assert all(g == 0 for g in spy.grants), spy.grants
    _assert_same(parallel, reference, "release.reference_mode")


# ── binary cells: need a C compiler (no castxml) ────────────────────────────


def _cc() -> str:
    comp = shutil.which("cc")
    if comp is None or sys.platform != "linux":
        pytest.skip("binary cells build ELF shared objects with a C compiler on Linux")
    return comp


def _build_case(case: str, out: Path) -> tuple[Path, Path]:
    case_dir = example_catalog.case_dir(case)
    libs = []
    for v in ("v1", "v2"):
        src = next(case_dir.glob(f"{v}.c*"))
        comp = shutil.which("c++") if src.suffix == ".cpp" else _cc()
        if comp is None:
            pytest.skip("no C++ compiler for a .cpp example")
        lib = out / f"lib{v}.so"
        res = subprocess.run(
            [str(comp), "-shared", "-fPIC", "-g", "-Og", "-o", str(lib), str(src)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr[-800:]
        libs.append(lib)
    return libs[0], libs[1]


@pytest.fixture
def binaries(tmp_path: Path) -> tuple[Path, Path]:
    _cc()
    out = tmp_path / "bin"
    out.mkdir()
    return _build_case("case40_field_layout", out)


def test_binary_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    _memo_cell(
        monkeypatch,
        B,
        tuple(str(p) for p in binaries),
        lambda tag: tmp_path / f"cache-{tag}",
    )


def test_binary_parallel_sides_match_sequential(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    """The typed API resolves old/new on a two-thread pool (the native CLI
    always resolves sequentially, so this cell goes through
    ``run_compare_request``); ``ABICHECK_PARALLEL_EXTRACTION=0`` is the
    reference."""
    from abicheck.report.diff_report import to_json
    from abicheck.service import CompareRequest, InputSpec
    from abicheck.workflows.compare.execute import run_compare_request

    results = {}
    for flag in ("1", "0"):
        spy = GrantSpy()
        with monkeypatch.context() as mp:
            mp.setenv("ABICHECK_PARALLEL_EXTRACTION", flag)
            DiskCacheSpy().install(mp, tmp_path / f"cache{flag}")
            spy.install(mp)
            res = run_compare_request(
                CompareRequest(
                    old=InputSpec(path=binaries[0]), new=InputSpec(path=binaries[1])
                )
            )
            results[flag] = (
                canonical_report(
                    to_json(res.diff, severity_config=res.severity_config)
                ),
                spy.grants,
            )
    assert 2 in results["1"][1], (
        f"sides were not resolved on a two-thread pool: {results['1'][1]}"
    )
    assert 2 not in results["0"][1], (
        "ABICHECK_PARALLEL_EXTRACTION=0 still used the side pool"
    )
    _assert_same(results["1"][0], results["0"][0], "binary.sides")


# ── (d) cold vs warm disk cache, distinct roots ─────────────────────────────


def test_disk_cache_cold_warm_and_fresh_root_agree(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    args = tuple(str(p) for p in binaries)
    outs, spies = [], []
    for root in ("A", "A", "B"):
        spy = DiskCacheSpy()
        with monkeypatch.context() as mp:
            spy.install(mp, tmp_path / f"cache{root}")
            outs.append(_run(*args))
        spies.append(spy)
    cold, warm, fresh = spies
    assert cold.hits == 0 and cold.misses >= 2 and cold.stores >= 2, cold
    assert warm.hits >= 2 and warm.stores == 0, warm
    assert fresh.hits == 0 and fresh.misses >= 2, fresh
    _assert_same(outs[1], outs[0], "disk.warm")
    _assert_same(outs[2], outs[0], "disk.fresh_root")


def test_reference_mode_never_serves_a_warm_disk_cache(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    """A warm whole-snapshot cache root is ignored in reference mode: the
    run misses every lookup, stores nothing, and reports what a cold run on
    a fresh root reports."""
    from abicheck.model.execution_cache import REFERENCE_MODE_ENV_VAR

    args = tuple(str(p) for p in binaries)
    warm_spy = DiskCacheSpy()
    with monkeypatch.context() as mp:
        warm_spy.install(mp, tmp_path / "warm")
        _run(*args)
        _run(*args)
    assert warm_spy.hits >= 2, warm_spy  # the root really is warm
    ref_spy = DiskCacheSpy()
    with monkeypatch.context() as mp:
        ref_spy.install(mp, tmp_path / "warm")
        mp.setenv(REFERENCE_MODE_ENV_VAR, "1")
        reference = _run(*args)
    assert ref_spy.hits == 0 and ref_spy.misses >= 2, ref_spy
    assert not any((tmp_path / "warm").glob("*.json.zst.tmp*"))
    with monkeypatch.context() as mp:
        DiskCacheSpy().install(mp, tmp_path / "fresh")
        fresh = _run(*args)
    _assert_same(reference, fresh, "disk.reference_mode")


# ── seeded mutants: the oracle must catch each historical bug shape ─────────


def _swap_everywhere(mp: pytest.MonkeyPatch, old: object, new: object) -> int:
    """Rebind every ``abicheck`` module global that is *old* to *new*."""
    n = 0
    for mod in list(sys.modules.values()):
        d = getattr(mod, "__dict__", None)
        if not d or not str(getattr(mod, "__name__", "")).startswith("abicheck"):
            continue
        for attr, val in list(d.items()):
            if val is old:
                mp.setattr(mod, attr, new)
                n += 1
    return n


def _stale_key_memo(fn: Callable[[str], Any]) -> Callable[..., Any]:
    """A memo keyed on a truncated input (#1331/#1336 shape): a warm call on
    a different spelling sharing the key's prefix returns a stale answer."""
    memo: dict[object, Any] = {}

    def wrapper(arg: Any, *a: Any, **k: Any) -> Any:
        key = arg[:5] if isinstance(arg, str) else id(arg)
        if key not in memo:
            memo[key] = fn(arg, *a, **k)
        return memo[key]

    return wrapper


def test_mutant_stale_cache_key_is_caught(
    monkeypatch: pytest.MonkeyPatch, release: tuple[Path, Path]
) -> None:
    old, new = release
    objs = _import_all()
    clear_functools(objs)
    reference = _run(str(old), str(new))
    target = memoized_callable(
        "abicheck.name_classification::memoized::canonicalize_type_name"
    )
    mutant = _stale_key_memo(target.__wrapped__)
    n = _swap_everywhere(monkeypatch, target, mutant)
    assert n > 0
    assert _run(str(old), str(new)) != reference, "oracle missed a stale-key memo"


def test_mutant_parallel_path_dropping_a_member_is_caught(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A narrowed fast path returning a subset (#1336's lost members): only
    the parallel configuration drops the last member."""
    from abicheck import process_resources
    from abicheck.workflows import release_members as pairwise

    old, new = _release_dirs(tmp_path / "rel", members=8)
    orig = pairwise.run_keyed_in_threads

    def narrowed(*a: Any, **k: Any) -> Any:
        out = orig(*a, **k)
        return out if process_resources.max_threads() == 1 else out[:-1]

    monkeypatch.setattr(pairwise, "run_keyed_in_threads", narrowed)
    serial, _ = _threads_run(monkeypatch, old, new, "1")
    parallel, grants = _threads_run(monkeypatch, old, new, "8")
    assert max(grants) > 1
    assert serial != parallel, "oracle missed a parallel path that drops a member"


def test_mutant_stale_disk_cache_entry_is_caught(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    """A warm disk-cache hit serving a stale/partial snapshot (#1340/#1306 shape)."""

    args = tuple(str(p) for p in binaries)
    spy = DiskCacheSpy()
    spy.install(monkeypatch, tmp_path / "cacheM")
    cold = _run(*args)
    real_lookup = dump_cache_api._lookup_key

    def stale(key: str, path: Path, *rest: str) -> Any:
        snap = real_lookup(key, path, *rest)
        if snap is not None and snap.declarations.functions:
            snap.declarations.functions = snap.declarations.functions[:-1]
        return snap

    monkeypatch.setattr(dump_cache_api, "_lookup_key", stale)
    warm = _run(*args)
    assert spy.hits >= 2
    assert warm != cold, "oracle missed a stale disk-cache entry"


# ── example catalog (castxml headers): integration ──────────────────────────

_HEADER_CASES = ("case40_field_layout", "case31_enum_rename", "case12_function_removed")


@pytest.mark.integration
@pytest.mark.parametrize("case", _HEADER_CASES)
def test_catalog_with_headers_memo_bypass_matches_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    if shutil.which("castxml") is None:
        pytest.skip("castxml not available")
    _cc()
    out = tmp_path / "bin"
    out.mkdir()
    v1, v2 = _build_case(case, out)
    case_dir = example_catalog.case_dir(case)
    h1, h2 = case_dir / "v1.h", case_dir / "v2.h"
    if not h1.exists():
        pytest.skip(f"{case} has no v1.h/v2.h pair")
    args = (str(v1), str(v2), "--header", f"old={h1}", "--header", f"new={h2}")
    if case == _HEADER_CASES[0]:
        _memo_cell(monkeypatch, H, args, lambda tag: tmp_path / f"cache-{tag}")
        return
    DiskCacheSpy().install(monkeypatch, tmp_path / "cacheH")
    objs = _import_all()
    clear_functools(objs)
    optimized = _run(*args)
    ref = ReferenceMode()
    ref.install(monkeypatch, _memo_sites())
    DiskCacheSpy().install(monkeypatch, tmp_path / "cacheH2")
    reference = _run(*args)
    assert ref.calls, "reference mode bypassed nothing"
    _assert_same(optimized, reference, f"headers.memo[{case}]")


@pytest.mark.integration
def test_header_disk_cache_warm_after_touch_matches_cold(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Header-bearing cold vs warm runs through the CLI, with every header
    mtime-touched in between: the warm run must hit (ADR-062 D11, content is
    identity) and report what the cold run reported -- which also requires
    the reloaded snapshots to re-scope like fresh ones (declaring-header
    sidecar)."""
    if shutil.which("castxml") is None:
        pytest.skip("castxml not available")
    _cc()
    out = tmp_path / "bin"
    out.mkdir()
    case = _HEADER_CASES[0]
    v1, v2 = _build_case(case, out)
    case_dir = example_catalog.case_dir(case)
    hdrs = out / "h"
    hdrs.mkdir()
    for v in ("v1", "v2"):
        shutil.copy(case_dir / f"{v}.h", hdrs / f"{v}.h")
    args = (str(v1), str(v2), "--header", f"old={hdrs / 'v1.h'}")
    args += ("--header", f"new={hdrs / 'v2.h'}")
    outs, spies = [], []
    for step in ("cold", "warm"):
        if step == "warm":
            for h in hdrs.iterdir():
                os.utime(h, ns=(2_000_000_000_000_000_000,) * 2)
        spy = DiskCacheSpy()
        with monkeypatch.context() as mp:
            spy.install(mp, tmp_path / "cacheT")
            outs.append(_run(*args))
        spies.append(spy)
    assert spies[1].hits >= 2 and spies[1].stores == 0, spies[1]
    _assert_same(outs[1], outs[0], "disk.header_touch")


@pytest.mark.slow
@pytest.mark.parametrize(
    "case",
    (
        "case01_symbol_removal",
        "case33_pointer_level",
        "case38_virtual_methods",
        "case71_inline_namespace_moved",
        "case86_tag_struct_renamed",
    ),
)
def test_catalog_dwarf_memo_bypass_and_threads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    _cc()
    out = tmp_path / "bin"
    out.mkdir()
    try:
        v1, v2 = _build_case(case, out)
    except StopIteration:
        pytest.skip(f"{case} has no v1/v2 source pair")
    args = (str(v1), str(v2))
    DiskCacheSpy().install(monkeypatch, tmp_path / "c1")
    optimized = _run(*args)
    with monkeypatch.context() as mp:
        ref = ReferenceMode()
        ref.install(mp, _memo_sites())
        mp.setenv("ABICHECK_MAX_THREADS", "1")
        mp.setenv("ABICHECK_PARALLEL_EXTRACTION", "0")
        DiskCacheSpy().install(mp, tmp_path / "c2")
        reference = _run(*args)
    assert ref.calls
    _assert_same(optimized, reference, f"catalog.dwarf[{case}]")


# ── the production switch from the environment, end to end ──────────────────

_SUBPROCESS_CASES = (
    "case01_symbol_removal",
    "case33_pointer_level",
    "case40_field_layout",
    "case71_inline_namespace_moved",
)


def _cli_report(args: tuple[str, ...], env: dict[str, str]) -> str:
    res = subprocess.run(
        abicheck_command("compare", *args, "-o", "json=-"),
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    assert res.returncode in (0, 1, 2, 4), (res.returncode, res.stderr[-2000:])
    assert res.stdout.strip(), res.stderr[-2000:]
    return canonical_report(res.stdout)


def _entry_stamps(root: Path) -> dict[str, int]:
    return {
        str(p.relative_to(root)): p.stat().st_mtime_ns
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.mark.slow
@pytest.mark.parametrize("case", _SUBPROCESS_CASES)
def test_catalog_reference_mode_from_the_environment_matches_default(
    tmp_path: Path, case: str
) -> None:
    """``ABICHECK_REFERENCE_MODE=1`` set in a child's environment -- no
    in-process patching at all -- produces the default report, and so does
    ``ABICHECK_MAX_THREADS=8``. Engagement is observed on disk: the reference
    run shares the default run's (warm) cache root and must neither add an
    entry nor touch one (a hit refreshes an entry's mtime for LRU)."""
    _cc()
    out = tmp_path / "bin"
    out.mkdir()
    try:
        v1, v2 = _build_case(case, out)
    except StopIteration:
        pytest.skip(f"{case} has no v1/v2 source pair")
    args = (str(v1), str(v2))
    base = {k: v for k, v in os.environ.items() if not k.startswith("ABICHECK_")}
    base["ABICHECK_PERSISTENT_CACHE"] = "1"
    warm_root = tmp_path / "cache-warm"
    default = _cli_report(args, {**base, "XDG_CACHE_HOME": str(warm_root)})
    warm = _cli_report(args, {**base, "XDG_CACHE_HOME": str(warm_root)})
    before = _entry_stamps(warm_root)
    assert before, "the default run stored no cache entry: nothing to bypass"
    reference = _cli_report(
        args,
        {**base, "XDG_CACHE_HOME": str(warm_root), "ABICHECK_REFERENCE_MODE": "1"},
    )
    assert _entry_stamps(warm_root) == before, (
        "a reference-mode run read or wrote the shared cache root"
    )
    threaded = _cli_report(
        args,
        {
            **base,
            "XDG_CACHE_HOME": str(tmp_path / "cache-threads"),
            "ABICHECK_MAX_THREADS": "8",
        },
    )
    _assert_same(warm, default, f"subprocess.warm[{case}]")
    _assert_same(reference, default, f"subprocess.reference[{case}]")
    _assert_same(threaded, default, f"subprocess.threads8[{case}]")


# ── (d') disk cache: vary exactly one key input ─────────────────────────────
#
# The cold/warm cell above runs the same operands twice, and its two
# operands differ in *several* key inputs at once, so a key that drops any
# single input still keys them apart (the H7 survivors
# cache_key_drops_binary_content / cache_key_drops_version). Each cell here
# changes exactly one input between a cold run and a warm run in the *same*
# root, and requires the warm run to equal a run on a fresh root. Engagement:
# the unchanged side must hit and the changed side must miss.


def _warm_vs_fresh(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    prime: tuple[str, ...],
    probe: tuple[str, ...],
    before_probe: Callable[[], None] = lambda: None,
) -> tuple[str, str, DiskCacheSpy]:
    with monkeypatch.context() as mp:
        DiskCacheSpy().install(mp, tmp_path / "shared")
        _run(*prime)
    before_probe()
    warm_spy = DiskCacheSpy()
    with monkeypatch.context() as mp:
        warm_spy.install(mp, tmp_path / "shared")
        warm = _run(*probe)
    with monkeypatch.context() as mp:
        DiskCacheSpy().install(mp, tmp_path / "fresh")
        fresh = _run(*probe)
    return warm, fresh, warm_spy


def test_disk_cache_rebuilt_binary_in_place_is_not_served_stale(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    v1, v2 = binaries
    slot = tmp_path / "slot"
    slot.mkdir()
    old = slot / "libold.so"
    shutil.copyfile(v1, old)
    args = (str(old), str(v2))
    warm, fresh, spy = _warm_vs_fresh(
        monkeypatch,
        tmp_path,
        args,
        args,
        before_probe=lambda: shutil.copyfile(v2, old),  # same path, same label
    )
    assert spy.hits >= 1 and spy.misses >= 1, spy
    _assert_same(warm, fresh, "disk.rebuilt_in_place")


def test_disk_cache_version_label_alone_keys_apart(
    monkeypatch: pytest.MonkeyPatch, binaries: tuple[Path, Path], tmp_path: Path
) -> None:
    v1, v2 = binaries
    base = (str(v1), str(v2), "--label", "new=2.0")
    warm, fresh, spy = _warm_vs_fresh(
        monkeypatch,
        tmp_path,
        (*base, "--label", "old=1.0"),
        (*base, "--label", "old=9.0"),
    )
    assert spy.hits >= 1 and spy.misses >= 1, spy
    assert "9.0" in fresh, "the version label does not reach the report"
    _assert_same(warm, fresh, "disk.version_label")


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
def test_cache_hit_identity_matches_cold_dump_for_a_symlink(tmp_path: Path) -> None:
    """A warm whole-snapshot hit reached through a symlink equals an uncached dump."""
    from tests.test_snapshot_hit_binary_identity import check_hit_matches_cold

    check_hit_matches_cold("symlink", tmp_path)
