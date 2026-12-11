# SPDX-License-Identifier: Apache-2.0
"""``project capture-baselines`` end to end, read back by ``compare-clients``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from tests._abicheck_subprocess import abicheck_command

pytestmark = pytest.mark.integration

CONFIG = """\
profiles:
  native-clang: {compile: {frontend: clang, standard: c++17}}
  castxml-clang: {compile: {frontend: castxml, standard: c++17}}
  sycl: {compile: {frontend: clang, binding: dpcpp, standard: c++17, args: [-DSYCL_LIKE]}}
release:
  bindings: {dpcpp: DPCPP}
  libraries:
    libcpu.so: {profiles: [native-clang], headers: [cpu.hpp], includes: [.]}
    libdpc.so: {profiles: [sycl], headers: [dpc.hpp], includes: [.]}
"""
MATRIX = """\
config: sdk.yml
clients:
  castxml: {baseline: release.zip, profile-map: {native-clang: castxml-clang}}
  clang: {baseline: release.zip}
"""


def _build(sdk, name, symbol):
    (sdk / f"{name}.hpp").write_text(f'extern "C" int {symbol}();')
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", sdk / f"lib{name}.so"],
        input=f'extern "C" int {symbol}() {{ return 1; }}',
        text=True,
        check=True,
    )


@pytest.fixture
def workspace(tmp_path):
    if not all(shutil.which(t) for t in ("g++", "clang++", "castxml")):
        pytest.skip("requires g++, clang++ and CastXML")
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    _build(sdk, "cpu", "cpu_v1")
    _build(sdk, "dpc", "dpc_v1")
    (tmp_path / "sdk.yml").write_text(CONFIG.replace("DPCPP", "clang++"))
    (tmp_path / "clients.yml").write_text(MATRIX)
    env = dict(os.environ, XDG_CACHE_HOME=str(tmp_path / "cache"))
    return tmp_path, sdk, env


def _capture(root, sdk, env, matrix="clients.yml", output="release.zip"):
    return subprocess.run(
        [
            *abicheck_command(),
            "project",
            "capture-baselines",
            sdk,
            root / matrix,
            "-o",
            root / output,
            "--label",
            "v1",
            "--receipt",
            root / "receipt.json",
        ],
        env=env,
        capture_output=True,
        text=True,
    )


def test_two_profile_capture_keeps_sycl_profile_and_compares(workspace):
    root, sdk, env = workspace
    result = _capture(root, sdk, env)
    assert result.returncode == 0, result.stderr
    receipt = json.loads((root / "receipt.json").read_text(encoding="utf-8"))
    clients = {c["client"]: c["libraries"] for c in receipt["clients"]}
    assert clients["castxml"]["libcpu.so"]["frontend"] == "castxml"
    assert clients["clang"]["libcpu.so"]["frontend"] == "clang"
    for libraries in clients.values():
        assert libraries["libdpc.so"]["profile"] == "sycl"
        assert libraries["libdpc.so"]["frontend"] == "clang"
        assert "-DSYCL_LIKE" in libraries["libdpc.so"]["compile_args"]
    compare = [*abicheck_command(), "compare-clients", sdk, root / "clients.yml"]
    clean = subprocess.run([*compare, "--reports", root / "r0"], env=env)
    assert clean.returncode == 0
    _build(sdk, "cpu", "cpu_v2")
    strict = subprocess.run([*compare, "--reports", root / "r1"], env=env)
    approved = subprocess.run(
        [*compare, "--reports", root / "r2", "--allow-breaking"], env=env
    )
    assert strict.returncode == 4
    assert approved.returncode == 0
    gate = json.loads((root / "r2" / "gate.json").read_text(encoding="utf-8"))
    assert gate["status"] == "pass_with_approved_break"
    assert "BREAKING" in (root / "r2" / "clang.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda r: (r / "clients.yml").write_text(
                MATRIX.replace("castxml-clang", "nope")
            ),
            "unknown profile",
        ),
        (
            lambda r: (r / "sdk" / "dpc.hpp").unlink(),
            "required header dpc.hpp is missing",
        ),
        (
            lambda r: (r / "sdk.yml").write_text(
                CONFIG.replace("DPCPP", "no-such-icpx")
            ),
            "compiler 'no-such-icpx' is not on PATH",
        ),
        (lambda r: (r / "sdk" / "libdpc.so").unlink(), "libdpc.so"),
    ],
    ids=[
        "unknown-profile",
        "missing-header",
        "missing-sycl-frontend",
        "missing-library",
    ],
)
def test_incomplete_capture_publishes_nothing(workspace, mutate, message):
    root, sdk, env = workspace
    mutate(root)
    result = _capture(root, sdk, env)
    assert result.returncode != 0
    assert message in result.stderr
    assert not (root / "release.zip").exists()


def test_single_client_without_member_writes_plain_bundle_facts(workspace):
    root, sdk, env = workspace
    (root / "main.yml").write_text(
        "config: sdk.yml\nclients:\n  main: {baseline: main.zip, profile-map: {native-clang: castxml-clang}}\n"
    )
    assert _capture(root, sdk, env, "main.yml", "main.zip").returncode == 0
    receipt = json.loads((root / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["packed"] is False
    assert receipt["clients"][0]["libraries"]["libdpc.so"]["profile"] == "sycl"
