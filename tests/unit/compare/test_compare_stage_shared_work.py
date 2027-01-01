# SPDX-License-Identifier: Apache-2.0
"""The stages of one comparison share what each of them reads of a side.

Every count is bounded by the sides, not by the stages that ask, and every
shared answer equals the one of ``ABICHECK_REFERENCE_MODE``, which shares none."""

from __future__ import annotations

import dataclasses
import gc
import itertools
import weakref
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.buildsource import export_account_decision as decision, export_resolution
from abicheck.compare import retargeted_template_use as use, template_instance_absence
from abicheck.compare.detection_memo import detection_memo_scope
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import AbiSnapshot, Function
from abicheck.model.comparison_memo import comparison_memo_scope
from abicheck.model.export_entity_name import entity_name_components
from abicheck.policy import public_surface_closure, public_surface_query
from abicheck.report.diff_report import to_json
from abicheck.workflows import pair_evidence
from abicheck.workflows.compare_policy import compare_snapshots
from tests.test_export_existence_reconciliation import _HEADER, _SHAPES, _side


def _pair(tmp_path: Path) -> tuple[AbiSnapshot, AbiSnapshot]:
    header = tmp_path / "ccl.hpp"
    header.write_text(_HEADER)
    return _side(header, _SHAPES[:2], "1"), _side(header, _SHAPES[2:], "2")


def test_a_comparison_resolves_each_side_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts: dict[str, Counter[str]] = {}

    def count(module: Any, name: str) -> None:
        real, seen = getattr(module, name), counts.setdefault(name, Counter())

        def counted(snap: AbiSnapshot, *args: Any, **more: Any) -> Any:
            seen[snap.version] += 1
            return real(snap, *args, **more)

        monkeypatch.setattr(module, name, counted)

    count(public_surface_closure, "_resolve_public_surface_from_snapshot")
    count(export_resolution, "export_resolution")
    shared = to_json(compare_snapshots(*_pair(tmp_path)))
    assert counts == dict.fromkeys(counts, Counter({"1": 1, "2": 1}))

    for seen in counts.values():
        seen.clear()
    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    assert to_json(compare_snapshots(*_pair(tmp_path))) == shared
    assert all(min(seen.values()) > 1 for seen in counts.values()), counts


def test_an_account_is_shared_only_where_admission_has_no_part(tmp_path: Path) -> None:
    """Whatever maps are asked with, in whatever order."""
    old, _ = _pair(tmp_path)
    symbols = [s.name for s in old.elf.symbols] if old.elf else []
    assert symbols
    exported = frozenset(symbols)
    maps: list[dict[str, str]] = [{}, {symbols[0]: "a::T"}, dict.fromkeys(symbols, "T")]
    alone = [
        [
            decision.account_export(s, decision.accounting_context(old, exported, m))
            for s in symbols
        ]
        for m in maps
    ]
    for order in itertools.permutations(range(len(maps))):
        with comparison_memo_scope():
            for i in order:
                ctx = decision.accounting_context(old, exported, maps[i])
                assert [decision.account_export(s, ctx) for s in symbols] == alone[i]


@pytest.mark.parametrize(("reference", "runs"), [(False, 1), (True, 3)])
def test_an_account_is_derived_again_only_in_reference_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reference: bool, runs: int
) -> None:
    old, _ = _pair(tmp_path)
    calls: list[str] = []
    real = decision._account_unadmitted
    monkeypatch.setattr(
        decision,
        "_account_unadmitted",
        lambda sym, ctx: calls.append(sym) or real(sym, ctx),
    )
    if reference:
        monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    ctx = decision.accounting_context(old, frozenset())
    assert len({decision.account_export("undeclared", ctx) for _ in range(3)}) == 1
    assert calls == ["undeclared"] * runs


def test_exported_instances_equal_a_scan_per_template() -> None:
    symbols = [
        "_ZN1a1fIiEEvT_",
        "_ZN1a1fIlEEvT_",
        "_ZN1a1gIiEEvT_",
        "_ZN1a3BoxIiE3getEv",
        "_ZN1a5plainEv",
        "extern_c",
    ]
    side: Any = SimpleNamespace(
        functions={s: Function(name=s, mangled=s, return_type="void") for s in symbols}
    )
    names = ["a::f", "a::g", "a::Box::get", "a::plain", "a::none"]

    def scan(template: str) -> list[str]:
        return [
            s
            for s in symbols
            if (p := entity_name_components(s)) is not None
            and p.template_positions
            and "::".join(p.components) == template
        ]

    expected = {name: scan(name) for name in names}
    assert [len(v) for v in expected.values()] == [2, 1, 1, 0, 0]
    with detection_memo_scope():
        for _ in range(2):
            got = {
                name: [f.mangled for f in use._exported_instances(side, name)]
                for name in names
            }
            assert got == expected


