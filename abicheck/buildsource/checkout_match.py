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

"""Whether the build metadata and the ``--sources`` tree are one checkout."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

from .build_evidence import BuildEvidence
from .model import ExtractorRecord

# A4 thresholds: fire only on a *strong* signal (almost no compile-DB source
# resolves under the tree) over a non-trivial number of units, so an unusual
# build layout is not mistaken for a wrong checkout.
_MISMATCH_MIN_UNITS = 3
_MISMATCH_THRESHOLD = 0.9


def check_build_info_source_mismatch(
    merged: BuildEvidence,
    sources: Path | None,
    extractors: list[ExtractorRecord],
) -> None:
    """A4: record a diagnostic when the L3 compile units describe a different
    checkout than the ``--sources`` tree.

    Collection-time only: ``merge``/collection has no ``DiffResult`` list, so this
    is **not** a ``ChangeKind`` — it rides in the extractor ledger and
    ``BuildEvidence.diagnostics`` (the channels the later compare's coverage
    report surfaces), never as a verdict-bearing finding. Conservative by design
    (see thresholds) so it does not trip the FP-rate gate on unusual layouts.
    """
    if sources is None or not merged.compile_units:
        return
    tree = Path(sources)
    if not tree.is_dir():
        return

    # Match each compile-DB source against the tree by its *relative* path
    # (directory-prefix-stripped, forward-slash normalized), falling back to the
    # basename only when the source is not under its own compile-DB directory.
    # All comparison is string-based on precomputed posix paths — no filesystem
    # resolution — so it is robust to platform separators/drives (Windows CI) and
    # to redacted home prefixes (`~/proj/...`), while still distinguishing two
    # different checkouts that merely share filenames (review).
    tree_rel: set[str] = set()
    tree_names: set[str] = set()
    # Two-component suffixes (`parent/name`) of every tree file, so an
    # absolute/redacted compile-DB source can be matched on more than its bare
    # basename — a wrong checkout that ships `tests/foo.cpp` must not satisfy a
    # compile unit whose source is `src/foo.cpp` (review).
    tree_tail2: set[str] = set()
    for root, _dirs, files in os.walk(tree):
        for fn in files:
            rel = (Path(root) / fn).relative_to(tree).as_posix()
            tree_rel.add(rel)
            tree_names.add(fn)
            parts = rel.split("/")
            if len(parts) >= 2:
                tree_tail2.add("/".join(parts[-2:]))

    def _present(cu: object) -> bool | None:
        src = getattr(cu, "source", "")
        if not src:
            return None
        posix = str(src).replace("\\", "/")
        name = PurePosixPath(posix).name
        directory = (
            str(getattr(cu, "directory", "") or "").replace("\\", "/").rstrip("/")
        )
        if directory and posix.startswith(directory + "/"):
            return posix[len(directory) + 1 :] in tree_rel
        # A genuinely relative source (not rooted at "/", a drive "X:", or a
        # redacted home "~") can be matched against the tree's relative paths.
        rooted = (
            posix.startswith("/")
            or posix.startswith("~")
            or (len(posix) >= 2 and posix[1] == ":")
        )
        if not rooted:
            return posix in tree_rel
        # Absolute / redacted with an unknown root → the redacted/abs prefix is
        # unrecoverable, but require the source's `parent/name` suffix to exist in
        # the tree rather than its basename alone, so a same-named file in a
        # different subtree does not mask a checkout mismatch. Sources with no
        # parent component fall back to the basename.
        parts = [p for p in posix.split("/") if p and p != "~"]
        if len(parts) >= 2:
            return "/".join(parts[-2:]) in tree_tail2
        return name in tree_names

    flags = [r for r in (_present(cu) for cu in merged.compile_units) if r is not None]
    if len(flags) < _MISMATCH_MIN_UNITS:
        return
    missing = sum(1 for present in flags if not present)
    if missing / len(flags) >= _MISMATCH_THRESHOLD:
        detail = (
            f"{missing}/{len(flags)} compile-DB source files are absent from the "
            "--sources tree; build metadata and sources may be different checkouts"
        )
        extractors.append(
            ExtractorRecord(
                name="build_info_source_tree_mismatch", status="failed", detail=detail
            )
        )
        merged.diagnostics.append(f"build_info/source mismatch: {detail}")
