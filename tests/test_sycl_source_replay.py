"""Coverage and compatibility checks for persisted SYCL source projections."""

from __future__ import annotations

import pytest

from abicheck.buildsource import pack_io
from abicheck.buildsource.baseline_set import compute_snapshot_content_hash
from abicheck.buildsource.build_evidence import BuildEvidence, CompileUnit
from abicheck.buildsource.pack import BuildSourcePack
from abicheck.buildsource.source_abi import SourceAbiSurface
from abicheck.buildsource.source_extractors.clang import ClangSourceExtractor
from abicheck.buildsource.sycl_source_diff import diff_sycl_device_source
from abicheck.buildsource.sycl_source_replay import collect_sycl_device_replay
from abicheck.model.change_catalog.kinds import ChangeKind


@pytest.mark.parametrize(
    ("flags", "expected", "unsupported"),
    [
        (["-fsycl"], True, False),
        (["-fno-sycl", "-fsycl", "-fsycl-targets=spir64"], True, False),
        (["-fsycl", "-fno-sycl"], False, False),
        (["-fsycl", "-fsycl-host-only"], False, False),
        (["-fsycl", "--offload-device-only"], False, False),
        (["-fsycl", "-fsycl-targets=spir64,spir64_gen"], False, True),
        (["-fsycl", "-fsycl-targets=spir64_gen"], False, True),
    ],
)
def test_device_projection_only_replays_matching_build_units(
    monkeypatch, flags, expected, unsupported
):
    unit = CompileUnit(id="tu", abi_relevant_flags=flags)
    build = BuildEvidence(compile_units=[unit])
    surface = SourceAbiSurface(coverage={"replay_scope": "changed"})
    observed = []

    def replay(device_build, extractor, **kwargs):
        observed.extend(device_build.compile_units)
        assert kwargs.get("exported_symbols", ()) == ()
        return SourceAbiSurface(), []

    monkeypatch.setattr("abicheck.buildsource.source_replay.run_source_replay", replay)
    collect_sycl_device_replay(
        surface, build, ClangSourceExtractor(clang_bin="icpx"), [unit], (), None, None
    )
    assert bool(observed) is expected
    assert (surface.sycl_spir64 is not None) is expected
    assert bool(surface.coverage.get("sycl_device_replay_unavailable")) is unsupported
    if expected:
        assert observed[0].abi_relevant_flags == [*flags, "-fsycl-device-only"]
        assert build.compile_units[0].abi_relevant_flags == flags
        assert surface.sycl_spir64.coverage["replay_scope"] == "changed"


def test_legacy_and_incomplete_device_projections_report_only_coverage():
    legacy = SourceAbiSurface().to_dict()
    assert "sycl_spir64" not in legacy
    assert SourceAbiSurface.from_dict(legacy).to_dict() == legacy

    def with_device(parsed):
        return SourceAbiSurface(
            sycl_spir64=SourceAbiSurface(
                coverage={"compile_units_parsed": parsed, "compile_units_selected": 2},
            )
        )

    old = with_device(2)
    cases = [
        (SourceAbiSurface.from_dict(legacy), "no device source projection"),
        (with_device(1), "1/2 TUs parsed"),
        (
            SourceAbiSurface(
                coverage={"sycl_device_replay_unavailable": "unsupported target"},
            ),
            "unsupported target",
        ),
    ]
    for new, status in cases:
        (finding,) = diff_sycl_device_source(old, new)
        assert finding.kind is ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE
        assert finding.symbol == "SYCL device spir64"
        assert finding.old_value == "complete"
        assert finding.new_value == status


def test_device_replay_hash_ignores_timing_in_packs_and_snapshots(tmp_path):
    cold, warm = (BuildSourcePack.empty(tmp_path / mode) for mode in ("cold", "warm"))
    for pack, elapsed, cache_misses in ((cold, 2.0, 1), (warm, 0.1, 0)):
        pack.source_abi = SourceAbiSurface(
            sycl_spir64=SourceAbiSurface(
                coverage={
                    "compile_units_parsed": 1,
                    "elapsed_s": elapsed,
                    "cache_misses": cache_misses,
                }
            )
        )
        pack_io.write(pack)
    assert pack_io.content_hash(cold) == pack_io.content_hash(warm)
    assert compute_snapshot_content_hash(
        {"build_source": cold.to_embedded_dict()}
    ) == compute_snapshot_content_hash({"build_source": warm.to_embedded_dict()})
