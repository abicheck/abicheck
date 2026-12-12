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

"""Release *input resolution*: two release operands -> two per-library maps.

ADR-061 gap D, the "Remaining scope" note
``frontends/cli/release_compare_request.py`` used to carry: package/debug-
package/devel-package extraction, library discovery, stored-
``ProjectSnapshot`` variant materialization, ``--dso-only`` classification,
per-side header/include resolution and key matching. Every one of those
functions was ``frontends``/flat-``cli_*``-classified, and several raised
``click.UsageError``/``click.ClickException`` from inside the resolution
itself -- so the release fan-out's pre-execution half was reachable only
from a Click command, and a Python caller with no Click context received an
undocumented exception type. That is what kept
:func:`~abicheck.workflows.release_request.resolve_release_compare_plan` off
``abicheck.service``: the ``engine-cli-boundary`` gate forbids an engine
module from importing a ``cli_*`` sibling.

This module is those functions, moved, with every Click raise replaced by a
typed :class:`~abicheck.errors.ReleaseOperandContentError`/
:class:`~abicheck.errors.ReleaseOperandUsageError` -- the split preserves
the two exit codes the ``click`` types it replaced already produced (``1``
for a fact about the operand's content, ``64`` for a fact about what the
caller asked for) -- or, where one already
existed, by letting the engine's own typed error propagate -- a
:class:`~abicheck.errors.AmbiguousLibraryMatchError` from
``workflows.extraction.build_match_map``, a
:class:`~abicheck.errors.AmbiguousVariantSelectionError` from
``workflows.release_package``). Translating a typed error to a Click one is
the CLI boundary's job and stays there
(``frontends/cli/release_compare_request.py``).

Behaviour is unchanged: the messages are the same strings, and the CLI
still exits 64 with the same text for every input that produced that before
-- ``tests/test_release_request_parity.py`` states that as an equality
between a real CLI invocation and a direct
:func:`abicheck.service.resolve_release_compare` call rather than as a
claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast

from ..errors import ReleaseOperandContentError, ReleaseOperandUsageError
from ..extract.archive_integrity import (
    CorruptPackageArchiveError,
    require_readable_archive,
)
from ..extract.tar_layout import find_tar_include_root
from ..model.sided_inputs import compose_sided_paths

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from ..environment_matrix import EnvironmentMatrix
    from ..model.package_inventory import PackageInventory
    from .extraction import PackageExtractor

__all__ = [
    "ReleaseSide",
    "collect_release_inputs",
    "debian_symbols_warning",
    "discover_files",
    "discover_include_roots",
    "extract_if_package",
    "match_release_keys",
    "prepare_release_inputs",
    "release_side_headers",
    "resolve_release_package_side",
    "resolve_release_side",
    "wheel_release_env_matrix",
]


def collect_release_inputs(path: Path) -> list[Path]:
    """Collect compare-able inputs from a file or directory."""
    from .extraction import is_supported_compare_input

    if path.is_file():
        return [path]
    if not path.is_dir():
        raise ReleaseOperandContentError(
            f"Input path is neither file nor directory: {path}"
        )
    files = [p for p in sorted(path.rglob("*")) if is_supported_compare_input(p)]
    if not files:
        raise ReleaseOperandContentError(
            f"No supported ABI inputs found in directory: {path}"
        )
    return files


def resolve_release_package_side(
    side_dir: Path,
    variant_id: str | None,
    make_temp_dir: Callable[[str], Path],
    *,
    side: str,
) -> dict[str, Path] | None:
    """``None`` when *side_dir* is not a stored `ProjectSnapshot` package
    directory -- the caller falls back to its existing live-discovery path
    unchanged. Otherwise, *side_dir* is unpacked via
    `workflows.release_package.resolve_release_package_map` into
    the same canonical-key -> `Path` shape `binary_utils.build_match_map` builds from a
    live directory of `.so` files (ADR-062 A1.7), so `_match_release_keys`'s
    own ``set(old_map) & set(new_map)`` matches a stored-side library
    against a live-side or another stored-side one by the identical key.

    *side* is ``"old"`` or ``"new"`` -- the `--variant` prefix naming *this*
    operand. It is used only to render an ambiguous-variant error's
    remediation example, which is why it lives here and not in the engine:
    see :class:`~abicheck.errors.AmbiguousVariantSelectionError`.
    """
    if not side_dir.is_dir():
        return None
    from .release_package import resolve_release_package_map
    from .storage import is_project_snapshot_package_dir

    if not is_project_snapshot_package_dir(side_dir):
        return None
    from ..errors import AmbiguousVariantSelectionError, SnapshotError

    dest_root = make_temp_dir("abicheck_relpkg_")
    try:
        resolved: dict[str, Path] = resolve_release_package_map(
            side_dir, variant_id=variant_id, dest_root=dest_root
        )
        return resolved
    except AmbiguousVariantSelectionError as exc:
        # `resolve_release_package_map` states the fact and carries the ids
        # but names no flag, because it does not know *which side* this
        # package is -- and a bare `--variant ID` would apply to both sides,
        # so it is not safe advice when only one side is ambiguous (Codex
        # review, PR #1184, second round). This function does know: `side` is
        # its whole reason for taking that parameter. Append the side-correct
        # example, and only when there is a real id to name: a package
        # declaring zero variants has nothing to select. (This rendering used
        # to live in the CLI layer for the same "only there is the side
        # known" reason; carrying `side` here is what let it move with the
        # resolution.)
        example = (
            f" (e.g. --variant {side}={exc.variant_ids[0]})" if exc.variant_ids else ""
        )
        raise ReleaseOperandUsageError(f"{exc}{example}") from exc
    except (KeyError, ValueError, OSError, SnapshotError) as exc:
        # Ambiguous variant, a same-key collision (ValueError), a missing/
        # unreadable ref (OSError), an object absent from objects/ entirely
        # (KeyError, DirectoryObjectStore.get's own error on a truncated
        # package; CodeRabbit review), or a corrupt document (SnapshotError)
        # are all usage errors, translated like `build_match_map`'s own
        # `AmbiguousLibraryMatchError` (Codex review).
        raise ReleaseOperandUsageError(str(exc)) from exc


def extract_if_package(
    input_path: Path,
    debug_pkg: Path | None,
    devel_pkg: Path | None,
    make_temp_dir: Callable[[str], Path],
    is_package: Callable[[Path], bool],
    detect_extractor: Callable[[Path], PackageExtractor | None],
) -> tuple[Path, Path | None, Path | None, Path | None, bool]:
    """Extract package to tempdir if needed, return
    (lib_dir, debug_dir, header_dir, symbols_file, container_complete).

    *container_complete* (ADR-065 S3) is the primary operand's own
    :attr:`~abicheck.extract.packages.ExtractResult.container_complete`: ``True`` when
    *input_path* was a package archive this extractor unpacked in full, so a
    component absent from *lib_dir* is genuinely absent; ``False`` for a
    directory operand, which proves nothing (D2). *debug_pkg*/*devel_pkg*
    never affect it -- they carry debug info and headers, not components.

    When *input_path* is a plain directory (not a package archive), it is used
    as-is for lib_dir.  Side packages (*debug_pkg*, *devel_pkg*) are still
    extracted in that case so that standalone debug/devel packages paired with
    an already-extracted directory are not silently ignored.

    *symbols_file* (CLI-audit P2) is the Debian dpkg-gensymbols(1) contract
    file from *input_path*'s own control.tar.* when it is a .deb -- ``None``
    for every other package format and for a .deb that ships none. Only the
    primary package is consulted, not *debug_pkg*/*devel_pkg*: a `-dbg`/`-dev`
    companion package does not carry the library's own symbols contract.
    """
    # Default: treat input_path as an already-extracted library directory.
    lib_dir: Path = input_path
    debug_dir: Path | None = None
    header_dir: Path | None = None
    symbols_file: Path | None = None
    container_complete = False

    if is_package(input_path):
        extractor = detect_extractor(input_path)
        if extractor is None:
            _raise_declined(input_path, "package")
        target = make_temp_dir("abicheck_pkg_")
        result = extractor.extract(input_path, target)
        lib_dir = result.lib_dir
        debug_dir = result.debug_dir
        header_dir = result.header_dir
        symbols_file = result.symbols_file
        container_complete = result.container_complete
    else:
        # Content detection declined it; a zip/tar-shaped file here is corrupt,
        # not a plain directory operand. A readable archive never reaches this.
        _raise_if_corrupt(input_path)

    if debug_pkg is not None:
        dbg_ext = detect_extractor(debug_pkg)
        if dbg_ext is None:
            _raise_declined(debug_pkg, "debug package")
        dbg_target = make_temp_dir("abicheck_dbg_")
        dbg_result = dbg_ext.extract(debug_pkg, dbg_target)
        debug_dir = dbg_result.debug_dir or dbg_result.lib_dir

    if devel_pkg is not None:
        dev_ext = detect_extractor(devel_pkg)
        if dev_ext is None:
            _raise_declined(devel_pkg, "devel package")
        dev_target = make_temp_dir("abicheck_dev_")
        dev_result = dev_ext.extract(devel_pkg, dev_target)
        header_dir = dev_result.header_dir or dev_result.lib_dir

    return lib_dir, debug_dir, header_dir, symbols_file, container_complete


def _raise_if_corrupt(path: Path) -> None:
    """Raise ``ReleaseOperandContentError`` naming *path* as corrupt when it
    is zip/tar-shaped but unreadable. Called only after every extractor
    declined the content, so a readable archive under any name is never
    reported corrupt."""
    try:
        require_readable_archive(path)
    except CorruptPackageArchiveError as exc:
        raise ReleaseOperandContentError(str(exc)) from exc


def _raise_declined(path: Path, what: str) -> NoReturn:
    """No extractor accepted *path*: corrupt if it is an unreadable archive,
    otherwise an unrecognized *what* format."""
    _raise_if_corrupt(path)
    raise ReleaseOperandContentError(f"Unrecognized {what} format: {path}")


def debian_symbols_warning(
    old_symbols_file: Path | None,
    new_symbols_file: Path | None,
) -> str | None:
    """Compare two .deb packages' dpkg-gensymbols(1) contracts, if both sides
    have one (CLI-audit P2: "Debian .symbols not integrated" -- extraction
    alone does not make the contract participate in a package compare).

    Returns a formatted diff report to fold into the release warnings list
    when the contracts disagree, else ``None`` -- purely additive/informational
    (never gates the compare's verdict/exit code): the binary ABI diff
    already gates BREAKING/API_BREAK; a symbols-contract mismatch by itself
    only means the *packaging* metadata (minimum versions, listed symbols)
    has drifted from what the binary actually exports, which is useful
    context but not on its own proof of an ABI break (ADR-028 D3's "evidence
    may add context, never silently delete/invent a break" principle,
    applied here to a cross-source packaging check the same way
    cross_source_checks.py's D4 checks apply it to build/source evidence).
    """
    if old_symbols_file is None or new_symbols_file is None:
        return None
    from ..debian_symbols import (
        diff_symbols_files,
        format_diff_report,
        load_symbols_file,
    )

    try:
        old_symbols = load_symbols_file(old_symbols_file)
        new_symbols = load_symbols_file(new_symbols_file)
    except (OSError, ValueError) as exc:
        return f"Debian symbols file could not be parsed: {exc}"
    diff = diff_symbols_files(old_symbols, new_symbols)
    if not (diff.removed or diff.added or diff.version_changed):
        return None
    return "Debian symbols contract changed:\n" + format_diff_report(diff)


def release_side_headers(
    headers: Iterable[Path],
    side_headers_only: Iterable[Path],
    header_dir: Path | None,
) -> list[Path]:
    """Resolve one side's headers for a release comparison.

    ``--header old=`` *adds to* the both-sides ``--header`` rather than
    replacing it (:mod:`abicheck.model.sided_inputs`), so a shared header
    root survives a per-side one.

    An extracted devel-package header directory is still a *replacement*
    for the uniform value on that side, and deliberately so: it is not
    another root the caller asked to search, it is the side's whole header
    tree, discovered from the package this run unpacked. It composes with
    that side's own explicit ``--header old=`` entries the same additive
    way everything else does.
    """
    if header_dir:
        return compose_sided_paths([header_dir], side_headers_only)
    return compose_sided_paths(headers, side_headers_only)


def discover_include_roots(header_dir: Path | None) -> list[Path]:
    """Return common include roots from an extracted devel/header package."""
    if header_dir is None:
        return []
    candidates = [
        header_dir,
        find_tar_include_root(header_dir) or header_dir,
        header_dir / "usr" / "include",
        header_dir / "usr" / "local" / "include",
    ]
    usr_include = header_dir / "usr" / "include"
    if usr_include.is_dir():
        candidates.extend(p for p in usr_include.iterdir() if p.is_dir())
    seen: set[Path] = set()
    roots: list[Path] = []
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        roots.append(candidate)
    return roots


def match_release_keys(
    old_dir: Path,
    new_dir: Path,
    old_map: dict[str, Path],
    new_map: dict[str, Path],
    old_files: list[Path],
    new_files: list[Path],
    is_package: Callable[[Path], bool],
) -> tuple[list[str], dict[str, Path], dict[str, Path]]:
    """Match library keys between old and new, handling direct file pairs.

    ADR-065 S4 deleted this function's old-minus-new / new-minus-old return
    values. Pairing is all this may answer: *which* members have a
    counterpart. What an unpaired member *means* -- unmatched, expected but
    not produced, out of scope, or (only against a proven-complete inventory)
    removed or added -- is decided exclusively by
    :func:`~abicheck.workflows.release_scope.build_release_scope_record`, and
    every consumer reads that record. A second, evidence-free set difference
    here is how a name miss, a SONAME bump, a partial build and a genuine
    deletion became one state (D2, the deletion gate)."""
    direct_file_pair = (
        old_dir.is_file()
        and new_dir.is_file()
        and not is_package(old_dir)
        and not is_package(new_dir)
    )
    if direct_file_pair:
        return (
            ["__direct_pair__"],
            {"__direct_pair__": old_files[0]},
            {"__direct_pair__": new_files[0]},
        )

    # A member the file name could not pair is paired by the library it
    # records (release_member_pairing): a stored `libfoo.json` with the live
    # `libfoo.so.1` it was dumped from.
    from .release_member_pairing import pair_path_maps_by_identity

    new_map = pair_path_maps_by_identity(old_map, new_map)
    return sorted(set(old_map) & set(new_map)), old_map, new_map


def discover_files(
    input_dir: Path,
    lib_dir: Path,
    include_private: bool,
    discover_shared_libraries: Callable[..., list[Path]],
    is_package: Callable[[Path], bool],
) -> list[Path]:
    """Discover library files from a directory or extracted package."""
    if is_package(input_dir):
        files = discover_shared_libraries(lib_dir, include_private=include_private)
        if not files:
            files = collect_release_inputs(lib_dir)
    else:
        files = collect_release_inputs(lib_dir)
    return files


def discover_live_member_libraries(
    operand: Path, *, include_private: bool, packaged: bool = False
) -> list[Path]:
    """The members a live operand of a stored-baseline compare holds.

    The same set the live release fan-out discovers from the same operand
    (:func:`resolve_release_side` via :func:`discover_files`), so a stored
    OLD side pairs against exactly the NEW members a live OLD side would. A
    single file is itself. A plain directory gets every supported compare
    input (:func:`collect_release_inputs`): native ELF, PE and Mach-O
    libraries, and stored per-library snapshots. A directory extracted from
    a package (*packaged*) gets the package's shared-library walk, falling
    back to the same collection. Members key by
    ``binary_utils.build_match_map``'s canonical name on both routes.

    This once ran its own native-only walk, so a NEW directory of stored
    snapshots (``libcore.so.1`` holding a dumped snapshot) yielded no member
    at all, and ``compare OLD.bundle-facts.json NEW_DIR`` compared nothing
    (exit 1) where ``compare OLD_DIR NEW_DIR`` paired every library. An
    operand holding nothing to compare is an empty member list here: the
    scope record then reports the zero-comparison run, as live/live does.
    """
    from ..extract.packages import discover_shared_libraries

    if not operand.is_dir():
        return [operand]
    try:
        files = discover_files(
            operand,
            operand,
            include_private,
            discover_shared_libraries,
            lambda _path: packaged,
        )
    except ReleaseOperandContentError:
        return []
    return sorted(files, key=lambda p: p.name)


@dataclass(frozen=True)
class ReleaseSide:
    """One release operand, resolved on its own (ADR-065 S3, one-comparison-
    product F-23).

    Everything :func:`prepare_release_inputs` used to compute for OLD and
    NEW by hand, inline and twice: the stored-package map or the live
    extraction/discovery, ``--dso-only`` classification, the side's headers
    and include roots, and its declared component inventory. A two-sided
    release resolves two of these and *pairs* them; ``compare --no-baseline
    DIR`` resolves one and audits each member -- one acquisition model, any
    cardinality, so the two paths cannot discover a different member set
    from the same operand.

    ``stored`` is ``True`` for a stored ``ProjectSnapshot`` package operand
    (whose own ``inventory_complete`` assertion governs completeness, which
    is why ``inventory`` is then ``None``). ``match_warnings`` are
    ``build_match_map``'s own, unprefixed; ``symbols_conflicts`` are this
    side's Debian ``.symbols``-vs-binary lines, already prefixed with
    *side*, so a two-sided caller composes them in its established order.
    """

    side: str
    stored: bool
    members: dict[str, Path]
    files: list[Path]
    lib_dir: Path
    debug_dir: Path | None
    header_dir: Path | None
    symbols_file: Path | None
    headers: list[Path]
    includes: list[Path]
    unclassified: dict[str, str] = field(default_factory=dict)
    inventory: PackageInventory | None = None
    match_warnings: list[str] = field(default_factory=list)
    symbols_conflicts: list[str] = field(default_factory=list)


def resolve_release_side(
    side_dir: Path,
    *,
    side: str,
    debug_pkg: Path | None,
    devel_pkg: Path | None,
    include_private_dso: bool,
    dso_only: bool,
    headers: tuple[Path, ...],
    side_headers_only: tuple[Path, ...],
    includes: tuple[Path, ...],
    side_includes_only: tuple[Path, ...],
    config_includes: tuple[Path, ...],
    extract_if_package: Callable[
        [Path, Path | None, Path | None],
        tuple[Path, Path | None, Path | None, Path | None, bool],
    ],
    discover_shared_libraries: Callable[..., list[Path]],
    is_package: Callable[[Path], bool],
    is_elf_shared_object: Callable[[Path], bool],
    variant: str | None = None,
    make_temp_dir: Callable[[str], Path] | None = None,
) -> ReleaseSide:
    """Resolve one release operand into a :class:`ReleaseSide`.

    *side* is ``"old"`` or ``"new"``: it names the ``--variant`` prefix an
    ambiguous stored package's error should suggest, and prefixes this
    side's Debian symbols-contract lines. The rules are exactly the ones
    :func:`prepare_release_inputs` applied per side before it called this
    twice -- see that function for the two-sided composition (pairing, the
    OLD-vs-NEW Debian diff, warning order).
    """
    from ..extract.packages import package_component_inventory
    from .extraction import build_match_map
    from .package_claim_conflicts import debian_symbols_binary_conflict_lines

    pkg_map = (
        resolve_release_package_side(side_dir, variant, make_temp_dir, side=side)
        if make_temp_dir is not None
        else None
    )
    # ADR-065 D1/D2: a stored member --dso-only could not classify is an
    # acquisition failure the caller records, not a silent narrowing.
    unclassified: dict[str, str] = {}
    if dso_only and pkg_map is not None:
        # --dso-only's stored-side counterpart to is_elf_shared_object
        # filtering a live directory's files below (Codex review: previously
        # only applied there, so a stored non-ELF/executable artifact stayed
        # in scope).
        from .release_package import classify_dso_only_package_map

        classified = classify_dso_only_package_map(pkg_map)
        pkg_map, unclassified = classified.members, classified.unclassified

    lib_dir, debug_dir, header_dir, symbols_file, whole = extract_if_package(
        side_dir, debug_pkg, devel_pkg
    )
    files: list[Path] = []
    if pkg_map is not None:
        members, warns = dict(pkg_map), cast("list[str]", [])
    else:
        files = discover_files(
            side_dir,
            lib_dir,
            include_private_dso,
            discover_shared_libraries,
            is_package,
        )
        if dso_only:
            files = [f for f in files if is_elf_shared_object(f)]
        members, warns = build_match_map(files)
    # E-S3 case 3: this side's own declared symbols contract vs. its own
    # contained binary.
    conflicts = [
        f"[{side}] {line}"
        for line in debian_symbols_binary_conflict_lines(symbols_file, lib_dir)
    ]
    # A release tarball's own include/ (top level or under its one wrapper
    # directory) is both a header tree and the `#include` root. Additive to
    # the user's -H, never the devel-package replacement below.
    pkg_inc = find_tar_include_root(lib_dir) if whole and not header_dir else None
    extra = [pkg_inc] if pkg_inc else []
    side_headers = release_side_headers(
        [*headers, *extra], side_headers_only, header_dir
    )
    # `--include old=` adds to the both-sides `--include` rather than
    # replacing it (`model.sided_inputs`), so config_includes -- the project
    # .abicheck.yml compile.include_dirs suffix, already folded into
    # `includes` by the caller -- survives a per-side value through
    # `includes` itself. It is still composed in explicitly because a caller
    # may pass it without having folded it in.
    # The package's own roots come first: an `#include <pkg/x.h>` must read
    # this side's copy, never a same-named file under a shared --include.
    side_includes = [
        *extra,
        *discover_include_roots(header_dir),
        *compose_sided_paths(
            list(includes) + list(config_includes), side_includes_only
        ),
    ]
    # ADR-065 S3: the declared component inventory, built from the members
    # this run selected out of a container it unpacked *in full*. Only a
    # live package operand has one -- a stored `ProjectSnapshot` side
    # already carries its own `inventory_complete` assertion, which
    # `release_inventory_evidence` reads instead, and a directory operand
    # proves nothing about what the release ships.
    inventory = (
        package_component_inventory(lib_dir, files, container_complete=True)
        if pkg_map is None and whole
        else None
    )
    return ReleaseSide(
        side=side,
        stored=pkg_map is not None,
        members=members,
        files=files,
        lib_dir=lib_dir,
        debug_dir=debug_dir,
        header_dir=header_dir,
        symbols_file=symbols_file,
        headers=side_headers,
        includes=side_includes,
        unclassified=unclassified,
        inventory=inventory,
        match_warnings=list(warns),
        symbols_conflicts=conflicts,
    )


def prepare_release_inputs(
    old_dir: Path,
    new_dir: Path,
    debug_info1: Path | None,
    debug_info2: Path | None,
    devel_pkg1: Path | None,
    devel_pkg2: Path | None,
    include_private_dso: bool,
    dso_only: bool,
    headers: tuple[Path, ...],
    old_headers_only: tuple[Path, ...],
    new_headers_only: tuple[Path, ...],
    includes: tuple[Path, ...],
    old_includes_only: tuple[Path, ...],
    new_includes_only: tuple[Path, ...],
    config_includes: tuple[Path, ...],
    extract_if_package: Callable[
        [Path, Path | None, Path | None],
        tuple[Path, Path | None, Path | None, Path | None, bool],
    ],
    discover_shared_libraries: Callable[..., list[Path]],
    is_package: Callable[[Path], bool],
    is_elf_shared_object: Callable[[Path], bool],
    *,
    old_variant: str | None = None,
    new_variant: str | None = None,
    make_temp_dir: Callable[[str], Path] | None = None,
) -> tuple[
    Path | None,
    Path | None,
    list[Path],
    list[Path],
    list[Path],
    list[Path],
    dict[str, Path],
    dict[str, Path],
    list[str],
    list[str],
    dict[str, str],
    dict[str, str],
    PackageInventory | None,
    PackageInventory | None,
]:
    """Resolve both release operands into per-library maps and matched keys.

    Each operand is resolved by :func:`resolve_release_side` -- the one-sided
    resolver ``compare --no-baseline DIR`` shares -- and this function adds
    only what needs two sides: key pairing, the OLD-vs-NEW Debian symbols
    diff, and the warning order.

    ADR-065 S4 removed the old-minus-new / new-minus-old key lists from this
    return: pairing answers *which* members have a counterpart and nothing
    else -- what an unpaired member means is decided once, by
    `workflows.release_scope.build_release_scope_record`. The two mappings
    before the inventories (D1) name the stored members `--dso-only` could
    not classify and the unmatched members no reader can open
    (`release_member_readability`); the trailing two (S3) are each side's declared **component
    inventory** when that side was a package archive this run unpacked --
    `None` for a directory operand, for a stored `ProjectSnapshot` package
    (whose own `inventory_complete` assertion governs), and for a file pair.

    *old_variant*/*new_variant* and *make_temp_dir* (ADR-062 A1.7) are the
    stored-side plumbing for a `ProjectSnapshot` package operand -- ``None``
    (the default) leaves every pre-existing loose-directory/archive caller
    unaffected. The two sides are resolved fully independently, so a
    `stored/live` or `live/stored` release is the same code path as
    `stored/stored`/`live/live`, just with one side's branch taken instead
    of the other's.
    """
    sides: list[ReleaseSide] = []
    for side, side_dir, debug_pkg, devel_pkg, h_only, i_only, variant in (
        (
            "old",
            old_dir,
            debug_info1,
            devel_pkg1,
            old_headers_only,
            old_includes_only,
            old_variant,
        ),
        (
            "new",
            new_dir,
            debug_info2,
            devel_pkg2,
            new_headers_only,
            new_includes_only,
            new_variant,
        ),
    ):
        sides.append(
            resolve_release_side(
                side_dir,
                side=side,
                debug_pkg=debug_pkg,
                devel_pkg=devel_pkg,
                include_private_dso=include_private_dso,
                dso_only=dso_only,
                headers=headers,
                side_headers_only=h_only,
                includes=includes,
                side_includes_only=i_only,
                config_includes=config_includes,
                extract_if_package=extract_if_package,
                discover_shared_libraries=discover_shared_libraries,
                is_package=is_package,
                is_elf_shared_object=is_elf_shared_object,
                variant=variant,
                make_temp_dir=make_temp_dir,
            )
        )
    old, new = sides
    warning_msgs: list[str] = [
        f"Warning: {warning}" for warning in (old.match_warnings + new.match_warnings)
    ]
    debian_symbols_note = debian_symbols_warning(old.symbols_file, new.symbols_file)
    if debian_symbols_note is not None:
        warning_msgs.append(debian_symbols_note)
    warning_msgs.extend(old.symbols_conflicts + new.symbols_conflicts)
    matched_keys, old_map, new_map = match_release_keys(
        old_dir,
        new_dir,
        old.members,
        new.members,
        old.files,
        new.files,
        is_package,
    )
    # An unmatched member no reader can open is an acquisition failure, not
    # a one-sided member (release_member_readability).
    from .release_member_readability import unreadable_unmatched_members

    old_unreadable = unreadable_unmatched_members(old_map, set(matched_keys))
    new_unreadable = unreadable_unmatched_members(new_map, set(matched_keys))
    return (
        old.debug_dir,
        new.debug_dir,
        old.headers,
        new.headers,
        old.includes,
        new.includes,
        old_map,
        new_map,
        warning_msgs,
        matched_keys,
        {**old.unclassified, **old_unreadable},
        {**new.unclassified, **new_unreadable},
        old.inventory,
        new.inventory,
    )


def wheel_release_env_matrix(
    env_matrix: EnvironmentMatrix | None, new_operand: Path
) -> EnvironmentMatrix | None:
    """The deployment contract a release's members are checked against.

    When NEW is a wheel and nobody declared ``runtime_floors``, the wheel's
    own claims become the contract (G26/G27): its platform tag's glibc/musl/
    macOS floors and architecture, and its ``METADATA``'s numpy requirement
    (``extract.wheel_tags.wheel_declared_runtime_floors``). Each member is
    then checked against what *its own* wheel promises -- a binary needing a
    newer glibc than the ``manylinux`` tag allows, or a NumPy C-API target
    above the declared ``numpy`` floor.

    A declared ``runtime_floors`` (``.abicheck.yml``'s ``deployment:`` block)
    wins whole, rather than being merged key by key: it is the maintainer's
    statement of the contract, and filling its gaps from the tag would add
    claims they chose not to make. Every other field of *env_matrix* is kept.
    A non-wheel NEW operand returns *env_matrix* unchanged.
    """
    if env_matrix is not None and env_matrix.runtime_floors:
        return env_matrix
    if not new_operand.is_file():
        return env_matrix
    from ..extract.packages import WheelExtractor

    if not WheelExtractor().detect(new_operand):
        return env_matrix
    import dataclasses

    from ..environment_matrix import EnvironmentMatrix
    from ..extract.wheel_tags import wheel_declared_runtime_floors

    base = env_matrix if env_matrix is not None else EnvironmentMatrix()
    return dataclasses.replace(
        base, runtime_floors=wheel_declared_runtime_floors(new_operand)
    )
