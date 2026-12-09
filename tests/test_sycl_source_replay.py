"""Coverage and compatibility checks for persisted SYCL source projections."""

from __future__ import annotations

from dataclasses import replace

import pytest

from abicheck.buildsource import pack_io
from abicheck.buildsource.baseline_set import compute_snapshot_content_hash
from abicheck.buildsource.build_evidence import BuildEvidence, CompileUnit
from abicheck.buildsource.evidence_report import optional_coverage
from abicheck.buildsource.inline import build_inline_coverage
from abicheck.buildsource.model import CoverageStatus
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
from abicheck.buildsource.sycl_source_inputs import replay_sycl_device_sources
from abicheck.compare.finding_identity import report_canonical_finding_id
from abicheck.compare.source_replay_twins import (
    SOURCE_REPLAY_EVIDENCE,
    drop_replay_twins,
)
from abicheck.compare.sycl_source_diff import diff_sycl_device_source
from abicheck.errors import AstContextAmbiguousError
from abicheck.extract.dpcpp_jobs import sycl_device_replay_job
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.policy.acknowledgment import Acknowledgment
from abicheck.policy.reclassify import ReclassifyRule
from abicheck.policy.suppression.rules import Suppression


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
            ["-fsycl", "-fsycl-targets=spir64,nvidia_gpu_sm_80,nvidia_gpu_sm_90a"],
            [],
            {"spir64", "nvptx64@sm_80", "nvptx64@sm_90a"},
            set(),
        ),
        (
            ["-fsycl", "-fsycl-targets=spir64,nvptx64-nvidia-cuda"],
            [],
            {"spir64"},
            {"nvptx64-nvidia-cuda"},
        ),
        (
            ["-fsycl", "-fsycl-targets=spir64,nvptx64-nvidia-cuda"],
            [
                "icpx",
                "-Xsycl-target-backend=nvptx64-nvidia-cuda",
                "--offload-arch=sm_80",
                "-Xsycl-target-backend=nvptx64-nvidia-cuda",
                "--offload-arch=sm_90a",
            ],
            {"spir64", "nvptx64@sm_80", "nvptx64@sm_90a"},
            set(),
        ),
        (
            ["-fsycl", "-fsycl-targets=spir64,nvptx64-nvidia-cuda"],
            [
                "icpx",
                "-Xsycl-target-backend=nvptx64-nvidia-cuda",
                "--offload-architecture=sm_80",
            ],
            set(),
            {"spir64", "nvptx64-nvidia-cuda"},
        ),
        (
            ["-fsycl", "-fsycl-targets=spir64,nvptx64-nvidia-cuda"],
            [
                "icpx",
                "-Xsycl-target-backend=nvptx64-nvidia-cuda",
                "--offload-arch=sm_80",
                "-Xarch_device",
                "-DFLAG",
            ],
            set(),
            {"spir64", "nvptx64@sm_80"},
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
    replay_sycl_device_sources(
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


def test_device_source_findings_accept_original_and_target_qualified_symbols():
    def surface(value):
        device = SourceAbiSurface(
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
        return SourceAbiSurface(sycl_device_targets={"spir64": device})

    (finding,) = diff_sycl_device_source(surface("1"), surface("2"))
    host = replace(
        finding, symbol="COUNT", source_device_target=None, source_device_symbol=None
    )
    assert finding.symbol == "COUNT [SYCL device spir64]"
    assert Suppression(symbol="COUNT", reason="test").matches(finding)
    assert ReclassifyRule(
        symbol_pattern="COUNT", to_verdict=Verdict.COMPATIBLE
    ).matches(finding)
    device_rule = Suppression(symbol=finding.symbol, reason="test")
    assert device_rule.matches(finding)
    assert not device_rule.matches(host)
    assert not Suppression(symbol="OTHER", reason="test").matches(finding)
    assert report_canonical_finding_id(host) != report_canonical_finding_id(finding)
    ack = Acknowledgment(symbol=host.symbol, change_kind=host.kind.value, reason="test")
    assert ack.matches(host)
    assert not ack.matches(finding)
    assert replace(ack, symbol=finding.symbol).matches(finding)


@pytest.mark.parametrize("legacy", [True, False], ids=["legacy", "target-map"])
@pytest.mark.parametrize(
    "malformed",
    [
        {"coverage": None},
        {"reachable_source_surface": {"macros": {}}},
        {"reachable_source_surface": {"macros": [{}]}},
    ],
)
def test_malformed_stored_device_projection_preserves_other_facts(
    tmp_path, legacy, malformed
):
    complete = {"compile_units_parsed": 1, "compile_units_selected": 1}

    def projection(value):
        return SourceAbiSurface(
            reachable_macros=[
                SourceEntity(
                    id="macro://COUNT",
                    kind="macro",
                    qualified_name="COUNT",
                    value=value,
                )
            ],
            coverage=complete,
        )

    old, new = projection("1"), projection("2")
    old.sycl_device_targets = {
        "spir64": projection("1"),
        "spir64_x86_64": projection("1"),
    }
    new.sycl_device_targets = {"spir64_x86_64": projection("2")}
    pack = BuildSourcePack.empty(tmp_path)
    pack.source_abi = new
    embedded = pack.to_embedded_dict()
    wire = embedded["source_abi"]
    if legacy:
        wire["sycl_spir64"] = malformed
    else:
        wire["sycl_device_targets"]["spir64"] = malformed

    restored = BuildSourcePack.from_embedded_dict(embedded).source_abi
    assert restored is not None
    assert restored.reachable_macros[0].value == "2"
    assert set(restored.sycl_device_targets) == {"spir64_x86_64"}
    assert {
        (change.kind, change.symbol, change.new_value)
        for change in diff_sycl_device_source(old, restored)
    } == {
        (
            ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
            "COUNT [SYCL device spir64_x86_64]",
            "2",
        ),
        (
            ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
            "SYCL device spir64",
            "malformed stored source projection",
        ),
    }


def test_readable_device_projection_survives_an_invalid_legacy_duplicate():
    coverage = {"compile_units_parsed": 1, "compile_units_selected": 1}
    restored = SourceAbiSurface.from_dict(
        {
            "sycl_device_targets": {
                "spir64": SourceAbiSurface(coverage=coverage).to_dict()
            },
            "sycl_spir64": {"coverage": None},
        }
    )
    assert restored.sycl_device_targets["spir64"].coverage == coverage
    assert diff_sycl_device_source(restored, restored) == []


def test_cuda_projection_reports_units_with_unknown_architecture(monkeypatch):
    flags = ["-fsycl", "-fsycl-targets=nvptx64-nvidia-cuda"]
    known = CompileUnit(
        id="known",
        argv=[
            "icpx",
            "-Xsycl-target-backend=nvptx64-nvidia-cuda",
            "--offload-arch=sm_80",
        ],
        abi_relevant_flags=flags,
    )
    unknown = CompileUnit(id="unknown", abi_relevant_flags=flags)
    build = BuildEvidence(compile_units=[known, unknown])
    surface = SourceAbiSurface(coverage={"replay_scope": "full"})
    monkeypatch.setattr(
        "abicheck.buildsource.source_replay.run_source_replay",
        lambda *args, **kwargs: (SourceAbiSurface(), []),
    )
    replay_sycl_device_sources(
        surface,
        build,
        ClangSourceExtractor(clang_bin="icpx"),
        build.compile_units,
        (),
        None,
        None,
    )
    assert set(surface.sycl_device_targets) == {"nvptx64@sm_80"}
    assert (
        surface.coverage["sycl_device_unavailable"]["nvptx64@sm_80"]
        == "unsupported target"
    )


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


@pytest.mark.parametrize(
    ("replacement", "replay_kind", "header_kind"),
    [
        (
            "",
            ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
            ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
        ),
        (
            "p0=7",
            ChangeKind.DEFAULT_ARGUMENT_CHANGED,
            ChangeKind.PARAM_DEFAULT_VALUE_CHANGED,
        ),
    ],
)
def test_device_default_changes_keep_their_own_findings(
    replacement, replay_kind, header_kind
):
    def side(value):
        decl = SourceEntity(
            id="function://lookup",
            kind="function",
            qualified_name="lookup",
            mangled_name="_Z6lookupi",
            signature_hash="lookup(int)",
            value=value,
        )
        return SourceAbiSurface(
            sycl_device_targets={
                target: SourceAbiSurface(
                    reachable_declarations=[decl],
                    coverage={"compile_units_parsed": 1, "compile_units_selected": 1},
                )
                for target in ("spir64", "spir64_x86_64")
            }
        )

    header = Change(header_kind, "_Z6lookupi", "Host declaration changed")
    device_findings = [
        replace(change, evidence_category=SOURCE_REPLAY_EVIDENCE)
        for change in diff_sycl_device_source(side("p0=3"), side(replacement))
    ]
    assert [change.kind for change in device_findings] == [replay_kind, replay_kind]
    assert [change.source_device_target for change in device_findings] == [
        "spir64",
        "spir64_x86_64",
    ]
    assert drop_replay_twins([header, *device_findings]) == [header, *device_findings]
    unlabeled = [replace(change, symbol="_Z6lookupi") for change in device_findings]
    assert drop_replay_twins([header, *unlabeled]) == [header, *unlabeled]


@pytest.mark.parametrize(
    ("parsed", "states", "expected", "detail"),
    [
        (1, {"functions": "complete"}, "present", "scope=full"),
        (0, {}, "partial", "SYCL device spir64 (0/1 TUs parsed)"),
        (
            1,
            {"functions": "partial"},
            "partial",
            "SYCL device spir64 (functions incomplete)",
        ),
    ],
)
def test_source_coverage_tracks_device_replay(
    tmp_path, parsed, states, expected, detail
):
    surface = SourceAbiSurface(
        reachable_macros=[
            SourceEntity(id="macro://COUNT", kind="macro", qualified_name="COUNT")
        ],
        coverage={
            "replay_scope": "full",
            "compile_units_parsed": 1,
            "compile_units_selected": 1,
        },
        sycl_device_targets={
            "spir64": SourceAbiSurface(
                coverage={
                    "compile_units_parsed": parsed,
                    "compile_units_selected": 1,
                    "fact_family_states": states,
                }
            )
        },
    )
    _, source, _ = build_inline_coverage(BuildEvidence(), True, surface, None)
    assert source.status.value == expected
    assert detail in source.detail
    pack = BuildSourcePack(root=tmp_path, source_abi=surface)
    recorded = replace(source, status=CoverageStatus.PRESENT, detail="host replay")
    pack.manifest.coverage = [recorded]
    (stored,) = optional_coverage(pack)
    assert stored.status == source.status
    if expected == "partial":
        assert detail in stored.detail
    assert recorded.status is CoverageStatus.PRESENT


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


def test_cuda_frontend_uses_the_planned_architecture(monkeypatch, tmp_path):
    common = [
        "clang",
        "-cc1",
        "-triple",
        "nvptx64-nvidia-cuda",
        "-fsycl-is-device",
        "-ast-dump=json",
    ]
    jobs = [[*common, "-target-cpu", arch] for arch in ("sm_80", "sm_90a")]
    monkeypatch.setattr(
        "abicheck.extract.dpcpp_jobs._driver_jobs", lambda *args, **kwargs: jobs
    )
    for job in jobs:
        target = "nvptx64@" + job[-1]
        assert sycl_device_replay_job(["icpx"], tmp_path, target, cwd=None) == job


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
