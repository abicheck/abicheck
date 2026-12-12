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

"""Per-library header/include/compile-context override manifest (G38 Phase 17).

``compare_release_against_bundle_facts()`` (``bundle_side_input.py``) has
accepted ``per_library_headers``/``per_library_includes``/``per_library_
compile: dict[str, CompileContext]`` since G38 Phase 13 follow-up -- exactly
what a mixed-toolchain bundle needs (oneDAL's own CPU/plain-C++ vs.
``-fsycl``/``icpx`` DPC++ libraries sharing one umbrella header tree, the
whole reason G38 Phase 17 exists per its own "Origin" table). Nothing on the
CLI path forwarded them: ``compare --old-bundle-facts`` always passed a
single, uniform ``headers``/``includes``/``compile`` triple to every
library. This module is the manifest half that closes that gap --
``compare_bundle_facts.dispatch()`` is the caller.

The project config and the explicit manifest share canonical member resolution.

Validates eagerly and completely before returning anything, the same
``PolicyFile``/``BuildConfig`` convention this codebase applies throughout:
a malformed entry is a hard :class:`BundleFactsLibraryOverridesError`, never
a silent no-op or a partial result a caller might not notice. A library name
not present in the bundle it's applied against (when *known_libraries* is
given) is also a hard error, not a silent no-op -- G38 Phase 17's own
testing-bar text calls this out explicitly as a required case, since a
typo'd library name in the manifest would otherwise silently fall back to
the uniform default with no signal anything was wrong.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..buildsource.run_plan_profile_fields import (
    _compose_gcc_options,
    release_header_profiles,
)
from ..compile_context import CompileContext
from ..model.yaml_strict import load_strict_yaml

if TYPE_CHECKING:
    from ..buildsource.run_plan_profile_fields import ProfileCompileSpec
    from .extraction import BuildConfig

#: Recognized keys inside one library's own mapping. The compile-context
#: fields mirror `CompileContext`'s own field names exactly (rather than the
#: CLI flag spellings, e.g. `--gcc-path`) since this manifest is a direct,
#: per-library alternative to the uniform CLI flags, not a second CLI
#: surface of its own.
_HEADER_KEYS = frozenset({"headers", "includes"})
_COMPILE_KEYS = frozenset(
    {
        "gcc_path",
        "gcc_prefix",
        "gcc_options",
        "sysroot",
        "nostdinc",
        "frontend",
        "frontend_context",
    }
)
_LIBRARY_KEYS = _HEADER_KEYS | _COMPILE_KEYS


class BundleFactsLibraryOverridesError(ValueError):
    """A per-library override manifest failed eager validation."""


@dataclass(frozen=True)
class BundleFactsLibraryOverrides:
    """Parsed per-library override maps, ready to forward unchanged into
    ``compare_release_against_bundle_facts()``'s own ``per_library_headers``/
    ``per_library_includes``/``per_library_compile`` parameters."""

    headers: dict[str, list[Path]] = field(default_factory=dict)
    includes: dict[str, list[Path]] = field(default_factory=dict)
    compile: dict[str, CompileContext] = field(default_factory=dict)


def _require_str_list(value: object, *, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise BundleFactsLibraryOverridesError(
            f"{where}: must be a list of strings, got {type(value).__name__}"
        )
    if any(not v for v in value):
        # Codex review: an empty string is a `str`, so it passed the
        # isinstance check above cleanly -- but `_resolve_path("", base_dir=
        # ...)` (below) resolves an empty *relative* path to `base_dir`
        # itself (`Path("/x") / Path("") == Path("/x")`), silently turning
        # an accidentally blank `headers: [""]` entry into "scan the
        # manifest's own directory" instead of the clean rejection every
        # other malformed path value here gets.
        raise BundleFactsLibraryOverridesError(
            f"{where}: must not contain an empty string"
        )
    return value


def _resolve_path(raw: str, *, base_dir: Path | None) -> Path:
    # Mirrors dump_manifest._resolve_path exactly (Codex review): a manifest
    # is a portable, shareable document, so a relative header/include/sysroot
    # path inside it must anchor to the manifest's own directory, not
    # whatever directory the `compare` process happens to be launched from.
    # `base_dir=None` (no real manifest file behind this call, e.g. a
    # Python-API caller passing an in-memory dict) keeps the path exactly as
    # given, deferred to the caller the same way it always was.
    p = Path(raw)
    if base_dir is None or p.is_absolute():
        return p
    return base_dir / p


def _resolve_str_list_as_paths(
    value: object, *, base_dir: Path | None, where: str
) -> list[Path]:
    return [
        _resolve_path(p, base_dir=base_dir)
        for p in _require_str_list(value, where=where)
    ]


def parse_bundle_facts_library_overrides(
    raw: object,
    *,
    profile_contexts: Mapping[str, CompileContext] | None = None,
    known_libraries: set[str] | None = None,
    selected_paths: dict[str, Path] | None = None,
    base_dir: Path | None = None,
) -> BundleFactsLibraryOverrides:
    """Validate a raw per-library override mapping.

    *raw* is shaped ``{library_name: {headers: [...], includes: [...],
    gcc_path: ..., gcc_options: ..., sysroot: ..., ...}}`` -- one entry per
    library that needs a header root, include path, or compile context
    different from the comparison's uniform ``--header``/``--include``/
    compile-context flags. A library entirely absent from *raw* keeps the
    uniform fallback (``compare_release_against_bundle_facts()``'s own
    per-library lookup already falls back to the uniform value when a key is
    missing from these maps -- see ``bundle_side_input.py``), so an empty
    ``{}`` manifest is valid and changes nothing.

    *known_libraries*, when given, is the bundle's own canonical library-name
    set (from the resolved NEW-side match map) -- a manifest entry naming a
    library outside that set is a hard error, since a typo'd name would
    otherwise silently fall back to the uniform default with no signal
    anything is wrong. Each manifest key is canonicalized (the same
    ``_canonical_library_key`` logic ``known_libraries`` itself is built
    from) before that membership check and before being used as an output
    key, so a manifest may key an entry by either the bundle's canonical
    name (``libfoo.so``) or a real, versioned on-disk filename
    (``libfoo.so.1``) interchangeably -- two entries that canonicalize to
    the same library are a hard error rather than one silently overwriting
    the other.

    *selected_paths*, when given, is the same resolved NEW-side match map
    *known_libraries* was itself built from (``{canonical_name: Path}``) --
    when NEW_INPUT contains more than one version of a library (e.g. both
    ``libfoo.so.1`` and ``libfoo.so.2``), ``build_match_map()`` selects
    exactly one of them by its own version-aware tie-break, and only that
    file's own filename is a valid versioned alias for the canonical name:
    a manifest key naming a *different*, non-selected version would
    otherwise canonicalize to the same key and silently apply its override
    to a file it never actually named. Omitted (the default) skips this
    check, matching *known_libraries*'s own opt-in shape.

    *base_dir*, when given, is the directory every relative ``headers``/
    ``includes``/``sysroot`` path resolves against -- the manifest file's own
    parent directory, for a real manifest file (Codex review: without this, a
    manifest stored outside the process's current working directory silently
    resolved its relative paths against the wrong directory, exactly the
    portability trap ``dump_manifest.load_manifest()``'s own ``base_dir``
    threading already closed for ``--dump-manifest``). An absolute path is
    never altered. ``None`` (the default) keeps every path exactly as
    written, for a caller with no real manifest file behind the raw dict.
    """
    # Codex review, fresh evidence: `known_libraries` (the resolved NEW-side
    # match map -- see `known_libraries_for_new_side` below) and
    # `BundleFacts.per_library_snapshots` are always keyed by the bundle's
    # own *canonical* library key (`build_match_map`/`_canonical_library_
    # key`, e.g. `libfoo.so`), never by a discovered filename's literal,
    # possibly-versioned spelling. A manifest author keying an entry by the
    # real on-disk filename (`libfoo.so.1`, common for a runtime package
    # with no unversioned dev symlink) is a perfectly correct spelling of
    # that same library -- canonicalize every manifest name through the
    # identical primitive before checking membership or using it as a dict
    # key, so it isn't rejected as "not a library in this bundle" purely for
    # not matching the canonical spelling by coincidence.
    from .extraction import _canonical_library_key

    if not isinstance(raw, dict):
        raise BundleFactsLibraryOverridesError(
            f"per-library override manifest: must be a mapping of library "
            f"name -> override spec, got {type(raw).__name__}"
        )
    headers: dict[str, list[Path]] = {}
    includes: dict[str, list[Path]] = {}
    compile_by_library: dict[str, CompileContext] = {}
    canonical_names: dict[str, str] = {}
    for name, entry in raw.items():
        if not isinstance(name, str) or not name:
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest: library names must be "
                f"non-empty strings, got {name!r}"
            )
        canonical_name = _canonical_library_key(Path(name))
        if canonical_name in canonical_names:
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest: {name!r} and "
                f"{canonical_names[canonical_name]!r} both refer to the "
                f"same library ({canonical_name!r}) -- a library may only "
                f"appear once in this manifest, under either spelling"
            )
        canonical_names[canonical_name] = name
        if known_libraries is not None and canonical_name not in known_libraries:
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest: {name!r} is not a library "
                f"in this bundle -- known libraries are "
                f"{sorted(known_libraries)!r}"
            )
        if name != canonical_name and selected_paths is not None:
            # Codex review, fresh evidence: a versioned alias (name !=
            # canonical_name) is only a faithful spelling of "the library
            # actually being overridden" when it names the one file
            # build_match_map() actually selected for this canonical key --
            # not merely any version string that happens to canonicalize
            # the same way. Without this, `libfoo.so.1` in the manifest
            # would silently apply to a NEW_INPUT that actually selected
            # `libfoo.so.2` (e.g. because both versions are present and the
            # match map's own tie-break picked the newer one).
            selected = selected_paths.get(canonical_name)
            selected_name = selected.name if selected is not None else None
            if selected_name != name:
                raise BundleFactsLibraryOverridesError(
                    f"per-library override manifest: {name!r} does not "
                    f"match the file actually selected for "
                    f"{canonical_name!r} ({selected_name!r}) -- when more "
                    "than one version of a library is present in "
                    "NEW_INPUT, a manifest key must be either the "
                    "canonical name or the exact filename that was "
                    "selected"
                )
        if not isinstance(entry, dict):
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest.{name}: must be a mapping, "
                f"got {type(entry).__name__}"
            )
        if profile_contexts and name in profile_contexts:
            compile_by_library[canonical_name] = profile_contexts[name]
        elif not entry:
            # Codex review, fresh evidence: an empty entry (`libfoo.so: {}`)
            # is a syntactically valid mapping that adds this library to
            # none of headers/includes/compile_by_library below -- it is
            # therefore invisible to every later check keyed off those
            # maps (this parser's own "known library" membership check
            # inspects *raw manifest names*, not the output maps, so it
            # still catches a typo'd name here -- but bundle_side_input.
            # py's matched-library validation only ever sees the keys of
            # the returned maps, so a library that's absent from OLD_FACTS
            # or NEW_INPUT and named only by an empty entry would silently
            # never be flagged, and the comparison would just apply every
            # uniform fallback with no signal the requested override was
            # never applied to anything).
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest.{name}: must specify at "
                "least one override field (headers/includes/gcc_path/"
                "gcc_prefix/gcc_options/sysroot/nostdinc/frontend/"
                "frontend_context) -- an empty entry contributes nothing "
                "and would silently behave as if this library were absent "
                "from the manifest"
            )
        non_str_keys = [k for k in entry if not isinstance(k, str)]
        if non_str_keys:
            # Codex review: a YAML mapping can carry a non-string key (e.g.
            # `2: 3`) -- `sorted(set(entry) - _LIBRARY_KEYS)` below would
            # raise a raw, untranslated TypeError comparing str to int
            # instead of the clean BundleFactsLibraryOverridesError every
            # other malformed-entry case here produces.
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest.{name}: keys must be "
                f"strings, got {non_str_keys!r}"
            )
        unknown = set(entry) - _LIBRARY_KEYS
        if unknown:
            raise BundleFactsLibraryOverridesError(
                f"per-library override manifest.{name}: unrecognized "
                f"key(s) {sorted(unknown)!r} -- known keys are "
                f"{sorted(_LIBRARY_KEYS)!r}"
            )
        if "headers" in entry:
            headers[canonical_name] = _resolve_str_list_as_paths(
                entry["headers"],
                base_dir=base_dir,
                where=f"per-library override manifest.{name}.headers",
            )
        if "includes" in entry:
            includes[canonical_name] = _resolve_str_list_as_paths(
                entry["includes"],
                base_dir=base_dir,
                where=f"per-library override manifest.{name}.includes",
            )
        compile_fields = {k: v for k, v in entry.items() if k in _COMPILE_KEYS}
        if compile_fields:
            compile_by_library[canonical_name] = _build_compile_context(
                compile_fields,
                where=f"per-library override manifest.{name}",
                base_dir=base_dir,
            )
    return BundleFactsLibraryOverrides(
        headers=headers, includes=includes, compile=compile_by_library
    )


def load_bundle_facts_library_overrides(
    manifest_path: Path,
    *,
    release_dir: Path | None = None,
    known_libraries: set[str] | None = None,
    selected_paths: dict[str, Path] | None = None,
) -> BundleFactsLibraryOverrides:
    """Read, strictly parse, and validate a real
    ``--bundle-facts-library-manifest`` YAML/JSON file at *manifest_path*.

    The file-reading counterpart of :func:`parse_bundle_facts_library_overrides`
    above, kept in this ``workflows``-classified module rather than the
    ``frontends``-layer CLI dispatch code that calls it (Codex review).
    Strict parsing itself is :mod:`abicheck.model.yaml_strict`, the one
    duplicate-key-checking loader ``--dump-manifest`` and every other
    hard-load-error manifest format here share. Threads the manifest's own resolved
    parent directory through as *base_dir*, so a relative ``headers``/
    ``includes``/``sysroot`` path inside the manifest anchors to the manifest
    file itself rather than the calling process's current working directory.

    Raises :class:`BundleFactsLibraryOverridesError` (a ``ValueError``
    subclass) on invalid YAML, a duplicate mapping key anywhere in the
    document, or any schema violation :func:`parse_bundle_facts_library_overrides`
    itself raises.
    """
    return _parse_library_manifest(
        _read_library_manifest(manifest_path),
        manifest_path,
        release_dir=release_dir,
        known_libraries=known_libraries,
        selected_paths=selected_paths,
    )


def _read_library_manifest(manifest_path: Path) -> object:
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        # Codex review, fresh evidence: a manifest file containing invalid
        # UTF-8 raises here, before parsing ever runs -- and
        # UnicodeDecodeError is a ValueError subclass, so without this it
        # was still caught, but by dispatch()'s generic ``except
        # (SnapshotError, ValueError, OSError)`` clause, exiting 1 instead
        # of the exit-64 usage error every other malformed manifest input
        # here produces.
        raise BundleFactsLibraryOverridesError(
            f"--bundle-facts-library-manifest {manifest_path}: cannot decode as UTF-8: {exc}"
        ) from exc

    # A duplicate mapping key, an unhashable (sequence/mapping) key -- e.g.
    # `? [a, b]\n: 1`, which an earlier hand-rolled duplicate-key set turned
    # into a raw `TypeError` -- an out-of-range implicit scalar, and a
    # syntax error all arrive as BundleFactsLibraryOverridesError:
    # `load_strict_yaml` normalizes every malformed-document failure into
    # the caller's own error type, so none of them can reach dispatch()'s
    # CLI boundary (which catches ValueError, not TypeError) as a raw
    # traceback.
    try:
        return load_strict_yaml(
            text,
            error=lambda message: BundleFactsLibraryOverridesError(
                f"--bundle-facts-library-manifest {manifest_path}: {message}"
            ),
        )
    except RecursionError as exc:
        # Codex review, fresh evidence: a well-formed but sufficiently
        # deeply nested manifest (~1,500 nested sequences reproduces it)
        # exhausts Python's own recursion limit inside PyYAML's/
        # `load_strict_yaml`'s recursive-descent parsing, before this
        # function's own translation layer or parse_bundle_facts_library_
        # overrides() ever run -- and dispatch()'s CLI boundary catches
        # ValueError, not RecursionError, so this previously leaked a raw
        # traceback instead of the clean exit-64 usage error every other
        # malformed manifest input here produces.
        raise BundleFactsLibraryOverridesError(
            f"--bundle-facts-library-manifest {manifest_path}: too deeply "
            "nested to parse"
        ) from exc


def _parse_library_manifest(
    raw: object,
    manifest_path: Path,
    *,
    release_dir: Path | None,
    known_libraries: set[str] | None,
    selected_paths: dict[str, Path] | None,
) -> BundleFactsLibraryOverrides:
    base_dir = manifest_path.resolve().parent
    if isinstance(raw, dict) and isinstance(raw.get("schema"), str):
        if raw["schema"] != "abicheck.release-interfaces/v1" or set(raw) != {
            "schema",
            "libraries",
        }:
            raise BundleFactsLibraryOverridesError(
                "expected schema abicheck.release-interfaces/v1 and a libraries mapping"
            )
        if release_dir is None or not release_dir.is_dir():
            raise BundleFactsLibraryOverridesError(
                "abicheck.release-interfaces/v1 requires a live release directory"
            )
        if not isinstance(raw["libraries"], dict):
            raise BundleFactsLibraryOverridesError("libraries must be a mapping")
        base_dir = release_dir.resolve()
        raw = raw["libraries"]
    return parse_bundle_facts_library_overrides(
        raw if raw is not None else {},
        known_libraries=known_libraries,
        selected_paths=selected_paths,
        base_dir=base_dir,
    )


RELEASE_PROFILE_SELECTION_SCHEMA = "abicheck.release-profile-selection/v1"


def _release_profile_map(raw: dict[object, object]) -> dict[str, str]:
    mapping = raw.get("profile-map")
    if (
        set(raw) != {"schema", "profile-map"}
        or not isinstance(mapping, dict)
        or any(
            not isinstance(key, str)
            or not key.strip()
            or not isinstance(value, str)
            or not value.strip()
            for key, value in mapping.items()
        )
    ):
        raise BundleFactsLibraryOverridesError(
            "expected profile-map mapping nonempty profile names"
        )
    return mapping


def header_profile_context(
    name: str,
    profiles: Mapping[str, ProfileCompileSpec | None],
    bindings: Mapping[str, str],
    *,
    explicit: bool,
    library: str,
    base_compile: CompileContext | None = None,
) -> CompileContext:
    """Resolve a selected header profile with the operator's trusted bindings."""
    if name not in profiles:
        raise BundleFactsLibraryOverridesError(f"{library}: unknown profile {name!r}")
    overlay = profiles[name]
    base = base_compile or CompileContext()
    if overlay is None:
        return base
    compiler = base.gcc_path
    if overlay.binding:
        if not explicit:
            raise BundleFactsLibraryOverridesError(
                f"{library}: compiler binding requires explicit --config"
            )
        compiler = bindings.get(overlay.binding)
        if not compiler or not compiler.strip():
            raise BundleFactsLibraryOverridesError(
                f"{library}: unresolved release.bindings.{overlay.binding}"
            )
    return replace(
        base,
        gcc_path=compiler,
        gcc_prefix=None if overlay.binding else base.gcc_prefix,
        frontend=overlay.frontend or base.frontend,
        gcc_option_tokens=base.gcc_option_tokens
        + tuple(_compose_gcc_options(overlay).split()),
    )


