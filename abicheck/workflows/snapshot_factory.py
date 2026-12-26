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

"""The one place a fresh :class:`~abicheck.model.AbiSnapshot` is built.

Design-hardening Phase 2 (F2, ``docs/contribute/plans/design-hardening-
from-defect-families.md``). Snapshots used to be constructed at about two
dozen sites -- each dump format, the DWARF-only and symbols-only fallbacks,
the header-only parse, BTF/CTF, kABI, the source-only path, several empty
stand-ins -- and the three finishing passes (declaration provenance,
dependency scoping, ownership) were each re-applied by hand wherever the
author remembered them. A route that forgot one produced a snapshot that
classified differently from the identical input on another route, which is
the F2 family: one semantic request, two answers.

Now:

* :func:`new_snapshot` constructs. Every production ``AbiSnapshot(...)``
  call outside the storage decoders goes through it; the ``repo_scan`` gate
  in ``tests/test_snapshot_factory_gate.py`` rejects any other.
* :func:`finish_snapshot` applies the finishing passes in their one fixed
  order -- provenance, then dependency scoping, then ownership -- each only
  when its inputs are given. Ownership reads origin, and scoping reads the
  header roots provenance resolved, so the order is not a style choice.
  :func:`new_snapshot` accepts the same :class:`SnapshotFinish`, so a
  producer that has its inputs at construction time finishes in one call.
* :func:`absent_baseline` is the stand-in for "no OLD side" (a
  ``--no-baseline`` audit, the first entry of a history): a snapshot that
  declares, exports and knows nothing. It is built here, never by an inner
  layer, which is why the post-processing pipeline receives it rather than
  making one.

Implementation of each pass stays with its owner
(:func:`abicheck.extract.declaration_provenance.apply_provenance`,
:func:`abicheck.dumper_scoping.resolve_dependency_scope`,
:func:`abicheck.workflows.ownership_request.classify_extracted`); this
module only decides that they run, and in what order. Their imports are
function-local so this module stays a leaf that every producer, including
``dumper.py``, can import without joining an import cycle.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..model import AbiSnapshot

if TYPE_CHECKING:
    from ..compile_context import CompileContext
    from ..model.ownership_rules import OwnershipRequest

__all__ = [
    "DependencyScopeInputs",
    "OwnershipInputs",
    "ProvenanceInputs",
    "SnapshotFinish",
    "absent_baseline",
    "finish_dependency_scope",
    "finish_ownership",
    "finish_provenance",
    "finish_snapshot",
    "new_snapshot",
]


@dataclass(frozen=True)
class ProvenanceInputs:
    """The public-header set declaration origin is classified against."""

    public_headers: Sequence[Path] | None = None
    public_header_dirs: Sequence[Path] | None = None
    include_search_dirs: Sequence[Path] | None = None
    #: The files the header parse started at (``included_header_ownership``).
    parsed_headers: Sequence[Path] | None = None


@dataclass(frozen=True)
class DependencyScopeInputs:
    """Whether toolchain/system declarations are kept, and the roots that
    mark the library's own headers (so an installed library under a
    system-like prefix is not mistaken for a dependency)."""

    include_dependencies: bool
    header_roots: Sequence[Path] | None = None


@dataclass(frozen=True)
class OwnershipInputs:
    """ADR-075 ownership classification inputs; ``request=None`` uses the
    enclosing run's project rules."""

    request: OwnershipRequest | None = None
    headers: Sequence[Path] | None = None
    public_header_dirs: Sequence[Path] | None = None


@dataclass(frozen=True)
class SnapshotFinish:
    """Which finishing passes a snapshot receives. ``None`` skips a pass."""

    provenance: ProvenanceInputs | None = None
    dependency_scope: DependencyScopeInputs | None = None
    ownership: OwnershipInputs | None = None


