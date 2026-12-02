# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Offline tests for the shared conda-forge engine (``conda_harness``).

Pure resolution, extraction and bounded subprocess behavior are exercised
offline. The full orchestration is validated against real packages.
"""

from __future__ import annotations

import importlib.util
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path("skills-src/evaluation/validation/scripts/conda_harness.py")


def _load_module():
    spec = importlib.util.spec_from_file_location("conda_harness", _SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.skipif(os.name != "posix", reason="only POSIX supervises the child group")
def test_timed_out_compare_releases_parser_worker_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import fcntl

    mod = _load_module()
    lock_path = tmp_path / "worker.lock"
    cli = tmp_path / "abicheck"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import fcntl, os, signal, sys\n"
        "if os.fork():\n"
        "    os.wait()\n"
        "else:\n"
        "    with open(sys.argv[2], 'w') as lock:\n"
        "        fcntl.flock(lock, fcntl.LOCK_EX)\n"
        "        print(os.getpid(), file=lock, flush=True)\n"
        "        signal.pause()\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)

    with pytest.raises(subprocess.TimeoutExpired):
        mod.run_abicheck(str(lock_path), "new.so", "1", "2", timeout=2)

    with lock_path.open(encoding="utf-8") as lock:
        worker_pid = int(lock.read())
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.kill(worker_pid, signal.SIGKILL)
            pytest.fail("the timed-out comparison left its worker holding the lock")


# A trimmed anaconda.org-style payload: two versions, two subdirs, multiple builds.
_API = {
    "files": [
        {
            "version": "2.9.4",
            "basename": "linux-64/libxml2-2.9.4-0.tar.bz2",
            "attrs": {"subdir": "linux-64"},
        },
        {
            "version": "2.9.4",
            "basename": "linux-64/libxml2-2.9.4-4.tar.bz2",
            "attrs": {"subdir": "linux-64"},
        },
        {
            "version": "2.9.4",
            "basename": "linux-64/libxml2-2.9.4-2.tar.bz2",
            "attrs": {"subdir": "linux-64"},
        },
        {
            "version": "2.9.4",
            "basename": "osx-64/libxml2-2.9.4-4.tar.bz2",
            "attrs": {"subdir": "osx-64"},
        },
        {
            "version": "2.9.3",
            "basename": "linux-64/libxml2-2.9.3-9.tar.bz2",
            "attrs": {"subdir": "linux-64"},
        },
    ]
}


def test_conda_download_url_joins_channel_and_basename() -> None:
    mod = _load_module()
    assert (
        mod.conda_download_url("linux-64/libxml2-2.9.4-4.tar.bz2")
        == "https://conda.anaconda.org/conda-forge/linux-64/libxml2-2.9.4-4.tar.bz2"
    )
    # tolerate a stray leading slash on the basename
    assert mod.conda_download_url("/linux-64/x.conda").count("conda-forge//") == 0


def test_conda_download_url_prefers_record_download_url_for_other_channels() -> None:
    # Intel-channel packages 301-redirect on the conda CDN path, so the API
    # file record's (protocol-relative) download_url must be used instead.
    mod = _load_module()
    bn = "linux-64/oneccl-devel-2021.13.0-intel_299.tar.bz2"
    api = {
        "files": [
            {"basename": bn, "download_url": f"//api.anaconda.org/download/intel/{bn}"}
        ]
    }
    assert (
        mod.conda_download_url(bn, api)
        == f"https://api.anaconda.org/download/intel/{bn}"
    )
    # No record for the basename → fall back to the CDN form for the channel.
    assert mod.conda_download_url(bn, {"files": []}, channel="intel") == (
        f"https://conda.anaconda.org/intel/{bn}"
    )


def test_evaluate_pair_preserves_manifest_channel_for_url_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    mod = _load_module()
    urls: list[str] = []

    monkeypatch.setattr(
        mod,
        "resolve_pair",
        lambda pair, api, subdir: (
            "linux-64/old-1.0-0.tar.bz2",
            "linux-64/new-2.0-0.tar.bz2",
        ),
    )

    def fake_fetch(url: str, out: Path) -> None:
        urls.append(url)
        out.write_bytes(b"pkg")

    monkeypatch.setattr(mod, "fetch_file", fake_fetch)
    monkeypatch.setattr(mod, "extract_sos", lambda pkg, into: {"libx": str(pkg)})
    monkeypatch.setattr(
        mod, "run_abicheck", lambda old, new, ov, nv: {"verdict": "COMPATIBLE"}
    )

    verdict = mod.evaluate_pair(
        {
            "pair": "x",
            "old_ver": "1.0",
            "new_ver": "2.0",
            "channel": "intel",
        },
        {"files": []},
        "linux-64",
        tmp_path,
        1,
    )

    assert verdict == "COMPATIBLE"
    assert urls == [
        "https://conda.anaconda.org/intel/linux-64/old-1.0-0.tar.bz2",
        "https://conda.anaconda.org/intel/linux-64/new-2.0-0.tar.bz2",
    ]


def test_select_conda_basename_picks_newest_build_in_subdir() -> None:
    mod = _load_module()
    # highest build number (-4) wins among the three linux-64 builds of 2.9.4
    assert (
        mod.select_conda_basename(_API, "2.9.4", "linux-64")
        == "linux-64/libxml2-2.9.4-4.tar.bz2"
    )
    # subdir is respected
    assert (
        mod.select_conda_basename(_API, "2.9.4", "osx-64")
        == "osx-64/libxml2-2.9.4-4.tar.bz2"
    )
    # missing version -> None (pair stays UNCOMPARABLE upstream)
    assert mod.select_conda_basename(_API, "9.9.9", "linux-64") is None
    assert mod.select_conda_basename(_API, "2.9.4", "win-64") is None


def test_build_number_parses_hash_and_plain_builds() -> None:
    mod = _load_module()
    assert mod.build_number("linux-64/zstd-1.5.5-hfc55251_0.conda") == 0
    assert mod.build_number("linux-64/libxml2-2.9.4-4.tar.bz2") == 4
    assert mod.build_number("linux-64/tbb-2021.9.0-hf52228f_3.conda") == 3
    assert mod.build_number("no-build-number") == -1


def test_logical_name_strips_so_suffix_and_embedded_version() -> None:
    mod = _load_module()
    assert mod.logical_name("lib/libxml2.so.2.9.4") == "libxml2"
    assert mod.logical_name("lib/libcapnp-1.4.0.so") == "libcapnp"
    assert mod.logical_name("lib/libssl.so.3") == "libssl"


def test_extract_tar_zst_python_backend(tmp_path: Path) -> None:
    # Guards the .conda path: when zstandard is importable the loop must extract
    # a .tar.zst without any system zstd binary. Skips where it isn't installed
    # (the runtime then relies on the documented tar --zstd fallback).
    import io
    import tarfile

    zstandard = pytest.importorskip("zstandard")
    mod = _load_module()

    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tf:
        payload = b"\x7fELF-not-a-real-elf"
        info = tarfile.TarInfo("lib/libfoo.so.1")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    zst = tmp_path / "pkg-foo.tar.zst"
    zst.write_bytes(zstandard.ZstdCompressor().compress(raw.getvalue()))

    into = tmp_path / "out"
    into.mkdir()
    mod.extract_tar_zst(zst, into)

    extracted = into / "lib" / "libfoo.so.1"
    assert extracted.is_file()
    assert extracted.read_bytes() == payload


def test_extract_sos_skips_non_elf_linker_scripts(tmp_path: Path) -> None:
    # A conda package can ship a GNU ld linker-script `.so` (plain text). It must
    # not be recorded as a shared object, or abicheck gets fed a text file and an
    # otherwise comparable pair is wrongly skipped.
    import tarfile

    mod = _load_module()

    pkgdir = tmp_path / "stage"
    lib = pkgdir / "lib"
    lib.mkdir(parents=True)
    (lib / "libfoo.so.1").write_bytes(b"\x7fELF\x02\x01\x01\x00rest")  # real ELF
    (lib / "libfoo.so").write_text("INPUT(libfoo.so.1)\n")  # ld linker script

    pkg = tmp_path / "pkg-foo-1.0-0.tar.bz2"
    with tarfile.open(pkg, "w:bz2") as tf:
        tf.add(lib / "libfoo.so.1", arcname="lib/libfoo.so.1")
        tf.add(lib / "libfoo.so", arcname="lib/libfoo.so")

    sos = mod.extract_sos(pkg, tmp_path / "out")
    assert list(sos) == ["libfoo"]  # one logical lib, from the ELF only
    assert sos["libfoo"].endswith("libfoo.so.1")


def test_abicheck_verdict_removes_temp_file(monkeypatch: pytest.MonkeyPatch) -> None:
    # abicheck_verdict writes to a NamedTemporaryFile(delete=False); it must
    # clean that up so a full run doesn't litter the temp dir. Stub the
    # subprocess so the test stays offline.
    mod = _load_module()
    captured: dict[str, str] = {}

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        # `-o` carries a FORMAT=DESTINATION operand (plan slice 7m); the
        # destination is the half after the first `=`, split the same way
        # the real CLI splits it.
        operand = cmd[cmd.index("-o") + 1]
        out = operand.split("=", 1)[1]
        captured["out"] = out
        Path(out).write_text('{"verdict": "COMPATIBLE"}')
        return None

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    verdict = mod.abicheck_verdict("old.so", "new.so", "1.0", "2.0")

    assert verdict == "COMPATIBLE"
    assert not Path(captured["out"]).exists()  # temp file cleaned up


def test_scope_sensitive_breaking_only_true_for_internal_symbol_removal() -> None:
    # All breaking findings are exported-but-internal symbol removals -> the
    # result is explainable as a header-scope divergence.
    mod = _load_module()
    data = {
        "verdict": "BREAKING",
        "changes": [
            {
                "kind": "func_removed_elf_only",
                "symbol": "_TIFFNoFixupTags",
                "severity": "breaking",
            },
            {
                "kind": "symbol_size_changed",
                "symbol": "TIFFFaxBlackTable",
                "severity": "breaking",
            },
            {
                "kind": "soname_bump_recommended",
                "symbol": "DT_SONAME",
                "severity": "compatible",
            },
        ],
    }
    assert mod.scope_sensitive_breaking_only(data) is True


def test_scope_sensitive_breaking_only_false_for_param_change() -> None:
    """A func_params_changed is inferred and stays scored (Codex review #349).

    Parameter/signature changes are derived from DWARF on a still-present symbol,
    so they can be a genuine abicheck false positive on a public function and the
    oracle's removal counter says nothing about their scope. They must not be
    auto-excused as scope divergence.
    """
    mod = _load_module()
    data = {
        "verdict": "BREAKING",
        "changes": [
            {
                "kind": "func_removed_elf_only",
                "symbol": "_nettle_cnd_swap",
                "severity": "breaking",
            },
            {
                "kind": "func_params_changed",
                "symbol": "_nettle_ecc_mod",
                "severity": "breaking",
            },
        ],
    }
    assert mod.scope_sensitive_breaking_only(data) is False


def test_scope_sensitive_breaking_only_false_for_type_level_break() -> None:
    # A type-level layout break is NOT scope-sensitive: it must stay a genuine
    # disagreement, never auto-excused.
    mod = _load_module()
    data = {
        "verdict": "BREAKING",
        "changes": [
            {
                "kind": "func_removed_elf_only",
                "symbol": "_internal",
                "severity": "breaking",
            },
            {
                "kind": "type_size_changed",
                "symbol": "PublicStruct",
                "severity": "breaking",
            },
        ],
    }
    assert mod.scope_sensitive_breaking_only(data) is False


def test_scope_sensitive_breaking_only_false_when_no_breaking() -> None:
    mod = _load_module()
    data = {
        "verdict": "COMPATIBLE",
        "changes": [
            {"kind": "func_added", "symbol": "x", "severity": "compatible"},
        ],
    }
    assert mod.scope_sensitive_breaking_only(data) is False


def test_verdict_of_prefers_top_level_then_summary() -> None:
    mod = _load_module()
    assert mod.verdict_of({"verdict": "BREAKING"}) == "BREAKING"
    assert mod.verdict_of({"summary": {"verdict": "COMPATIBLE"}}) == "COMPATIBLE"
    assert mod.verdict_of({}) is None