def resolve_release_interfaces(
    manifest: Path | None,
    config: BuildConfig | None,
    config_path: Path | None,
    *,
    explicit: bool,
    release_dir: Path,
    members: dict[str, Path],
    base_compile: CompileContext | None,
    profile_map: Mapping[str, str] | None = None,
) -> BundleFactsLibraryOverrides:
    """Resolve ``release.libraries``; *profile_map* is a client's map, given
    directly (capture) or through *manifest* (comparison worker)."""
    profile_map = dict(profile_map or {})
    if manifest is not None:
        raw = _read_library_manifest(manifest)
        if (
            not isinstance(raw, dict)
            or raw.get("schema") != RELEASE_PROFILE_SELECTION_SCHEMA
        ):
            return _parse_library_manifest(
                raw,
                manifest,
                release_dir=release_dir,
                known_libraries=set(members),
                selected_paths=members,
            )
        profile_map = _release_profile_map(raw)
    if profile_map and (not explicit or config is None or not config.release_libraries):
        raise BundleFactsLibraryOverridesError(
            "release profile selection requires explicit --config with release.libraries"
        )
    if config is None or not config.release_libraries:
        return BundleFactsLibraryOverrides()
    if not release_dir.is_dir() or config_path is None:
        raise BundleFactsLibraryOverridesError(
            "release.libraries requires a live SDK directory and config"
        )
    try:
        profiles = release_header_profiles(config_path)
    except ValueError as exc:
        raise BundleFactsLibraryOverridesError(str(exc)) from exc
    from .release_profile_selection import (
        ProfileSelectionError,
        select_release_profiles,
    )

    try:
        selected = select_release_profiles(config.release_libraries, dict(profile_map))
    except ProfileSelectionError as exc:
        raise BundleFactsLibraryOverridesError(str(exc)) from exc
    contexts = {}
    roots: dict[str, object] = {}

    for library, spec in config.release_libraries.items():
        roots[library] = {k: v for k, v in spec.items() if k != "profiles"}
        if library not in selected:
            continue
        contexts[library] = header_profile_context(
            selected[library][1],
            profiles,
            config.release_bindings,
            explicit=explicit,
            library=library,
            base_compile=base_compile,
        )
    return parse_bundle_facts_library_overrides(
        roots,
        profile_contexts=contexts,
        known_libraries=set(members),
        selected_paths=members,
        base_dir=release_dir.resolve(),
    )