def finish_snapshot(snapshot: AbiSnapshot, finish: SnapshotFinish) -> AbiSnapshot:
    """Apply *finish*'s passes to *snapshot* in the canonical order.

    Returns the finished snapshot. Provenance and ownership stamp in place;
    dependency scoping may return a new object, so callers must use the
    return value.
    """
    if finish.provenance is not None:
        from ..extract.declaration_provenance import apply_provenance

        p = finish.provenance
        apply_provenance(
            snapshot,
            list(p.public_headers) if p.public_headers is not None else None,
            list(p.public_header_dirs) if p.public_header_dirs is not None else None,
            include_search_dirs=(
                list(p.include_search_dirs)
                if p.include_search_dirs is not None
                else None
            ),
            parsed_headers=p.parsed_headers,
        )
    if finish.dependency_scope is not None:
        from .dump.dependency_scope import resolve_dependency_scope

        d = finish.dependency_scope
        snapshot = resolve_dependency_scope(
            snapshot, d.include_dependencies, d.header_roots
        )
    if finish.ownership is not None:
        from .ownership_request import classify_extracted

        o = finish.ownership
        classify_extracted(snapshot, o.request, o.headers, o.public_header_dirs)
    return snapshot


def finish_provenance(
    snapshot: AbiSnapshot,
    public_headers: Sequence[Path] | None,
    public_header_dirs: Sequence[Path] | None,
    *,
    include_search_dirs: Sequence[Path] | None = None,
    parsed_headers: Sequence[Path] | None = None,
) -> AbiSnapshot:
    """:func:`finish_snapshot` with only the provenance pass -- the common case
    for a binary dump, whose scoping and ownership are applied later by the
    run-level wrappers."""
    return finish_snapshot(
        snapshot,
        SnapshotFinish(
            provenance=ProvenanceInputs(
                public_headers,
                public_header_dirs,
                include_search_dirs,
                parsed_headers,
            )
        ),
    )


def finish_scoped_dump(
    snapshot: AbiSnapshot,
    public_headers: list[Path] | None,
    public_header_dirs: list[Path] | None,
    *,
    include_search_dirs: list[Path] | None,
    read_dwarf: bool,
    debug_info_path: Path | None,
    headers: list[Path],
    extra_includes: list[Path],
    lang: str | None,
    suppressed: bool,
    gcc_path: str | None = None,
    gcc_prefix: str | None = None,
    gcc_options: str | None = None,
    gcc_option_tokens: tuple[str, ...] = (),
    sysroot: Path | None = None,
    nostdinc: bool = False,
) -> AbiSnapshot:
    """Finish a typed dump's snapshot with its public scope and header graph.

    Provenance tagging runs first, then the default header-only graph is
    attached with the dump's compile options, so the graph's header parse sees
    the same -D/-I/sysroot/nostdinc context as the snapshot's own parse.

    Explicit public headers still define the provenance boundary. Include-search
    directories fold into it only once a real public set has opted provenance
    in: a header-AST dump parses only declarations reachable by #include from its
    own -H roots, so a header under the same include root that the umbrella
    header pulled in is not a private implementation detail merely because it
    is not the literal -H file.

    The caller's extra include path is deliberately not folded in: it is the full
    compile include path, which also carries directories auto-derived only so an
    umbrella header's own relative #includes resolve (typically the umbrella's
    own directory). That directory can hold a genuinely private sibling header,
    so folding it in would defeat private-header scoping. A sibling that the
    umbrella does include is unplaced rather than private (ADR-024 D2,
    ``extract.included_header_ownership``). *include_search_dirs*
    carries only the directories a caller can attest as an explicit dependency
    search declaration (a literal -I/--include).

    Explicit is still not owned: provenance keeps only the roots the run's own
    declared public headers live under. An -I a library passes only so a
    dependency's #include resolves stays compile context; see
    ``extract.public_root_ownership``.
    """
    from .dump.default_header_graph import compile_context_from_options

    compile_ctx = compile_context_from_options(
        gcc_path=gcc_path,
        gcc_prefix=gcc_prefix,
        gcc_options=gcc_options,
        gcc_option_tokens=gcc_option_tokens,
        sysroot=sysroot,
        nostdinc=nostdinc,
    )
    return finish_binary_dump(
        snapshot,
        public_headers,
        public_header_dirs,
        include_search_dirs=include_search_dirs,
        read_dwarf=read_dwarf,
        debug_info_path=debug_info_path,
        graph_inputs=(headers, extra_includes, lang, suppressed, compile_ctx),
    )


