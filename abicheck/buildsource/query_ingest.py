# Copyright 2026 Nikolay Petrov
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

"""Turn the output of abicheck's own build query into build evidence.

The counterpart of :mod:`.build_query`, which decides on the command and runs it.
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from pathlib import Path

from .build_evidence import BuildEvidence
from .model import ExtractorRecord


def _ingest_configured_tree(
    system: str,
    build_dir: Path,
    merged: BuildEvidence,
    extractors: list[ExtractorRecord],
) -> None:
    """Read the build directory a ``cmake`` or ``meson`` configure just wrote.

    The compile DB supplies the commands and the tree itself the targets, link
    steps and toolchains. Paths in it are absolute, so the out-of-tree location
    is fine; the caller removes the directory afterwards.
    """
    from .adapters.compile_db import CompileDbAdapter
    from .build_tree_facts import (
        collect_build_tree,
        enrich_from_build_tree,
        has_compile_facts,
    )

    db = build_dir / "compile_commands.json"
    ev = BuildEvidence()
    if db.is_file():
        ev = CompileDbAdapter(db).collect()
        enrich_from_build_tree(build_dir, ev, extractors, allow_tools=True)
    elif has_compile_facts(build_dir, ninja=False):
        # A preset can select a generator that writes no compile DB.
        collect_build_tree(build_dir, ev, extractors, allow_tools=True)
    else:
        extractors.append(
            ExtractorRecord(
                name="build_query_auto",
                status="partial",
                detail=f"{system} configure ran but produced no compile_commands.json",
            )
        )
        return
    merged.merge(ev)
    extractors.append(
        ExtractorRecord(
            name="build_query_auto",
            status="ok" if ev.compile_units else "partial",
            detail=(
                f"auto-ran `{system}` configure; {len(ev.compile_units)} compile unit(s)"
                if ev.compile_units
                else f"{system} configure produced an empty compile_commands.json"
            ),
        )
    )


def ingest_query_output(
    system: str,
    sources: Path,
    stdout: str,
    merged: BuildEvidence,
    extractors: list[ExtractorRecord],
    build_dir: Path | None = None,
    query_returncode: int = 0,
    *,
    cquery_stdout: str | None = None,
    bazel_targets: Sequence[str] = (),
    default_build_dir: str = ".abicheck-build",
) -> Path | None:
    """Parse a successful query's output and merge it into *merged* (returns None).

    For cmake and meson everything is read from *build_dir* (the out-of-tree
    configure dir, see :func:`_ingest_configured_tree`); for bazel the aquery JSON is
    parsed via :class:`BazelAdapter`. Both merge into *merged* and return ``None``
    (the caller no longer threads a compile-DB path).
    """
    if system in ("cmake", "meson"):
        _ingest_configured_tree(
            system, build_dir or (sources / default_build_dir), merged, extractors
        )
        return None
    if system == "bazel":
        from .adapters.bazel import BazelAdapter

        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix=".aquery.json", delete=False
        ) as tf:
            tf.write(stdout)
            aq = Path(tf.name)
        cq: Path | None = None
        if cquery_stdout:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", suffix=".cquery.json", delete=False
            ) as tf2:
                tf2.write(cquery_stdout)
                cq = Path(tf2.name)
        try:
            # workspace=sources anchors the aquery's relative source/include
            # paths to the tree so source matching + L4 replay resolve. cq is
            # None when the best-effort cquery supplement didn't produce
            # output (BazelAdapter treats a None cquery as simply "no
            # cquery evidence", same as an explicit --build-info aquery-only
            # pack) — ev.targets then stays empty, same as before this fix.
            # targets=bazel_targets (P0.2): the query text itself is already
            # scoped (inferred_query_command/inferred_bazel_cquery_command
            # above), but the adapter also needs the requested roots
            # verbatim so it can stamp BuildEvidence.target_scope --
            # otherwise a scoped query's own requested/resolved accounting
            # would be lost even though the collection itself was scoped.
            ev = BazelAdapter(
                aquery=aq,
                cquery=cq,
                workspace=sources,
                allow_query=False,
                targets=bazel_targets,
            ).collect()
        finally:
            aq.unlink(missing_ok=True)
            if cq is not None:
                cq.unlink(missing_ok=True)
        merged.merge(ev)
        detail = f"auto-ran `bazel aquery`; {len(ev.compile_units)} compile unit(s)"
        detail += (
            f", `bazel cquery`; {len(ev.targets)} target(s)"
            if cq is not None
            else "; bazel cquery supplement unavailable, 0 target(s)"
        )
        extractors.append(
            ExtractorRecord(
                name="build_query_auto",
                status="ok" if ev.compile_units else "partial",
                detail=detail,
            )
        )
        return None
    if system == "make":
        from .adapters.make import MakeAdapter

        ev = MakeAdapter(build_dir=sources, dry_run=stdout).collect()
        merged.merge(ev)
        units = len(ev.compile_units)
        status = (
            "ok"
            if units and query_returncode == 0
            else ("partial" if units else "failed")
        )
        rc_note = "" if query_returncode == 0 else f" (make exited {query_returncode})"
        extractors.append(
            ExtractorRecord(
                name="build_query_auto",
                status=status,
                detail=(
                    f"auto-ran `make -B -n -k -w`; {units} compile unit(s) from "
                    f"dry-run transcript{rc_note}; reduced confidence"
                    if units
                    else f"auto-ran `make -B -n -k -w`{rc_note} but found no compile units"
                ),
            )
        )
        return None
    return None  # pragma: no cover - defensive: only known systems reach ingestion