def test_template_origins_are_read_once_in_a_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[AbiSnapshot] = []
    monkeypatch.setattr(
        template_instance_absence,
        "_graph_origins",
        lambda snap: calls.append(snap) or {},
    )
    sides = [AbiSnapshot(library="l", version=v) for v in "12"]
    with detection_memo_scope():
        for snap in sides * 3:
            assert template_instance_absence._origins(snap) == ({}, {})
    assert calls == sides


def test_surfaces_of_a_pair_last_as_long_as_its_comparison() -> None:
    old, new, other = (AbiSnapshot(library="l", version=v) for v in "123")
    of = public_surface_query.surfaces_of_pair
    with comparison_memo_scope():
        first = of(old, new)
        assert of(old, new) is first
        assert of(old, other) is not first
    assert of(old, new) is not first
    with comparison_memo_scope():
        assert of(old, new) is not first


@pytest.mark.parametrize("removed", [1, 40])
def test_the_export_fold_leaves_nothing_of_its_views(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, removed: int
) -> None:
    """The views it compares go with it, whatever the comparison keeps."""
    from abicheck import l0_export_delta
    from abicheck.workflows import compare_policy

    paths = [tmp_path / v for v in "12"]
    sides = []
    for path, count in zip(paths, (removed, 0), strict=True):
        path.write_bytes(b"x")
        snap = AbiSnapshot(library="l", version=path.name, source_path=str(path))
        snap.source_mtime, snap.source_size = path.stat().st_mtime, 1
        snap.elf = ElfMetadata(
            machine="EM_X86_64",
            symbols=[ElfSymbol(name=f"_ZN1a1fILi{i}EEEvv") for i in range(count)]
            + [ElfSymbol(name="_ZN1a4keptEv")],
        )
        sides.append(snap)
    views: list[weakref.ref[AbiSnapshot]] = []
    real = compare_policy.compare_snapshots

    def watched(old: AbiSnapshot, new: AbiSnapshot, *args: Any, **more: Any) -> Any:
        views.extend((weakref.ref(old), weakref.ref(new)))
        return real(old, new, *args, **more)

    monkeypatch.setattr(compare_policy, "compare_snapshots", watched)
    with comparison_memo_scope():
        found = l0_export_delta.fold_l0_hard_removals(*sides, "c", None)
        gc.collect()
        assert len(found or []) == removed
        assert len(views) == 2 and not any(view() for view in views)


@pytest.mark.parametrize("large", [False, True])
def test_the_fold_resolves_the_surfaces_while_it_waits(
    monkeypatch: pytest.MonkeyPatch, large: bool
) -> None:
    from abicheck import l0_export_delta
    from abicheck.buildsource import evidence_report

    asked: list[AbiSnapshot] = []
    monkeypatch.setattr(pair_evidence, "_many_exports", lambda *a: large)
    monkeypatch.setenv("ABICHECK_SIDE_PROCESSES", "0")
    monkeypatch.setattr(
        public_surface_query, "resolve_public_surface", lambda s: asked.append(s) or s
    )
    monkeypatch.setattr(
        l0_export_delta, "fold_l0_hard_removals", lambda o, n, lang, extra, **k: extra
    )
    monkeypatch.setattr(
        evidence_report,
        "prepare_embedded_build_source",
        lambda *a, **k: ([], [], {}, []),
    )
    old, new = (
        dataclasses.replace(AbiSnapshot(library="l", version=v), from_headers=True)
        for v in "12"
    )
    with comparison_memo_scope():
        pair_evidence.fold_pair_evidence(
            old,
            new,
            collect_mode="off",
            extra_changes=None,
            policy_file=None,
            lang="c++",
            abi3_floor=None,
        )
        assert asked == ([old, new] if large else [])
        surfaces = public_surface_query.surfaces_of_pair(old, new)
        surfaces.of(old), surfaces.of(new)
        assert asked == [old, new]