def known_libraries_for_new_side(
    new_dir: Path, *, include_private_dso: bool = False, packaged: bool = False
) -> dict[str, Path]:
    """The canonical-name -> selected-Path match map a NEW-side directory
    resolves to.

    The same primitives (and the same ``include_private_dso`` semantics)
    ``bundle_side_input.compare_release_against_bundle_facts`` itself uses to
    build its own NEW-side match map -- exposed separately so
    ``compare_bundle_facts.dispatch()`` can validate
    ``--bundle-facts-library-manifest``'s library names *before* running the
    real comparison, without re-deriving this resolution independently and
    risking drift.

    Lives in this ``workflows``-classified module, not
    ``bundle_side_input.py`` (Codex review, fresh evidence): that module is
    grandfathered flat-root legacy (``architecture/modules.yaml``'s
    ``legacy_paths``/frozen ``bundle_`` family) -- being import-compatible
    with it (`frontends -> workflows` is legal, so this function is already
    reachable through it) does not make it the right place to *add* new
    behavior, the same "route new behavior to the target owner, not a flat
    root family" rule that moved this file's own manifest parser here in the
    first place. ``package.discover_shared_libraries``/``.extraction.
    build_match_map`` are ``extract``-classified, which ``frontends`` may
    not import directly (``may_import: [model, workflows, report]``) --
    ``workflows`` already may.

    Returns the full ``{canonical_name: Path}`` map (Codex review, fresh
    evidence), not just its key set -- a manifest key naming a versioned
    alias (e.g. ``libfoo.so.1``) is only a faithful spelling of the library
    ``build_match_map()`` actually selected for that canonical name when
    NEW_INPUT carries more than one version; the caller needs the selected
    ``Path`` itself (its ``.name``) to tell a genuine alias from a
    different, non-selected version that merely canonicalizes the same way.
    ``set(known_libraries_for_new_side(...))`` recovers the old key-only
    set for a caller that only needs bundle membership.
    """
    from .extraction import build_match_map
    from .release_inputs import discover_live_member_libraries

    # Codex review, fresh evidence: mirrors compare_release_against_
    # bundle_facts()'s own file-vs-directory branch exactly
    # (bundle_side_input.py) -- discover_shared_libraries() walks a
    # directory tree (os.walk), so a direct single-file NEW_INPUT (a bare
    # `.so`, not an extracted directory -- a case the real driver
    # explicitly supports) silently returns no entries here, rejecting
    # every manifest library key as unknown even though the comparison
    # itself would succeed fine.
    new_files = discover_live_member_libraries(
        new_dir, include_private=include_private_dso, packaged=packaged
    )
    new_map, _match_warnings = build_match_map(new_files)
    return new_map


