# SPDX-License-Identifier: Apache-2.0
"""Execute client comparisons with a memory-bounded worker pool."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from ..deadline import run_bounded
from ..errors import SnapshotError
from ..process_resources import BudgetedExecutor, mem_cap
from ..storage.bundle_archive import (
    DEFAULT_MAX_BLOB_BYTES,
    MANIFEST_MEMBER,
    MAX_ARCHIVE_MEMBERS,
    BundleArchiveReader,
)
from ..storage.bundle_archive_cd_guard import reject_absurd_central_directory
from ..storage.client_baseline_archive import (
    CLIENT_BASELINE_ARCHIVE_TYPE,
    CLIENT_BASELINE_PROFILE_ENV,
    ClientBaselineProfile,
)
from .bundle_facts_library_overrides import RELEASE_PROFILE_SELECTION_SCHEMA


@dataclass(frozen=True)
class ClientProfile:
    name: str
    baseline: Path
    config: Path
    baseline_member: str | None = None
    profile_map: tuple[tuple[str, str], ...] = ()


def run_client_matrix(
    clients: list[ClientProfile],
    *,
    sdk: Path,
    reports: Path,
    policy: str | None,
    new_label: str | None,
    jobs: int,
    job_memory_gib: float,
    notify: Callable[[str], None],
) -> list[int]:
    cap = mem_cap(job_memory_gib)
    requested = min(len(clients), jobs, os.cpu_count() or 1, cap or jobs)
    with (
        tempfile.TemporaryDirectory(prefix="abicheck-clients-") as cache,
        BudgetedExecutor(requested) as pool,
    ):
        workers = pool.granted_threads or 1
        notify(f"Comparing {len(clients)} clients with {workers} worker(s)")
        env = dict(os.environ, ABICHECK_SNAPSHOT_CACHE_WRITE="1")
        env.pop(CLIENT_BASELINE_PROFILE_ENV, None)
        env.setdefault("ABICHECK_TEMPORARY_SNAPSHOT_DIR", cache)
        if workers > 1:
            # Bound nested release fan-out as well as the outer pool.
            env["ABICHECK_MEMBER_JOBS"] = "1"
        compare = partial(
            _compare_client,
            sdk=sdk,
            reports=reports,
            policy=policy,
            label=new_label,
            cache=Path(cache),
            env=env,
            notify=notify,
        )
        return list(pool.map(compare, clients))


def _baseline_file(client: ClientProfile, cache: Path) -> tuple[Path, str | None]:
    member = client.baseline_member
    if member is None:
        # A capture-baselines archive keys each client by its name.
        if _is_client_baseline_archive(client.baseline):
            member = client.name
        else:
            return client.baseline, None
    destination = cache / "baselines" / client.name / member
    with client.baseline.open("rb") as stream:
        reject_absurd_central_directory(
            stream, client.baseline, max_entries=MAX_ARCHIVE_MEMBERS
        )
        with ZipFile(stream) as archive:
            entries = [item for item in archive.infolist() if item.filename == member]
            if MANIFEST_MEMBER in archive.namelist():
                # The bundle reader owns its stream. Keep the original open
                # for ordinary ZIP members without reopening the archive path.
                probe = os.fdopen(os.dup(stream.fileno()), "rb")
                with BundleArchiveReader.from_open_file(
                    probe, client.baseline
                ) as reader:
                    try:
                        index = reader.read_manifest()
                    except SnapshotError:
                        if not entries:
                            raise
                    else:
                        if index.get("artifact_type") == CLIENT_BASELINE_ARCHIVE_TYPE:
                            ClientBaselineProfile(
                                reader, client.baseline, index, member
                            )
                            return client.baseline, member
            if len(entries) != 1 or entries[0].is_dir():
                raise ValueError(
                    f"Expected a single file named {member!r} in {client.baseline}"
                )
            entry = entries[0]
            if entry.file_size > DEFAULT_MAX_BLOB_BYTES:
                raise ValueError(
                    f"Baseline member {member!r} exceeds the archive member size limit"
                )
            destination.parent.mkdir(parents=True)
            with archive.open(entry) as source, destination.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    return destination, None


def _is_client_baseline_archive(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            reject_absurd_central_directory(
                stream, path, max_entries=MAX_ARCHIVE_MEMBERS
            )
            with ZipFile(stream) as archive:
                if MANIFEST_MEMBER not in archive.namelist():
                    return False
            stream.seek(0)
            with BundleArchiveReader.from_open_file(
                os.fdopen(os.dup(stream.fileno()), "rb"), path
            ) as reader:
                index = reader.read_manifest()
    except (OSError, BadZipFile, SnapshotError, ValueError):
        return False
    return index.get("artifact_type") == CLIENT_BASELINE_ARCHIVE_TYPE


def _compare_client(
    client: ClientProfile,
    *,
    sdk: Path,
    reports: Path,
    policy: str | None,
    label: str | None,
    cache: Path,
    env: dict[str, str],
    notify: Callable[[str], None],
) -> int:
    name = client.name
    notify(f"Comparing client {name}")
    try:
        # Clear stale reports so a failed rerun cannot present the previous result.
        markdown, json_report = (
            reports / f"{name}.{suffix}" for suffix in ("md", "json")
        )
        markdown.unlink(missing_ok=True)
        json_report.unlink(missing_ok=True)
        baseline, profile = _baseline_file(client, cache)
        if profile is not None:
            env = {**env, CLIENT_BASELINE_PROFILE_ENV: profile}
        args = [
            sys.executable,
            "-I",
            "-m",
            "abicheck",
            "compare",
            str(baseline),
            str(sdk),
            "--config",
            str(client.config),
            "--depth",
            "headers",
            "-o",
            f"markdown={markdown}",
            "-o",
            f"json={json_report}",
        ]
        if client.profile_map:
            selection = cache / f"{name}-profiles.json"
            selection.write_text(
                json.dumps(
                    {
                        "schema": RELEASE_PROFILE_SELECTION_SCHEMA,
                        "profile-map": dict(client.profile_map),
                    }
                ),
                encoding="utf-8",
            )
            args.extend(["--bundle-facts-library-manifest", str(selection)])
        if policy:
            args.extend(["--policy", policy])
        if label:
            args.extend(["--label", f"new={label}"])
        code = run_bounded(args, env=env, timeout=6 * 60 * 60).returncode
    except subprocess.TimeoutExpired:
        notify(f"Client {name} exceeded the six-hour CI timeout")
        return 124
    except (OSError, ValueError, BadZipFile, SnapshotError, RuntimeError) as exc:
        notify(f"Could not run client {name}: {exc}")
        return 125
    return code if code >= 0 else 128 - code
