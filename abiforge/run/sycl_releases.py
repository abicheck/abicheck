# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Stage pinned DPC++ release binaries and check their exported UR surface."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

import zstandard

from abiforge.checkers import abicheck_cli
from abiforge.run.sycl_plugins import build, compare, dump

FIXTURE_ENV = "ABIFORGE_SYCL_RELEASE_FIXTURES"
RELEASE_ARTIFACTS = (
    (
        "intel-sycl-rt-2025.0.0-h7a4b287_1169",
        "7794053b27c18d363f283ab6061c0bf6b3be9ef7b822e3179cfb818fb5b4a84e",
        "libsycl.so.8.0.0",
    ),
    (
        "intel-cmplr-lib-ur-2025.0.0-h04fd95a_1169",
        "10538448e197cfbb001cb189a40b3e9da19ebb30eeae12a3da086b5997466c69",
        "libur_adapter_level_zero.so.0.10.8",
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


def _extract_artifact(package: Path, filename: str, output: Path) -> None:
    with ZipFile(package) as archive:
        with archive.open(f"pkg-{package.stem}.tar.zst") as compressed:
            with zstandard.ZstdDecompressor().stream_reader(compressed) as decoded:
                with tarfile.open(fileobj=decoded, mode="r|") as payload:
                    for member in payload:
                        if member.name != f"lib/{filename}" or not member.isfile():
                            continue
                        extracted = payload.extractfile(member)
                        assert extracted is not None
                        with extracted, output.open("wb") as target:
                            shutil.copyfileobj(extracted, target)
                        return
    raise ValueError(f"{package.name} does not contain lib/{filename}")


def install(destination: Path) -> None:
    """Download and verify the two published packages before staging their ELFs."""
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as temporary:
        work = Path(temporary)
        for package, expected_digest, filename in RELEASE_ARTIFACTS:
            archive = work / f"{package}.conda"
            url = f"https://conda.anaconda.org/conda-forge/linux-64/{archive.name}"
            with urlopen(url, timeout=60) as response, archive.open("wb") as target:  # noqa: S310 - fixed HTTPS origin
                shutil.copyfileobj(response, target)
            with archive.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            if digest != expected_digest:
                raise ValueError(f"Unexpected SHA-256 for {archive.name}: {digest}")
            _extract_artifact(archive, filename, work / filename)
        for _, _, filename in RELEASE_ARTIFACTS:
            (work / filename).replace(destination / filename)


def compare_runtime_releases(out: Path, historical: Path, current: Path) -> dict:
    """Put the same provider beside each release and compare saved snapshots."""
    provider = out / "libprobe.so"
    build(provider, ("campaign_anchor",))
    historical_runtime, historical_adapter = (record[2] for record in RELEASE_ARTIFACTS)
    current_runtime, current_adapter = _CURRENT_ARTIFACTS
    saved = {}
    for side, source, runtime, adapter in (
        ("old", historical, historical_runtime, historical_adapter),
        ("new", current, current_runtime, current_adapter),
        ("control", historical, historical_runtime, historical_adapter),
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    install(parser.parse_args().destination)


if __name__ == "__main__":
    main()