def validate_matched_library_overrides(
    *,
    per_library_headers: dict[str, list[Path]] | None,
    per_library_includes: dict[str, list[Path]] | None,
    per_library_compile: Mapping[str, object] | None,
    matched_keys: set[str],
) -> None:
    """Reject a per-library override naming a library that is never
    actually compared (Codex review, fresh evidence).

    ``known_libraries_for_new_side()``'s own pre-validation gate only knows
    the NEW-side canonical key set -- a library present in NEW_INPUT but
    absent from OLD_FACTS's ``per_library_snapshots`` (or vice versa) is
    never diffed at all (``compare_release_against_bundle_facts()``'s own
    per-library loop only iterates keys present in *both*), so a manifest
    entry naming such a library passes that earlier check yet is silently
    never consulted. *matched_keys* is that real intersection -- the
    caller computes it once, for free, from data it already has in hand
    (``bundle_side_input.compare_release_against_bundle_facts()`` builds it
    right after resolving its own NEW-side match map, with no second
    OLD_FACTS load).

    Lives in this ``workflows``-classified module, not
    ``bundle_side_input.py`` (Codex review, fresh evidence, same reasoning
    ``known_libraries_for_new_side()``'s own docstring already gives for
    itself): validating a ``--bundle-facts-library-manifest`` override is
    this module's own responsibility, and ``bundle_side_input.py`` is
    grandfathered flat-root legacy -- being import-compatible with it
    (`workflows` may import `workflows`) does not make it the right place
    to *add* new validation behavior. The caller supplies *matched_keys*
    rather than this function re-deriving it, since deriving it needs the
    real ``old_facts.per_library_snapshots``/NEW-side match map the caller
    already built -- re-fetching either here would either duplicate that
    resolution or force this leaf module to import `bundle_side_input`
    circularly.
    """
    for override_map, label in (
        (per_library_headers, "per_library_headers"),
        (per_library_includes, "per_library_includes"),
        (per_library_compile, "per_library_compile"),
    ):
        unmatched = sorted(set(override_map or {}) - matched_keys)
        if unmatched:
            raise BundleFactsLibraryOverridesError(
                f"{label}: {unmatched!r} named in the per-library override "
                "manifest but not present in both OLD_FACTS and NEW_INPUT "
                "-- an override for a library that is never actually "
                "compared would silently never be applied. Known matched "
                f"libraries are {sorted(matched_keys)!r}"
            )


