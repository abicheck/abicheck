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

"""Snapshot provenance: who/when/what-commit a dumped snapshot came from.

The one owner of the ``created_at``/``git_tag``/``build_id``/``git_commit``
stamp a dump records (snapshot schema v4). It used to live in the CLI
runtime, which left it reachable only through ``abicheck dump``; it is an
operation on a snapshot, not a terminal concern, so any front end that
writes a snapshot reaches it here.
"""

from __future__ import annotations

import datetime
import os
import subprocess
from typing import TYPE_CHECKING

from ..deadline import PROBE_HANG_TIMEOUT_S
from ..storage.generation_ledger import this_build_generations

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["provenance_timestamp", "stamp_provenance"]


def provenance_timestamp(source_date_epoch: str | None) -> str:
    """ISO-8601 UTC timestamp, honouring ``SOURCE_DATE_EPOCH`` when valid."""
    if source_date_epoch:
        try:
            epoch = int(source_date_epoch.strip())
            return datetime.datetime.fromtimestamp(epoch, tz=datetime.UTC).isoformat()
        except (ValueError, OverflowError, OSError):
            # Non-numeric or out-of-range epoch — fall back to wall clock
            # rather than aborting the dump.
            pass
    return datetime.datetime.now(datetime.UTC).isoformat()


def stamp_provenance(
    snap: AbiSnapshot,
    *,
    git_tag: str | None,
    build_id: str | None,
    no_git: bool,
) -> None:
    """Fill provenance metadata on a snapshot (mutates in place).

    ``created_at`` honours ``SOURCE_DATE_EPOCH`` (the reproducible-builds
    standard): when set to a Unix timestamp, that fixed time is used instead of
    the wall clock, so two dumps of an identical library are byte-identical —
    enabling content-addressable caching and reproducible-build verification.
    An unset or malformed value falls back to the current time.
    """
    snap.created_at = provenance_timestamp(os.environ.get("SOURCE_DATE_EPOCH"))
    snap.git_tag = git_tag
    snap.build_id = build_id

    if not no_git:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=PROBE_HANG_TIMEOUT_S,
                check=False,
            )
            if result.returncode == 0:
                snap.git_commit = result.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass  # git not available or not a repo — leave as None


def comparison_input_provenance(snapshot: AbiSnapshot) -> dict[str, object]:
    """Record the identity and extraction facts that the operand carries."""
    provenance: dict[str, object] = {
        "revision_label": snapshot.version or None,
        "binary_sha256": snapshot.binary_sha256,
        "snapshot_git_commit": snapshot.git_commit,
        "frontend": snapshot.ast_producer,
        "toolchain": dict(sorted(snapshot.ast_toolchain.items())),
        "standard": snapshot.ast_resolved_standard,
        "compiler_arguments": list(snapshot.ast_compile_args),
        "sysroot": snapshot.ast_sysroot,
        "from_headers": snapshot.from_headers,
    }
    if snapshot.contract is not None:
        contract = snapshot.contract
        provenance.update(
            profile_fingerprint=contract.profile_fingerprint,
            profile_fields=dict(sorted(contract.profile_fields.items())),
            scope_fingerprint=contract.scope_fingerprint,
            scope_fields=dict(sorted(contract.scope_fields.items())),
        )
    extractor, resolver, source = snapshot.fact_generations or this_build_generations(
        carries_source_facts=snapshot.build_source is not None
    )
    provenance["fact_generations"] = {
        "extractor": extractor,
        "resolver": resolver,
        "source": source,
    }
    if snapshot.dump_provenance:
        provenance["dump"] = dict(snapshot.dump_provenance)
    if snapshot.ast_fallback_reason:
        provenance["frontend_fallback"] = snapshot.ast_fallback_reason
    return provenance


def analyzer_version() -> str:
    """Installed abicheck version, including the source build identifier."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("abicheck")
    except PackageNotFoundError:
        return "unrecorded"


def comparison_input_pair(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, object]:
    """The per-member receipt shared by successful and refused comparisons."""
    return {
        "analyzer_version": analyzer_version(),
        "old": comparison_input_provenance(old),
        "new": comparison_input_provenance(new),
    }
