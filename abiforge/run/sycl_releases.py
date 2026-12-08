# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Stage pinned DPC++ release binaries and check their exported UR surface."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZipFile

import zstandard

from abiforge.checkers import abicheck_cli
from abiforge.run.sycl_plugins import build, compare, dump

FIXTURE_ENV = "ABIFORGE_SYCL_RELEASE_FIXTURES"
_HISTORICAL_RUNTIME = "libsycl.so.8.0.0"
_HISTORICAL_ADAPTER = "libur_adapter_level_zero.so.0.10.8"
_LEGACY_PI_RUNTIME = "libsycl.so.7.2.0"
_LEGACY_PI_PLUGIN = "libpi_opencl.so"
RELEASE_ARTIFACTS = (
    (
        "intel-sycl-rt-2025.0.0-h7a4b287_1169",
        "7794053b27c18d363f283ab6061c0bf6b3be9ef7b822e3179cfb818fb5b4a84e",
        (_HISTORICAL_RUNTIME,),
    ),
    (
        "intel-cmplr-lib-ur-2025.0.0-h04fd95a_1169",
        "10538448e197cfbb001cb189a40b3e9da19ebb30eeae12a3da086b5997466c69",
        (_HISTORICAL_ADAPTER,),
    ),
    (
        "intel-sycl-rt-2024.2.0-h7a4b287_982",
        "495e3ab3ea6ad8bc8c3624fa567f7a592dae9aa3fc50b7cb1dbe9a5df0143ed2",
        (_LEGACY_PI_RUNTIME, _LEGACY_PI_PLUGIN),
    ),
)
_CURRENT_ARTIFACTS = ("libsycl.so.9.0.0", "libur_adapter_level_zero.so.0.12.0")
_ADAPTER_NAME = "libur_adapter_level_zero.so.0"
_ADDED_EXPORTS = (
    "urGetAdapterProcAddrTable",
    "urGetDeviceExpProcAddrTable",
    "urGetEventExpProcAddrTable",
    "urGetGraphExpProcAddrTable",
    "urGetIPCExpProcAddrTable",
    "urGetMemoryExportExpProcAddrTable",
    "urGetQueueExpProcAddrTable",
)
_REMOVED_EXPORTS = ("urGetGlobalProcAddrTable", "urGetKernelExpProcAddrTable")


def _extract_artifacts(package: Path, filenames: tuple[str, ...], output: Path) -> None:
    remaining = {f"lib/{name}": output / name for name in filenames}
    with ZipFile(package) as archive:
        with archive.open(f"pkg-{package.stem}.tar.zst") as compressed:
            with zstandard.ZstdDecompressor().stream_reader(compressed) as decoded:
                with tarfile.open(fileobj=decoded, mode="r|") as payload:
                    for member in payload:
                        if member.name not in remaining or not member.isfile():
                            continue
                        extracted = payload.extractfile(member)
                        assert extracted is not None
                        with extracted, remaining.pop(member.name).open("wb") as target:
                            shutil.copyfileobj(extracted, target)
                        if not remaining:
                            return
    raise ValueError(f"{package.name} does not contain {sorted(remaining)}")


