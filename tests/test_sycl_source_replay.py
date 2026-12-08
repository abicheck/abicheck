"""Coverage and compatibility checks for persisted SYCL source projections."""

from __future__ import annotations

import pytest

from abicheck.buildsource import pack_io
from abicheck.buildsource.baseline_set import compute_snapshot_content_hash
from abicheck.buildsource.build_evidence import BuildEvidence, CompileUnit
from abicheck.buildsource.pack import BuildSourcePack
from abicheck.buildsource.source_abi import (
    SourceAbiSurface,
    SourceEntity,
    default_fact_set,
)
from abicheck.buildsource.source_extractors.clang import (
    ClangSourceExtractor,
    source_abi_from_clang_ast,
)
from abicheck.buildsource.sycl_source_diff import diff_sycl_device_source
from abicheck.buildsource.sycl_source_replay import collect_sycl_device_replay
from abicheck.errors import AstContextAmbiguousError
from abicheck.extract.dpcpp_jobs import sycl_device_replay_job
from abicheck.model.change_catalog.kinds import ChangeKind


@pytest.mark.parametrize(
    ("flags", "argv", "expected", "unsupported"),
    [
        (["-fsycl"], [], {"spir64"}, set()),
        (["-fno-sycl", "-fsycl", "-fsycl-targets=spir64"], [], {"spir64"}, set()),
        (["-fsycl", "-fno-sycl"], [], set(), set()),
        (["-fsycl", "-fsycl-host-only"], [], set(), set()),
        (["-fsycl", "--offload-device-only"], [], set(), set()),
        (
            ["-fsycl", "-fsycl-targets=spir64,spir64_gen"],
            [],
            {"spir64", "spir64_gen"},
            set(),
        ),
        (["-fsycl", "-fsycl-targets=spir64_x86_64"], [], {"spir64_x86_64"}, set()),
        (
            ["-fsycl", "-fsycl-targets=spir64,intel_gpu_pvc"],
            [],
            {"spir64", "intel_gpu_pvc"},
            set(),
        ),
        (
            ["-fsycl", "-fsycl-targets=spir64,nvptx64-nvidia-cuda"],
            [],
            {"spir64"},
            {"nvptx64-nvidia-cuda"},
        ),
        (["-fsycl"], ["icpx", "-Xarch_device", "-DFLAG"], set(), {"spir64"}),
    ],
)
def test_device_projection_only_replays_matching_build_units(
    monkeypatch, flags, argv, expected, unsupported
):
    unit = CompileUnit(id="tu", argv=argv, abi_relevant_flags=flags)
    build = BuildEvidence(compile_units=[unit])
    surface = SourceAbiSurface(coverage={"replay_scope": "changed"})
    observed = {}

    def replay(device_build, extractor, **kwargs):
        observed[extractor.sycl_device_target] = device_build.compile_units
        assert kwargs.get("exported_symbols", ()) == ()
        return SourceAbiSurface(), []

    monkeypatch.setattr("abicheck.buildsource.source_replay.run_source_replay", replay)
    collect_sycl_device_replay(
        surface, build, ClangSourceExtractor(clang_bin="icpx"), [unit], (), None, None
    )
    assert set(observed) == surface.sycl_device_targets.keys() == expected
    assert surface.coverage.get("sycl_device_unavailable", {}).keys() == unsupported
    for target in expected:
        assert observed[target][0].abi_relevant_flags == [*flags, "-fsycl-device-only"]
        assert build.compile_units[0].abi_relevant_flags == flags
        assert surface.sycl_device_targets[target].coverage["replay_scope"] == "changed"
    assert len(
        {
            ClangSourceExtractor(
                clang_bin="icpx", sycl_device_target=target
            ).cache_identity_extra()
            for target in expected
        }
    ) == len(expected)


def test_legacy_and_incomplete_device_projections_report_only_coverage():
    legacy = SourceAbiSurface().to_dict()
    assert "sycl_spir64" not in legacy
    assert SourceAbiSurface.from_dict(legacy).to_dict() == legacy

    def with_device(parsed):
        return SourceAbiSurface(
            sycl_device_targets={
                "spir64": SourceAbiSurface(
                    coverage={
                        "compile_units_parsed": parsed,
                        "compile_units_selected": 2,
                    },
                )
            }
        )

    old = with_device(2)
    wire = old.to_dict()
    assert "sycl_spir64" in wire and "sycl_device_targets" not in wire
    assert SourceAbiSurface.from_dict(wire).to_dict() == wire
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


def test_unsupported_target_keeps_comparable_device_findings():
    def generic(value):
        return SourceAbiSurface(
            reachable_macros=[
                SourceEntity(
                    id="macro://COUNT",
                    kind="macro",
                    qualified_name="COUNT",
                    value=value,
                )
            ],
            coverage={"compile_units_parsed": 1, "compile_units_selected": 1},
        )

    old = SourceAbiSurface(sycl_device_targets={"spir64": generic("1")})
    new = SourceAbiSurface(
        sycl_device_targets={"spir64": generic("2")},
        coverage={
            "sycl_device_unavailable": {"nvptx64-nvidia-cuda": "unsupported target"}
        },
    )
    assert {
        (change.kind, change.symbol) for change in diff_sycl_device_source(old, new)
    } == {
        (ChangeKind.PUBLIC_MACRO_VALUE_CHANGED, "COUNT [SYCL device spir64]"),
        (ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE, "SYCL device nvptx64-nvidia-cuda"),
    }


