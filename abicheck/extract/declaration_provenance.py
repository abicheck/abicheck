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

"""Declaration provenance — classify where a declaration's header sits
relative to the user-provided public-header set (ADR-015, schema v6).

Source locations recorded by the DWARF/castxml parsers are frequently
absolute *build* paths (e.g. ``/build/src/foo/include/api.h``) that bear
no resemblance to the paths the user passes on the command line.  Matching
is therefore done on path *segments* (suffix / basename / directory
containment) rather than by resolving real paths, which would be brittle
when a snapshot is produced on a different machine than the public-header
set is described on.

Path *spellings* -- and the conservative canonical aliases that let a
symlinked ``-H`` root meet a parser-reported real path -- are owned by
``extract.path_aliases``; this module re-exports the few names its own
long-standing callers import from here (``_segments``,
``_absolutize_header_root``, ...) so no call site moves.

Classification is opt-in.  When the caller supplies no public-header set,
every declaration keeps :class:`~abicheck.model.ScopeOrigin.UNKNOWN` and
no existing behaviour changes (decision D4 of the provenance design).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import partial
from itertools import chain
from pathlib import Path
from typing import Any, cast

from ..model import AbiSnapshot, Fact, RecordType, ScopeOrigin
from ..model.castxml_source_contract import PATTERN_INVENTORY
from ..model.declaration_headers import declaring_header_set, has_attribution
from ..model.surface_facts import (
    SurfaceFactBearing,
    is_export_table_only_record,
    public_header_contract_fact,
)
from ..model.vocabulary import NON_PUBLIC_ORIGINS
from .installed_beside_public import withhold_system_origin
from .module_private_types import mark_module_private_types
from .path_aliases import (
    absolutize_header_root,
    dedup_segments,
    include_root_alias_segments,
    public_root_alias_segments,
    segments,
    source_header_alias_segments,
)
from .path_segments import _contiguous_subsequence, _suffix_match
from .public_header_identifiers import stamp_public_header_identifiers
from .public_root_ownership import compile_only_roots, retain_owning_roots
from .system_header_layout import (  # noqa: F401 -- _TARGET_TRIPLE_RE re-read by tests
    _TARGET_TRIPLE_RE,
    _cross_sysroot_includes,
    _looks_like_multiarch_component,
)
from .vendored_include_roots import with_vendored_roots

# Private spellings kept from before ``extract.path_aliases`` owned them, so
# no call site or test moves; new code imports from the owner.
_segments = segments
_dedup_segments = dedup_segments
_absolutize_header_root = absolutize_header_root

# Directory prefixes that mark a header as belonging to the toolchain or the
# operating system rather than the project under test.  Matched as path-segment
# subsequences so build prefixes (``/sysroot/usr/include/...``) still classify.
_SYSTEM_HEADER_DIRS: tuple[tuple[str, ...], ...] = (
    ("usr", "include"),
    ("usr", "local", "include"),
    ("usr", "lib"),
    ("usr", "lib64"),
    ("Library", "Developer"),  # macOS SDK / Xfwk headers
    ("Applications", "Xcode.app"),  # macOS Xcode toolchain
    ("Program Files",),  # Windows SDK / MSVC
    ("VC", "Tools"),  # MSVC toolchain layout
    ("Windows Kits",),  # Windows SDK
)

# Path segments that mark a header as living in a machine-generated tree.
_GENERATED_DIR_SEGMENTS: frozenset[str] = frozenset(
    {"generated", "_generated", ".generated", "gen", "autogen"}
)

# Basename patterns produced by common code generators (Qt moc/uic/rcc,
# protobuf, flatbuffers, gRPC). Matched case-sensitively on the file name.
_GENERATED_BASENAME = re.compile(
    r"""(?x)
    ^moc_.*\.(?:h|hpp|cpp|cc)$       # Qt meta-object compiler
    | ^ui_.*\.h$                     # Qt uic
    | ^qrc_.*\.(?:cpp|cc)$           # Qt rcc
    | .*\.pb\.(?:h|cc)$              # protobuf
    | .*\.pb\.h$                     # protobuf (header)
    | .*_generated\.h$               # flatbuffers
    | .*\.grpc\.pb\.(?:h|cc)$        # gRPC
    """
)

# A trailing ``:line`` or ``:line:col`` appended to a header path by the
# parsers (e.g. ``include/api.h:42`` or ``api.h:42:9``).
_LINE_COL_SUFFIX = re.compile(r":\d+(?::\d+)?$")


def header_from_location(source_location: str | None) -> str | None:
    """Strip a trailing ``:line`` / ``:line:col`` from a source location,
    yielding just the header path.  Returns ``None`` for a falsy input."""
    if not source_location:
        return None
    return _LINE_COL_SUFFIX.sub("", source_location) or None


def _matches_public(
    header_segs: tuple[str, ...],
    public_header_segs: list[tuple[str, ...]],
    public_dir_segs: list[tuple[str, ...]],
) -> bool:
    """Suffix/basename match against public headers, plus directory
    containment against public-header directories."""
    basename = header_segs[-1] if header_segs else ""
    for p in public_header_segs:
        # Path-suffix match (build-prefix tolerant) or basename fallback.
        # The basename fallback carries a small false-positive risk on
        # duplicate basenames across trees — an accepted trade-off (D3).
        if _suffix_match(p, header_segs):
            return True
        if basename and p and p[-1] == basename:
            return True
    return _matches_any_dir(header_segs, public_dir_segs)


def _matches_any_dir(
    header_segs: tuple[str, ...],
    dir_segs: list[tuple[str, ...]] | None,
) -> bool:
    """Whether one of *dir_segs* is among *header_segs*' parent directories.
    Shared by the public-dir test above and :func:`classify_origin`'s
    compile-only test, so both answer it one way."""
    parent_segs = header_segs[:-1]
    return any(_contiguous_subsequence(d, parent_segs) for d in (dir_segs or []))


#: A real GCC/Clang version directory: digits, optionally dotted (``14``,
#: ``14.3``, ``14.3.0``) -- never a bare word like ``v1``/``backend``.
_TOOLCHAIN_VERSION_RE = re.compile(r"^\d+(\.\d+){0,2}$")

#: Real GCC single-component target names -- embedded/bare-metal
#: architectures GCC ships with no vendor/OS/environment components at all
#: (e.g. ``lib/gcc/avr/12.2.0/include``, no hyphen anywhere), which
#: ``_TARGET_TRIPLE_RE`` alone rejects since it requires at least one
#: ``-``-joined pair (Codex review, round 7). Not exhaustive (GCC's own
#: target list keeps growing) -- deliberately enumerated rather than
#: accepting any bare word for this position, since round 3's own finding
#: was exactly an arbitrary single-word project directory (``backend``)
#: silently promoted to a toolchain path merely by sitting next to a
#: numeric-looking sibling directory; the version component's own strict
#: digits-only check (``_TOOLCHAIN_VERSION_RE``) is what keeps that case
#: rejected even with this widening.
_SINGLE_COMPONENT_GCC_TARGETS: frozenset[str] = frozenset(
    {
        "avr",
        "bfin",
        "bpf",
        "c6x",
        "cr16",
        "cris",
        "csky",
        "epiphany",
        "fr30",
        "frv",
        "ft32",
        "gcn",
        "h8300",
        "iq2000",
        "lm32",
        "m32c",
        "m32r",
        "m68k",
        "mcore",
        "mep",
        "microblaze",
        "mmix",
        "mn10300",
        "moxie",
        "msp430",
        "nds32",
        "nios2",
        "nvptx",
        "or1k",
        "pdp11",
        "picochip",
        "pru",
        "riscv32",
        "riscv64",
        "rl78",
        "rx",
        "s12z",
        "score",
        "sh",
        "spu",
        "tilegx",
        "tilepro",
        "v850",
        "vax",
        "visium",
        "xstormy16",
        "xtensa",
    }
)


def _looks_like_gcc_target(component: str) -> bool:
    """True when *component* is a real GCC target directory name -- either
    a full target triple (``_TARGET_TRIPLE_RE``) or one of the known
    single-component bare-metal target names (see that set's own
    docstring)."""
    return bool(_TARGET_TRIPLE_RE.match(component)) or (
        component.lower() in _SINGLE_COMPONENT_GCC_TARGETS
    )


def _prefix_then_optional_multiarch_cxx(
    prefix: tuple[str, ...], hay: tuple[str, ...]
) -> bool:
    """True when *prefix* (a system include root) appears contiguously in
    *hay*, immediately followed by either ``c++`` directly, or a validated
    multiarch/target-triple component then ``c++`` -- the Debian/Ubuntu
    multiarch libstdc++ layout (``/usr/include/x86_64-linux-gnu/c++/12/...``),
    where a real multiarch tuple sits between the system include root and
    the c++ tree (Codex review, round 5: the existing check required ``c++``
    immediately after the prefix with no room for this real, common layout,
    so a genuine libstdc++ header under it was never recognized as system --
    reachable via public-surface promotion the same way the earlier
    ``_is_bare_system_dir`` nested-toolchain-root fix closed for the
    non-multiarch case). The multiarch component is validated via
    :func:`_looks_like_multiarch_component` -- both target-triple-shaped
    AND naming a real OS/environment family, not merely wildcarded (round 6
    fix: a bare shape check alone accepted an ordinary two-word project
    directory installed directly under a system prefix).
    """
    n = len(prefix)
    if n == 0:
        return False
    m = len(hay)
    for i in range(m - n + 1):
        if hay[i : i + n] != prefix:
            continue
        j = i + n
        if j < m and hay[j] == "c++":
            return True
        if (
            j + 1 < m
            and _looks_like_multiarch_component(hay[j])
            and hay[j + 1] == "c++"
        ):
            return True
    return False


def _is_toolchain_compiler_include_dir(header_segs: tuple[str, ...]) -> bool:
    """True when *header_segs* sits inside a compiler's own private include
    tree, recognized *structurally* (with the toolchain's own version /
    target-triple path component treated as a wildcard) rather than by a
    fixed literal prefix.

    ``_SYSTEM_HEADER_DIRS`` only matches a handful of fixed, OS-rooted
    prefixes (``/usr/include``, an Xcode/MSVC SDK root, ...). A relocatable,
    non-OS-managed toolchain -- notably a conda-forge/pixi GCC, which is
    what this project's own GitHub Action installs -- puts its private
    headers under an arbitrary environment prefix instead, e.g.
    ``<prefix>/lib/gcc/x86_64-conda-linux-gnu/14.3.0/include/c++/...``, so no
    fixed prefix can ever match it. Confirmed against a real conda-forge/
    pixi install layout (a `func_removed` false positive was reported for
    libstdc++'s own ``_Iter_pred`` predicate helper via exactly this path).
    Recognizes, each with the triple/version component validated
    structurally (Codex review, round 3: an earlier revision wildcarded
    these two components unconditionally, so ``lib/gcc/backend/v1/include``
    -- neither ``backend`` nor ``v1`` a real triple/version -- matched too;
    ``_TARGET_TRIPLE_RE``/``_TOOLCHAIN_VERSION_RE`` require the shapes a
    real compiler install actually uses instead of accepting any two
    components):

    - ``lib/gcc/<triple>/<version>/include`` or ``.../include-fixed`` --
      GCC's own private (non-libstdc++) headers. conda-forge's own layout
      nests libstdc++'s ``c++`` tree directly under this same root (as in
      the confirmed real-world path above), so this one pattern already
      covers it -- no separate check is needed for that case.
    - ``lib/clang/<version>/include`` -- Clang's private builtin headers
      (``stddef.h``, the vector-intrinsic headers, ...).
    - ``share/castxml/clang/include`` -- the same, as castxml bundles them.

    Deliberately does NOT match a bare ``include/c++/<version>`` anywhere in
    the path with no anchor at all (Codex review): an earlier revision did,
    unconditionally, which matched an ordinary project path like
    ``/project/include/c++/api.h`` that has no toolchain prefix -- a real
    false-positive risk this function exists to avoid, not create. The
    traditional (non-conda-forge) Debian/Ubuntu-style split layout, where
    libstdc++ lives separately at ``/usr/include/c++/<version>/`` rather
    than nested under ``lib/gcc/``, IS still recognized, but only when
    anchored under one of ``_SYSTEM_HEADER_DIRS``'s own ``.../include``
    prefixes (``usr/include/c++/...``, ``usr/local/include/c++/...``) --
    unlike a bare ``include/c++`` with no system prefix at all, "system
    prefix immediately followed by c++" unambiguously means libstdc++, not
    a coincidentally-named project directory. This anchored form matters
    for more than :func:`_is_system_header` (which already independently
    classifies a *declaration* under this path as ``SYSTEM_HEADER`` via
    the plain ``usr/include`` prefix regardless): :func:`_is_bare_system_dir`
    also needs it, so an explicit ``-I /usr/include/c++/12`` given directly
    (not merely reached transitively) is not promoted to a *public*
    directory, which would let ``_matches_public``'s directory-containment
    check outrank the system-header classification for everything under it
    (Codex review, real finding).

    A caller matching against a raw compiler-reported path should prefer
    normalizing it first (segments here are matched as given, with no
    further ``..``-collapsing beyond what :func:`_segments` already does).
    """
    n = len(header_segs)
    if _contiguous_subsequence(("share", "castxml", "clang", "include"), header_segs):
        return True
    for i, seg in enumerate(header_segs):
        if seg != "lib":
            continue
        if (
            i + 4 < n
            and header_segs[i + 1] == "gcc"
            and _looks_like_gcc_target(header_segs[i + 2])
            and _TOOLCHAIN_VERSION_RE.match(header_segs[i + 3])
            and header_segs[i + 4] in ("include", "include-fixed")
        ):
            return True
        if (
            i + 3 < n
            and header_segs[i + 1] == "clang"
            and _TOOLCHAIN_VERSION_RE.match(header_segs[i + 2])
            and header_segs[i + 3] == "include"
        ):
            return True
    return any(
        _prefix_then_optional_multiarch_cxx(prefix, header_segs)
        for prefix in (*_SYSTEM_HEADER_DIRS, *_cross_sysroot_includes(header_segs))
        if prefix and prefix[-1] == "include"
    )


def _is_system_header(header_segs: tuple[str, ...]) -> bool:
    if _is_toolchain_compiler_include_dir(header_segs) or _cross_sysroot_includes(
        header_segs
    ):
        return True
    return any(_contiguous_subsequence(d, header_segs) for d in _SYSTEM_HEADER_DIRS)


def _is_bare_system_dir(dir_segs: tuple[str, ...]) -> bool:
    """True when *dir_segs* is nothing more than a known system-header
    prefix (``/usr/include``, an alternate-sysroot-prefixed one, ...) with
    no project-specific subdirectory appended after it.

    Unlike :func:`_is_system_header` (a *contiguous-subsequence* match,
    true for a system prefix appearing anywhere, including as a strict
    prefix of something longer like ``/usr/include/mylib``), this is a
    *suffix* match: only true when the system prefix is the last thing in
    the path, i.e. the directory itself IS the bare system dir. Used to
    tell apart a file root installed flat in a system prefix (``-H
    /usr/include/zlib.h``, parent ``/usr/include`` -- must not become a
    project directory) from one installed under its own subdirectory
    there (``-H /usr/include/mylib/api.h``, parent ``/usr/include/mylib``
    -- a legitimate project directory that happens to sit under a system
    prefix).

    Also true for any directory recognized by
    :func:`_is_toolchain_compiler_include_dir` (``lib/gcc/<triple>/
    <version>/include[-fixed]``, ``lib/clang/<version>/include``, and
    libstdc++'s ``c++`` tree nested under either), at *any* depth under that
    boundary -- not only when the boundary is the exact last segment.
    Deliberately NOT the same "only the bare boundary, not a subdirectory
    beneath it" rule the fixed-prefix case above uses: that rule exists
    because a real project can legitimately live one level under a generic
    system prefix (``/usr/include/mylib``), but nothing can legitimately
    live under a compiler's own private include tree -- ``bits/``,
    ``ext/``, ``backward/``, and every other subdirectory reachable from
    there are toolchain-owned too, never a project's. An explicit ``-I
    /usr/include/c++/12`` (or the conda-forge-nested equivalent) must
    therefore never be promoted to a public directory (Codex review: it
    previously reached only the exact-bare-boundary check above, which
    ``.../include/c++/12`` fails since ``c++/12`` is appended after the
    ``lib/gcc/.../include`` boundary -- letting the whole libstdc++ tree
    underneath be classified ``PUBLIC_HEADER``, since ``classify_origin``
    checks the public match before the system-header one).
    """
    if any(
        _suffix_match(d, dir_segs)
        for d in (*_SYSTEM_HEADER_DIRS, *_cross_sysroot_includes(dir_segs))
    ):
        return True
    return _is_toolchain_compiler_include_dir(dir_segs)


def _is_generated_header(header_segs: tuple[str, ...]) -> bool:
    if not header_segs:
        return False
    if any(seg in _GENERATED_DIR_SEGMENTS for seg in header_segs[:-1]):
        return True
    return bool(_GENERATED_BASENAME.match(header_segs[-1]))


def is_generated_header(source_header: str | None) -> bool:
    """Whether a header path looks machine-generated (``moc_*``, ``*.pb.h``,
    a ``generated/`` directory, …).

    Public wrapper around the segment-based heuristic. ``classify_origin``
    checks the public-header set *before* this heuristic, so a header that is
    both public and generated classifies as ``PUBLIC_HEADER``; callers that need
    to preserve the generated marker (ADR-030 ``generated_header_changed``) can
    consult this directly.
    """
    if not source_header:
        return False
    return _is_generated_header(_segments(source_header))


def is_system_header(source_header: str | None) -> bool:
    """Whether a header path looks like a toolchain/system header
    (``/usr/include``, MSVC ``VC/Tools``, the Xcode/macOS SDK, ...).

    Public wrapper around the segment-based heuristic, usable independent of
    a public-header set (unlike :func:`classify_origin`, which gates
    *all* classification, including this check, behind ``have_public_set`` —
    D4's "opt-in" only applies to the PUBLIC_HEADER/PRIVATE_HEADER split;
    "is this a system header at all" is a pure function of the path and
    needs no public-header input). Used by ``dumper_scoping.py`` to exclude
    dependency-header declarations from a dump by default, without
    requiring the caller to declare a public-header set at all.
    """
    if not source_header:
        return False
    return _is_system_header(_segments(source_header))


def classify_origin(
    source_header: str | None,
    public_header_segs: list[tuple[str, ...]],
    public_dir_segs: list[tuple[str, ...]],
    *,
    have_public_set: bool,
    export_only: bool = False,
    compile_only_dir_segs: list[tuple[str, ...]] | None = None,
) -> ScopeOrigin:
    """Classify a single declaration into a :class:`ScopeOrigin`.

    The ``*_segs`` arguments are pre-segmented public-header inputs (see
    :func:`build_public_set`).  When ``have_public_set`` is False the result
    is always ``UNKNOWN`` — provenance is opt-in.

    ``export_only`` marks a declaration that the binary exports but that has
    no header provenance (``Visibility.ELF_ONLY``); with a public set in play
    it classifies as ``EXPORT_ONLY`` rather than ``UNKNOWN``.

    ``compile_only_dir_segs`` are the ``-I`` roots this run searched but
    could not place as public (see ``extract.public_root_ownership.
    compile_only_roots``). A declaration found only under one of them is
    ``UNKNOWN`` rather than ``PRIVATE_HEADER``: the run has evidence the
    root was not *declared* public and no evidence it is *private*, and
    only the latter licenses dropping a finding. Omitted (the default)
    reproduces this function's pre-existing behaviour exactly.
    """
    if not have_public_set:
        return ScopeOrigin.UNKNOWN
    alias_segs = source_header_alias_segments(source_header) if source_header else ()
    if not alias_segs:
        return ScopeOrigin.EXPORT_ONLY if export_only else ScopeOrigin.UNKNOWN
    # The lexical spelling is always first (see source_header_alias_segments)
    # and stays the one the generated/system heuristics read, so neither
    # classification changes shape because a local symlink happens to exist.
    header_segs = alias_segs[0]
    # Ownership, by contrast, is alias-aware in *both* directions: a
    # declaration is public when any valid spelling of its own path matches
    # any valid spelling of a declared public root.
    if any(
        _matches_public(segs, public_header_segs, public_dir_segs)
        for segs in alias_segs
    ):
        return ScopeOrigin.PUBLIC_HEADER
    if _is_generated_header(header_segs):
        return ScopeOrigin.GENERATED
    if _is_system_header(header_segs):
        return ScopeOrigin.SYSTEM_HEADER
    if any(_matches_any_dir(segs, compile_only_dir_segs) for segs in alias_segs):
        # Reached only through a ``-I`` root this run could not place as
        # public (``extract.public_root_ownership.compile_only_roots``).
        # That is an absence of evidence, not evidence of privacy, so it
        # must not become the confident ``PRIVATE_HEADER`` that
        # public-surface scoping drops findings on.
        return ScopeOrigin.UNKNOWN
    return ScopeOrigin.PRIVATE_HEADER


def build_public_set(
    public_headers: list[Path] | list[str] | None,
    public_header_dirs: list[Path] | list[str] | None,
) -> tuple[list[tuple[str, ...]], list[tuple[str, ...]], bool]:
    """Pre-segment the public-header inputs once for reuse across decls.

    Returns ``(public_header_segs, public_dir_segs, have_public_set)``.

    Each input contributes *every* spelling it may legitimately be matched
    under (:func:`public_root_alias_segments`): always its own lexical
    segments, plus a canonical (symlink-resolved) alias when one is safely
    obtainable on this machine. A declared root is therefore matchable
    through whichever spelling the parser happened to record, which is what
    makes ``-H /localdisk/.../inc`` and a castxml source location under
    ``/mnt/cached_oses/.../inc`` name the same tree. Aliases are runtime
    matching aids only -- nothing here is persisted or fed into a
    configuration digest.
    """
    headers = _dedup_segments(
        [seg for h in (public_headers or []) for seg in public_root_alias_segments(h)]
    )
    dirs = _dedup_segments(
        [
            seg
            for d in (public_header_dirs or [])
            for seg in public_root_alias_segments(d)
        ]
    )
    return headers, dirs, bool(headers or dirs)


def _segmented_include_roots(
    include_search_dirs: list[Path] | list[str] | None,
) -> list[tuple[str, ...]]:
    """*include_search_dirs* as segments, minus bare system-header roots.

    Resolved first, for the reason :func:`_absolutize_header_root` gives,
    and alias-expanded via :func:`include_root_alias_segments` so a
    symlinked search root and its real path are one root. A stray ``-I
    /usr/include`` is dropped here, so it is neither an ownership root nor a
    compile-only one -- and it is dropped when *any* of its spellings is a
    bare system prefix, so the protection cannot be walked around by
    pointing a symlink at one.
    """
    kept: list[tuple[str, ...]] = []
    for d in include_search_dirs or []:
        aliases = include_root_alias_segments(d)
        if not aliases or any(_is_bare_system_dir(a) for a in aliases):
            continue
        kept.extend(aliases)
    return _dedup_segments(kept)


def split_include_roots(
    header_segs: list[tuple[str, ...]],
    dir_segs: list[tuple[str, ...]],
    include_search_dirs: list[Path] | list[str] | None,
) -> tuple[list[tuple[str, ...]], list[tuple[str, ...]]]:
    """Split a run's ``-I`` roots into ``(public_dirs, compile_only_dirs)``.

    ``public_dirs`` is *dir_segs* plus every root that roots this run's own
    declared public surface; ``compile_only_dirs`` is every other root. One
    function, because the two are one decision over one segmented input --
    computing them separately segmented the same paths twice and let the
    halves drift.

    Shared rather than mirrored: :func:`apply_provenance` and
    ``buildsource.header_graph``'s header-level node classification must
    reach the same answer, or a transitively-included header classifies one
    way for its declarations and the other way for its own node. A bare
    system prefix is dropped from both halves; the ownership rule itself,
    and why both halves have to exist, live in
    ``extract.public_root_ownership``.

    An empty declared set is the "classification was never opted in" case
    (:func:`build_public_set`'s third return value is exactly
    ``bool(headers or dirs)``), answered here rather than by a parameter
    each caller re-passes: an ``-I`` root can never turn origin
    classification on by itself.
    """
    declared = [*header_segs, *dir_segs]
    if not include_search_dirs or not declared:
        return dir_segs, []
    roots = _segmented_include_roots(include_search_dirs)
    return (
        [*dir_segs, *retain_owning_roots(roots, declared)],
        compile_only_roots(roots, declared),
    )


def apply_provenance(
    snapshot: AbiSnapshot,
    public_headers: list[Path] | list[str] | None = None,
    public_header_dirs: list[Path] | list[str] | None = None,
    *,
    include_search_dirs: list[Path] | list[str] | None = None,
) -> AbiSnapshot:
    """Populate ``source_header`` and ``origin`` on every declaration in
    *snapshot*, in place, and return it.

    ``source_header`` is always derived from the existing ``source_location``
    (cheap, additive metadata).  ``origin`` is only classified when a
    public-header set is supplied; otherwise it stays ``UNKNOWN`` so default
    invocations are unaffected (decision D4). Native CastXML patterns already
    passed the extractor's public-header filter.

    ``include_search_dirs`` -- the ``-I`` roots a header-AST dump was given
    -- are split in two (``extract.public_root_ownership``, which carries
    the full reasoning). Roots that root this run's own declared public
    surface are folded into the public-directory set, which is what stops
    every transitively-``#include``d header classifying private. Roots that
    do not are carried as compile-only, so a declaration found under one
    lands on ``UNKNOWN`` -- not ``PUBLIC_HEADER``, which would make a
    dependency's declarations this library's export obligations, and not
    ``PRIVATE_HEADER``, which would let scoping drop a real finding about a
    library whose public headers are split across roots.
    """
    header_segs, dir_segs, have_set = build_public_set(
        public_headers, public_header_dirs
    )
    dir_segs, compile_only = split_include_roots(
        header_segs,
        dir_segs,
        with_vendored_roots(include_search_dirs, public_headers, public_header_dirs),
    )
    # Reuse a header's classification across all its declarations.
    origin_cache: dict[tuple[str | None, bool], ScopeOrigin] = {}
    # Use the same scope inputs for every declaration kind.
    tag = partial(
        tag_provenance,
        header_segs=header_segs,
        dir_segs=dir_segs,
        have_set=have_set,
        origin_cache=origin_cache,
        compile_only_dir_segs=compile_only,
    )
    decls = snapshot.declarations
    from_public_patterns = (snapshot.castxml_source_contracts or {}).get(
        PATTERN_INVENTORY
    ) == "1"
    for decl in chain(decls.functions, decls.variables, decls.types, decls.enums):
        tag(decl)
        if from_public_patterns and not have_set and isinstance(decl, RecordType):
            if decl.is_template_pattern:
                decl.origin = ScopeOrigin.PUBLIC_HEADER
    mark_module_private_types(snapshot)
    if have_set:
        classify = partial(
            classify_origin,
            public_header_segs=header_segs,
            public_dir_segs=dir_segs,
            have_public_set=True,
            compile_only_dir_segs=compile_only,
        )
        origin_of = withhold_system_origin(snapshot, classify, header_segs)
        typedef_origins = _typedef_origins(decls, origin_of)
        if typedef_origins is not None:
            snapshot.typedef_origins = typedef_origins
    if have_set:  # ADR-063 2026-10-01: raw-text index, every #if branch
        stamp_public_header_identifiers(snapshot, public_headers, public_header_dirs)
    return snapshot


def _typedef_origins(
    decls: Any, classify: Callable[[str | None], ScopeOrigin]
) -> dict[str, ScopeOrigin] | None:
    """Each typedef key's origin from its producer-recorded declaring headers
    (``model.declaration_headers``), or ``None`` when neither typedef map
    carries attribution (a DWARF producer, a loaded snapshot): unknown, never
    private. A key seen in several headers is public when any of them is,
    unknown when any is unknown/unrecorded, and non-public only when all are."""
    maps = (decls.typedefs, decls.typedefs_qualified)
    if not any(has_attribution(m) for m in maps):
        return None
    # One observation set per key across *both* maps: a key's spelling in
    # one map can be attributed while the other's is not, and the verdict
    # must weigh every observation, not whichever map is read last.
    seen: dict[str, set[ScopeOrigin]] = {}
    for mapping in maps:
        for key in mapping:
            found = {classify(h) for h in declaring_header_set(mapping, key)}
            # No recorded declaring header is an unknown observation.
            seen.setdefault(key, set()).update(found or {ScopeOrigin.UNKNOWN})
    out: dict[str, ScopeOrigin] = {}
    for key, found in seen.items():
        if ScopeOrigin.PUBLIC_HEADER in found:
            out[key] = ScopeOrigin.PUBLIC_HEADER
        elif found <= NON_PUBLIC_ORIGINS:
            out[key] = (
                ScopeOrigin.PRIVATE_HEADER
                if ScopeOrigin.PRIVATE_HEADER in found
                else min(found)
            )
    return out


def tag_provenance(
    decl: object,
    header_segs: list[tuple[str, ...]],
    dir_segs: list[tuple[str, ...]],
    have_set: bool,
    *,
    origin_cache: dict[tuple[str | None, bool], ScopeOrigin] | None = None,
    compile_only_dir_segs: list[tuple[str, ...]] | None = None,
) -> None:
    """Populate ``source_header`` and ``origin`` on a single declaration in place.

    Factored out of :func:`apply_provenance` so other producers of model objects
    that bypass the snapshot path — notably the ADR-030 source ABI extractor,
    which parses headers directly — can classify origin against the same public
    set instead of leaving every declaration ``UNKNOWN``. ``header_segs`` /
    ``dir_segs`` come from :func:`build_public_set`.

    ``origin_cache``, when supplied by the caller, memoizes ``classify_origin``
    results by ``(source_header, export_only)`` across the whole batch of
    declarations sharing one ``header_segs``/``dir_segs``/``have_set`` — safe
    because those three inputs are fixed per caller and the classification is a
    pure function of them plus the declaration's own header/export-only pair.
    Omitted (the default) reproduces the previous uncached, per-call behaviour.
    It stays sound with ``compile_only_dir_segs`` for the same reason it is
    sound with ``dir_segs``: both are fixed for the whole batch.

    ``compile_only_dir_segs`` is forwarded to :func:`classify_origin` -- see
    there for why a declined ``-I`` root yields ``UNKNOWN`` and not
    ``PRIVATE_HEADER``.
    """
    loc = getattr(decl, "source_location", None)
    sh = header_from_location(loc)
    # ScopeOrigin.EXPORT_ONLY asks which *producer* built this record, not
    # what was observed about the entity -- see is_export_table_only_record's
    # own docstring for why the three split facts cannot answer that.
    export_only = is_export_table_only_record(cast("SurfaceFactBearing", decl))
    decl.source_header = sh  # type: ignore[attr-defined]
    # ADR-063 Phase 5: this function sets source_header via plain
    # post-construction attribute assignment, which never re-runs
    # __post_init__'s Fact[T] bridge (model/fact.py's own documented trap —
    # see bridge_legacy_and_fact's docstring) -- so for any decl type whose
    # source_header has already been converted (RecordType, as of this
    # phase's second batch), the sibling must be kept in sync here
    # explicitly, the same way resolve_vptr_offset_bits() does for a
    # post-construction vptr resolution. hasattr-gated (not a hardcoded
    # owner list) since this function runs generically across all four
    # declaration types and only some carry the sibling today.
    #
    # sh is None precisely when header_from_location(loc) could not derive
    # a header spelling -- source_header's own field-level convention
    # (matching every other case-(b) field this phase converted) treats a
    # None legacy value as "not captured", not a confirmed-empty
    # determination, so this mirrors bridge_legacy_and_fact's own not_
    # collected()-on-None branch rather than always claiming present()
    # (Codex review: a blanket Fact.present(None) here would misreport
    # every declaration with no location info as a confirmed "no header").
    if hasattr(decl, "source_header_fact"):
        decl.source_header_fact = (  # type: ignore[attr-defined]
            Fact.present(sh) if sh is not None else Fact.not_collected()
        )
    if origin_cache is None:
        origin = classify_origin(
            sh,
            header_segs,
            dir_segs,
            have_public_set=have_set,
            export_only=export_only,
            compile_only_dir_segs=compile_only_dir_segs,
        )
    else:
        cache_key = (sh, export_only)
        cached = origin_cache.get(cache_key)
        if cached is None:
            cached = classify_origin(
                sh,
                header_segs,
                dir_segs,
                have_public_set=have_set,
                export_only=export_only,
                compile_only_dir_segs=compile_only_dir_segs,
            )
            origin_cache[cache_key] = cached
        origin = cached
    decl.origin = origin  # type: ignore[attr-defined]
    # The scope half of the three surface facts (model/surface_facts.py):
    # this is the one pass that knows the run's real scope selection, and it
    # only ever adds a positive -- see that function.
    if hasattr(decl, "in_public_contract_fact"):
        contract = public_header_contract_fact(cast("SurfaceFactBearing", decl), origin)
        if contract is not None:
            decl.in_public_contract_fact = contract  # type: ignore[attr-defined]