class _HttpsRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise HTTPError(
                req.full_url, code, "Expected an HTTPS redirect", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def install(destination: Path) -> None:
    """Download and verify the published packages before staging their ELFs."""
    destination.mkdir(parents=True, exist_ok=True)
    download = build_opener(_HttpsRedirects()).open
    with TemporaryDirectory(dir=destination) as temporary:
        work = Path(temporary)
        for package, expected_digest, filenames in RELEASE_ARTIFACTS:
            archive = work / f"{package}.conda"
            url = f"https://conda.anaconda.org/conda-forge/linux-64/{archive.name}"
            with download(url, timeout=60) as response, archive.open("wb") as target:
                shutil.copyfileobj(response, target)
            with archive.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if digest != expected_digest:
                raise ValueError(f"Unexpected SHA-256 for {archive.name}: {digest}")
            _extract_artifacts(archive, filenames, work)
        for _, _, filenames in RELEASE_ARTIFACTS:
            for filename in filenames:
                (work / filename).replace(destination / filename)


def compare_runtime_releases(out: Path, historical: Path, current: Path) -> dict:
    """Put the same provider beside each release and compare saved snapshots."""
    provider = out / "libprobe.so"
    build(provider, ("campaign_anchor",))
    current_runtime, current_adapter = _CURRENT_ARTIFACTS
    saved = {}
    for side, source, runtime, adapter in (
        ("old", historical, _HISTORICAL_RUNTIME, _HISTORICAL_ADAPTER),
        ("new", current, current_runtime, current_adapter),
        ("control", historical, _HISTORICAL_RUNTIME, _HISTORICAL_ADAPTER),
    ):
        directory = out / side
        directory.mkdir()
        (directory / runtime).symlink_to((source / runtime).resolve(strict=True))
        (directory / _ADAPTER_NAME).symlink_to((source / adapter).resolve(strict=True))
        library = directory / provider.name
        shutil.copyfile(provider, library)
        saved[side] = out / f"{side}.abi.json"
        dump(library, saved[side])

    control = compare(out, "release-control", saved["old"], saved["control"], [])
    if not control["matches"]:
        raise RuntimeError(f"Unchanged release produced {control['actual']}")
    expected = {
        ("sycl_pi_entrypoint_added", f"sycl::ur::level_zero::{name}")
        for name in _ADDED_EXPORTS
    } | {
        ("sycl_pi_entrypoint_removed", f"sycl::ur::level_zero::{name}")
        for name in _REMOVED_EXPORTS
    }
    expected.add(("sycl_runtime_version_changed", "sycl::runtime"))
    stem = "release-upgrade"
    outcome = compare(
        out, stem, saved["old"], saved["new"], [kind for kind, _ in expected]
    )
    report = abicheck_cli.parse((out / f"{stem}.json").read_text())
    findings = {
        (change["kind"], change["symbol"])
        for change in report["changes"]
        if change["kind"].startswith("sycl_")
    }
    versions = [
        (change["old_value"], change["new_value"])
        for change in report["changes"]
        if change["kind"] == "sycl_runtime_version_changed"
    ]
    return {
        **outcome,
        "matches": outcome["matches"]
        and findings == expected
        and versions == [("8.0.0", "9.0.0")],
        "versions": versions,
        "unexpected_findings": sorted(findings - expected),
        "missing_findings": sorted(expected - findings),
    }


_PI_VERSION_LOOKUP = """import ctypes as c
import sys

init = c.CDLL(sys.argv[1]).piPluginInit
init.argtypes = (c.c_void_p,)
init.restype = c.c_int
# This release's pi_plugin starts with two 20-byte version arrays followed
# by a function table. Leave room for the full table filled by piPluginInit.
plugin = c.create_string_buffer(4096)
plugin.value = b"15.47.1"
assert init(plugin) == 0
print(bytes(plugin)[20:40].split(b"\\0", 1)[0].decode("ascii"))
"""


def compare_runtime_pi_version(out: Path, historical: Path, current: Path) -> dict:
    """Observe a legacy PI adapter's revision before and after changing it."""
    runtime = (historical / _LEGACY_PI_RUNTIME).resolve(strict=True)
    plugin = (historical / _LEGACY_PI_PLUGIN).read_bytes()
    original, replacement = b"15.47.1\0", b"15.47.2\0"
    if plugin.count(original) != 2 or replacement in plugin:
        raise RuntimeError("Unexpected version objects in the pinned PI OpenCL plugin")
    provider = out / "libprobe.so"
    build(provider, ("campaign_anchor",))
    env = {
        **os.environ,
        "LD_LIBRARY_PATH": os.pathsep.join(
            path
            for path in (str(current), os.environ.get("LD_LIBRARY_PATH", ""))
            if path
        ),
    }
    saved = {}
    observations = []
    for side, data, version in (
        ("old", plugin, "15.47.1"),
        ("new", plugin.replace(original, replacement), "15.47.2"),
    ):
        directory = out / side
        directory.mkdir()
        (directory / runtime.name).symlink_to(runtime)
        adapter = directory / _LEGACY_PI_PLUGIN
        adapter.write_bytes(data)
        result = subprocess.run(
            [sys.executable, "-c", _PI_VERSION_LOOKUP, str(adapter)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        observed = result.stdout.strip()
        if observed != version:
            raise RuntimeError(
                f"{side} PI plugin reported {observed!r}, expected {version}"
            )
        observations.append(observed)
        library = directory / provider.name
        shutil.copyfile(provider, library)
        saved[side] = out / f"{side}.abi.json"
        dump(library, saved[side])

    kind = "sycl_pi_version_changed"
    stem = "pi-version-change"
    outcome = compare(out, stem, saved["old"], saved["new"], [kind])
    report = abicheck_cli.parse((out / f"{stem}.json").read_text())
    versions = [
        (change["old_value"], change["new_value"])
        for change in report["changes"]
        if change["kind"] == kind
    ]
    return {
        **outcome,
        "matches": outcome["matches"] and versions == [tuple(observations)],
        "versions": versions,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    install(parser.parse_args().destination)


if __name__ == "__main__":
    main()