def _build_compile_context(
    fields: dict[str, object], *, where: str, base_dir: Path | None
) -> CompileContext:
    # `gcc_options` here is a list of already-separate compiler-flag tokens,
    # mirroring the modern `--compiler-option` CLI flag (repeatable, one
    # literal argument each) that `resolve_compile_context()` maps straight
    # onto `CompileContext.gcc_option_tokens` -- not the legacy free-form,
    # shlex-split `--gcc-options` string CLI audit PR 5/5 removed as a flag.
    # A per-library manifest entry should not need this codebase's platform-
    # dependent quote-aware tokenizer just to express "these N flags."
    gcc_options = fields.get("gcc_options", [])
    if not isinstance(gcc_options, list) or not all(
        isinstance(v, str) for v in gcc_options
    ):
        raise BundleFactsLibraryOverridesError(
            f"{where}.gcc_options: must be a list of strings, got "
            f"{type(gcc_options).__name__}"
        )
    str_fields: dict[str, str | None] = {}
    for key, default, nullable in (
        ("gcc_path", None, True),
        ("gcc_prefix", None, True),
        ("sysroot", None, True),
        ("frontend", "auto", False),
        ("frontend_context", "host", False),
    ):
        value = fields.get(key, default)
        if value is None and not nullable:
            # Codex review: `frontend`/`frontend_context` are given real
            # defaults above, not "absent means None" the way gcc_path/
            # gcc_prefix/sysroot are -- an explicit `frontend: null` in the
            # manifest is present-but-wrong-type, not "key omitted." Without
            # this check it sailed past the `isinstance` check below (`value
            # is not None` is False) and only failed later, at the
            # `assert frontend is not None` a few lines down -- an
            # AssertionError, not the clean BundleFactsLibraryOverridesError
            # every other malformed-field case here raises.
            raise BundleFactsLibraryOverridesError(
                f"{where}.{key}: must be a string, got null"
            )
        if value is not None and not isinstance(value, str):
            raise BundleFactsLibraryOverridesError(
                f"{where}.{key}: must be a string, got {type(value).__name__}"
            )
        if nullable and value == "":
            # Codex review (originally found for `sysroot`, fresh evidence
            # extends it to `gcc_path`/`gcc_prefix` -- the same reasoning
            # applies to all three nullable string fields identically): an
            # empty string is falsy, so `sysroot=... if sysroot else None`
            # below would silently swallow it -- but the entry itself is
            # not otherwise empty (the key is present), so this library
            # still gets its own per-library CompileContext, which
            # *replaces* the uniform one entirely (bundle_side_input.py's
            # own `(per_library_compile or {}).get(key, compile)` fallback:
            # present in the map at all means "use this instead", not "use
            # this where set"). An accidentally blank value would therefore
            # silently discard that library's uniform --compiler/
            # --compiler-option/toolchain selection, rather than being
            # rejected as the malformed input it is.
            raise BundleFactsLibraryOverridesError(
                f"{where}.{key}: must not be an empty string"
            )
        str_fields[key] = value
    nostdinc = fields.get("nostdinc", False)
    if not isinstance(nostdinc, bool):
        raise BundleFactsLibraryOverridesError(
            f"{where}.nostdinc: must be a boolean, got {type(nostdinc).__name__}"
        )
    sysroot = str_fields["sysroot"]
    # Codex review: `--ast-frontend`'s own Click choice is case-insensitive
    # (`click.Choice(AST_FRONTENDS, case_sensitive=False)`) and the typed
    # API normalizes both fields via `.lower()` throughout (service_compare_
    # evidence.py et al.) -- this manifest's raw membership check rejected
    # an otherwise-valid CLI-equivalent spelling like `frontend: CLANG`.
    # Normalized before the check and stored as the canonical lowercase
    # value, matching that convention exactly.
    frontend = str_fields["frontend"]
    frontend_context = str_fields["frontend_context"]
    assert frontend is not None and frontend_context is not None  # defaulted above
    frontend = frontend.lower()
    frontend_context = frontend_context.lower()
    # Codex review: a typo'd enum value (e.g. "clnag") previously reached
    # CompileContext unchecked and only failed later, deep in extraction --
    # surfacing as dispatch()'s generic exit-1 ClickException instead of the
    # clean, immediate usage error every other malformed manifest field here
    # raises. HEADER_AST_FRONTENDS is api_types.py's own canonical set (a
    # `public_root_surfaces` entry, so any migrated package may import it),
    # the same one cli_options.AST_FRONTENDS / --ast-frontend validate
    # against; _SUPPORTED_FRONTEND_CONTEXTS is dump_manifest's identical set
    # for --dump-manifest's own frontend_context field. Reused, not
    # reimplemented, so this manifest's accepted values can't drift from the
    # CLI's.
    from ..dump_manifest import _SUPPORTED_FRONTEND_CONTEXTS
    from ..model.header_ast_frontends import HEADER_AST_FRONTENDS

    if frontend not in HEADER_AST_FRONTENDS:
        raise BundleFactsLibraryOverridesError(
            f"{where}.frontend: {frontend!r} is not a recognized AST frontend "
            f"-- accepted values are {sorted(HEADER_AST_FRONTENDS)!r}"
        )
    if frontend_context not in _SUPPORTED_FRONTEND_CONTEXTS:
        raise BundleFactsLibraryOverridesError(
            f"{where}.frontend_context: {frontend_context!r} is not "
            f"supported -- accepted values are "
            f"{sorted(_SUPPORTED_FRONTEND_CONTEXTS)!r}"
        )
    return CompileContext(
        gcc_path=str_fields["gcc_path"],
        gcc_prefix=str_fields["gcc_prefix"],
        gcc_option_tokens=tuple(gcc_options),
        sysroot=_resolve_path(sysroot, base_dir=base_dir) if sysroot else None,
        nostdinc=nostdinc,
        frontend=frontend,
        frontend_context=frontend_context,
    )