@pytest.mark.parametrize("collection", ["failed", "partial", "empty-confirmed"])
def test_device_collection_only_reports_a_removal_with_family_evidence(collection):
    def side(macro, inline_bodies, state):
        surface = SourceAbiSurface(
            reachable_macros=[
                SourceEntity(
                    id="macro://COUNT",
                    kind="macro",
                    qualified_name="COUNT",
                    value=macro,
                )
            ],
            reachable_inline_bodies=list(inline_bodies),
            coverage={
                "compile_units_selected": 1,
                "compile_units_parsed": 1,
                "fact_set": default_fact_set(producer="clang", producer_version="1"),
                "fact_family_states": {
                    "functions": "complete",
                    "inline_bodies": state,
                    "macros": "complete",
                },
            },
        )
        return SourceAbiSurface(sycl_device_targets={"spir64": surface})

    old = side(
        "1",
        [
            SourceEntity(
                id="function://scale",
                kind="function",
                qualified_name="scale",
                body_hash="a",
            )
        ],
        "complete",
    )
    new = side("2", [], collection)
    changes = {
        (change.kind, change.symbol)
        for change in diff_sycl_device_source(
            old, SourceAbiSurface.from_dict(new.to_dict())
        )
    }
    expected = {(ChangeKind.PUBLIC_MACRO_VALUE_CHANGED, "COUNT [SYCL device spir64]")}
    if collection == "empty-confirmed":
        expected.add((ChangeKind.INLINE_FUNCTION_REMOVED, "scale [SYCL device spir64]"))
    else:
        expected.add(
            (ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE, " [SYCL device spir64]")
        )
    assert changes == expected


@pytest.mark.parametrize("device", [False, True], ids=["host", "device"])
def test_static_const_integer_evidence_respects_the_sycl_context(tmp_path, device):
    header = tmp_path / "public.hpp"
    header.touch()

    def declaration(
        name, qual_type="const int", storage="static", init="IntegerLiteral", **attrs
    ):
        return {
            "kind": "VarDecl",
            "name": name,
            "type": {"qualType": qual_type},
            "storageClass": storage,
            "loc": {"file": str(header), "line": 1},
            "inner": [{"kind": init, "type": {"qualType": "int"}, "value": "0"}],
            **attrs,
        }

    ast = {
        "kind": "TranslationUnitDecl",
        "inner": [
            declaration("count"),
            declaration("mutable_count", "int"),
            declaration("dynamic", init="CallExpr"),
            declaration("thread_local_count", tls="static"),
            declaration("nonstatic", storage="extern"),
        ],
    }
    unit = CompileUnit(
        id="provider", source=str(tmp_path / "provider.cpp"), language="c++"
    )
    facts = source_abi_from_clang_ast(ast, unit, [str(header)], "", sycl_device=device)
    expected = [("count", "0")] if device else []
    assert [
        (item.qualified_name, item.relations.get("constexpr_integer_value"))
        for item in facts.constexpr_values
    ] == expected


def test_two_frontend_jobs_with_same_triple_are_ambiguous(monkeypatch, tmp_path):
    job = [
        "clang",
        "-cc1",
        "-triple",
        "spir64_gen-unknown-unknown",
        "-fsycl-is-device",
        "-ast-dump=json",
    ]
    monkeypatch.setattr(
        "abicheck.extract.dpcpp_jobs._driver_jobs",
        lambda *args, **kwargs: [job, job.copy()],
    )
    with pytest.raises(
        AstContextAmbiguousError, match="planned 2 spir64_gen frontend jobs"
    ):
        sycl_device_replay_job(["icpx"], tmp_path, "spir64_gen", cwd=None)


def test_driver_gpu_predefines_distinguish_a_shared_triple(monkeypatch, tmp_path):
    common = [
        "clang",
        "-cc1",
        "-triple",
        "spir64_gen-unknown-unknown",
        "-fsycl-is-device",
        "-ast-dump=json",
    ]
    generic = [*common, "-D", "__SYCL_TARGET_INTEL_GPU_PVC__"]
    pvc = [*common, "-D__SYCL_TARGET_INTEL_GPU_PVC__"]
    bmg = [*common, "-D__SYCL_TARGET_INTEL_GPU_BMG__"]
    monkeypatch.setattr(
        "abicheck.extract.dpcpp_jobs._driver_jobs",
        lambda *args, **kwargs: [generic, pvc, bmg],
    )
    for target, expected in (
        ("spir64_gen", generic),
        ("intel_gpu_pvc", pvc),
        ("intel_gpu_bmg", bmg),
    ):
        assert sycl_device_replay_job(["icpx"], tmp_path, target, cwd=None) == expected


@pytest.mark.parametrize("target", ["spir64", "spir64_x86_64"])
def test_device_replay_hash_ignores_timing_in_packs_and_snapshots(tmp_path, target):
    cold, warm = (BuildSourcePack.empty(tmp_path / mode) for mode in ("cold", "warm"))
    for pack, elapsed, cache_misses in ((cold, 2.0, 1), (warm, 0.1, 0)):
        pack.source_abi = SourceAbiSurface(
            sycl_device_targets={
                target: SourceAbiSurface(
                    coverage={
                        "compile_units_parsed": 1,
                        "elapsed_s": elapsed,
                        "cache_misses": cache_misses,
                    }
                )
            }
        )
        pack_io.write(pack)
    assert pack_io.content_hash(cold) == pack_io.content_hash(warm)
    assert compute_snapshot_content_hash(
        {"build_source": cold.to_embedded_dict()}
    ) == compute_snapshot_content_hash({"build_source": warm.to_embedded_dict()})
