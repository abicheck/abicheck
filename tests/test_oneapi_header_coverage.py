# SPDX-License-Identifier: Apache-2.0

"""Regression coverage for the DPC++ plan and the persisted header layouts."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.errors import AstContextAmbiguousError
from abicheck.extract import dpcpp_jobs
from abicheck.extract.headers.clang import layout_probe
from abiforge.run.header_coverage import Profile, check_profile


@pytest.fixture
def bundled_jobs(tmp_path):
    translation_unit = str(tmp_path / "aggregate.hpp")
    header = str(tmp_path / "integration.hpp")
    common = ["clang", "-cc1", "-E", "-ast-dump=json"]
    device = [
        *common,
        "-fsycl-is-device",
        f"-fsycl-int-header={header}",
        "-o",
        str(tmp_path / "device.ii"),
        translation_unit,
    ]
    host = [
        *common,
        "-fsycl-is-host",
        "-include-internal-header",
        header,
        "-o",
        str(tmp_path / "host.ii"),
        translation_unit,
    ]
    bundler = [
        "clang-offload-bundler",
        "-type=ii",
        "-output=-",
        f"-input={device[-2]}",
        f"-input={host[-2]}",
    ]
    return device, host, bundler


def test_bundled_dpcpp_replays_only_the_selected_pass(
    bundled_jobs, monkeypatch, tmp_path
):
    device, host, bundler = bundled_jobs
    monkeypatch.setattr(dpcpp_jobs, "_driver_jobs", lambda cmd: [device, host, bundler])
    scratch = tmp_path / "scratch"
    host_replay = dpcpp_jobs.sycl_context_replay_jobs(["dpcpp"], scratch, "host")
    assert host_replay is not None
    integration_producer, selected_host = host_replay
    assert "-ast-dump=json" not in integration_producer
    assert "-fsyntax-only" in integration_producer
    assert str(scratch / "integration.hpp") in selected_host
    assert selected_host[-2:] == ["-", host[-1]]

    device_replay = dpcpp_jobs.sycl_context_replay_jobs(["dpcpp"], scratch, "device")
    assert device_replay is not None
    (selected_device,) = device_replay
    assert "-fsycl-is-device" in selected_device
    assert "-ast-dump=json" in selected_device
    assert selected_device[-2:] == ["-", device[-1]]


def test_unrecognized_dpcpp_plan_is_not_replayed(bundled_jobs, monkeypatch, tmp_path):
    device, host, bundler = bundled_jobs
    plan = [device, host, [*bundler, "-input=other.ii"]]
    monkeypatch.setattr(dpcpp_jobs, "_driver_jobs", lambda cmd: plan)
    assert dpcpp_jobs.sycl_context_replay_jobs(["dpcpp"], tmp_path, "device") is None


def test_multiple_dpcpp_targets_allow_host_but_require_an_explicit_device(
    bundled_jobs, monkeypatch, tmp_path
):
    device, host, bundler = bundled_jobs
    second_device = [*device[:-2], str(tmp_path / "second.ii"), device[-1]]
    plan = [device, second_device, host, [*bundler, f"-input={second_device[-2]}"]]
    monkeypatch.setattr(dpcpp_jobs, "_driver_jobs", lambda cmd: plan)
    replay = dpcpp_jobs.sycl_context_replay_jobs(["dpcpp"], tmp_path, "host")
    assert replay is not None
    first, second, selected_host = replay
    assert all(
        "-fsycl-is-device" in job and "-ast-dump=json" not in job
        for job in (first, second)
    )
    assert "-ast-dump=json" in selected_host and "-fsycl-is-host" in selected_host
    with pytest.raises(AstContextAmbiguousError, match="-fsycl-targets"):
        dpcpp_jobs.sycl_context_replay_jobs(["dpcpp"], tmp_path, "device")


@pytest.mark.parametrize("prerequisite_exit", [0, 1])
def test_host_layout_replays_integration_before_measuring(
    bundled_jobs, monkeypatch, tmp_path, prerequisite_exit
):
    device, host, bundler = bundled_jobs
    header = tmp_path / "host.hpp"
    header.write_text("struct HostRecord { int field; };\n", encoding="utf-8")
    calls = []
    dump = """*** Dumping AST Record Layout
         0 | struct HostRecord
         0 |   int field
           | [sizeof=4, dsize=4, align=4, nvsize=4, nvalign=4]
"""

    def driver_jobs(cmd):
        assert "-fdump-record-layouts" in cmd
        assert "-ast-dump=json" not in cmd
        source = Path(cmd[-1]).read_text(encoding="utf-8")
        assert f'#include "{header.resolve()}"' in source
        assert "#ifndef __SYCL_DEVICE_ONLY__\n" in source
        return [
            ["-fdump-record-layouts" if tok == "-ast-dump=json" else tok for tok in job]
            for job in (device, host, bundler)
        ]

    def run_job(job, **_kwargs):
        calls.append(job)
        if "-fsycl-is-device" in job:
            assert "-fdump-record-layouts" not in job
            return subprocess.CompletedProcess(job, prerequisite_exit, "", "")
        assert "-fsycl-is-host" in job and "-fdump-record-layouts" in job
        return subprocess.CompletedProcess(job, 0, dump, "")

    monkeypatch.setattr(dpcpp_jobs, "_driver_jobs", driver_jobs)
    monkeypatch.setattr("abicheck.deadline.run_bounded", run_job)
    monkeypatch.setattr(layout_probe, "run_bounded", run_job)
    records = layout_probe.run_builtin_layout_dump(
        "dpcpp",
        "gnu",
        [header],
        [],
        ["HostRecord"],
        sysroot=None,
        nostdinc=False,
        gcc_options=None,
        gcc_option_tokens=(),
        force_cpp=True,
        force_cpp20=True,
        system_includes=(),
        sycl_context="host",
    )
    assert "-fsycl-is-device" in calls[0]
    if prerequisite_exit:
        assert records is None and len(calls) == 1
    else:
        assert [(r["qualified_name"], r["size_bits"]) for r in records] == [
            ("HostRecord", 32)
        ]
        assert len(calls) == 2


@pytest.mark.integration
def test_generated_clang_header_layout_roundtrip(tmp_path):
    compiler = shutil.which("clang++")
    if compiler is None:
        pytest.skip("requires clang++")
    result = check_profile(Profile(compiler), tmp_path)
    assert result["matches"], result


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["host", "device"])
def test_generated_dpcpp_header_layout_roundtrip(tmp_path, kind):
    compiler = os.environ.get("ABICHECK_TEST_DPCPP_COMPILER")
    if compiler is None:
        pytest.skip("set ABICHECK_TEST_DPCPP_COMPILER to test a real DPC++ driver")
    result = check_profile(Profile(str(Path(compiler)), kind), tmp_path)
    assert result["matches"], result