def finish_binary_dump(
    snapshot: AbiSnapshot,
    public_headers: Sequence[Path] | None,
    public_header_dirs: Sequence[Path] | None,
    *,
    include_search_dirs: Sequence[Path] | None = None,
    read_dwarf: bool = True,
    debug_info_path: Path | None = None,
    graph_inputs: (
        tuple[list[Path], list[Path], str | None, bool]
        | tuple[list[Path], list[Path], str | None, bool, CompileContext | None]
        | None
    ) = None,
) -> AbiSnapshot:
    """``dumper.dump``'s shared tail for every binary format: record the
    image's own build mode (ELF ``DW_AT_producer``/``DW_AT_language``/
    ``.comment``, falling back to the detached *debug_info_path*; Mach-O
    dSYM/``__DWARF``; see :mod:`abicheck.extract.build_mode_capture`), then
    :func:`finish_provenance`, then the default header-only graph when
    *graph_inputs* is ``(headers, includes, lang, suppressed[, compile])``. The -H headers
    are the public surface for the graph when no narrower set is given, as the
    CLI's dump treats them."""
    from ..extract.build_mode_capture import capture_build_mode

    capture_build_mode(snapshot, read_dwarf=read_dwarf, debug_info_path=debug_info_path)
    snapshot = finish_provenance(
        snapshot,
        public_headers,
        public_header_dirs,
        include_search_dirs=include_search_dirs,
        parsed_headers=graph_inputs[0] if graph_inputs is not None else None,
    )
    if graph_inputs is None:
        return snapshot
    from .dump.default_header_graph import attach_typed_header_graph

    headers, includes, lang, suppressed, *rest = graph_inputs
    compile_ctx = rest[0] if rest else None
    return attach_typed_header_graph(
        snapshot,
        headers=headers,
        includes=includes,
        lang=lang,
        public_headers=public_headers,
        public_header_dirs=public_header_dirs,
        include_search_dirs=include_search_dirs,
        enabled=not suppressed,
        compile=compile_ctx,
    )


def finish_dependency_scope(
    snapshot: AbiSnapshot,
    include_dependencies: bool,
    header_roots: Sequence[Path] | None = None,
) -> AbiSnapshot:
    """:func:`finish_snapshot` with only the dependency-scoping pass."""
    return finish_snapshot(
        snapshot,
        SnapshotFinish(
            dependency_scope=DependencyScopeInputs(include_dependencies, header_roots)
        ),
    )


def finish_ownership(
    snapshot: AbiSnapshot,
    request: OwnershipRequest | None,
    headers: Sequence[Path] | None,
    public_header_dirs: Sequence[Path] | None,
) -> AbiSnapshot:
    """:func:`finish_snapshot` with only the ownership pass (ADR-075)."""
    return finish_snapshot(
        snapshot,
        SnapshotFinish(ownership=OwnershipInputs(request, headers, public_header_dirs)),
    )


def new_snapshot(
    *,
    library: str,
    version: str,
    finish: SnapshotFinish | None = None,
    **fields: Any,
) -> AbiSnapshot:
    """Construct an :class:`AbiSnapshot` from *fields* and, when *finish* is
    given, apply its passes. The only production constructor outside the
    storage decoders."""
    snapshot = AbiSnapshot(library=library, version=version, **fields)
    if finish is None:
        return snapshot
    return finish_snapshot(snapshot, finish)


def absent_baseline(library: str) -> AbiSnapshot:
    """The OLD-side stand-in for a run with no baseline.

    Declares, exports and knows nothing: a union with it is the other side,
    and a membership test against it answers "not there before". Never a
    copy of the candidate, which would answer "unchanged" about a history
    nobody observed.
    """
    return new_snapshot(library=library, version="")
