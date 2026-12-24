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

"""What a configured build directory states beyond its compile database.

A ``compile_commands.json`` holds the exact compile commands and nothing else:
no targets, no link steps, no compiler version. The build directory it sits in
usually has the rest: a CMake File API reply, Meson introspection data, the
``link.txt`` files of CMake's Makefile generators, or a ``build.ninja`` that
``ninja -t compdb`` prints without building anything.

:func:`enrich_from_build_tree` reads those and joins them onto the compile
units, so each unit names its target. That is what lets a comparison tell the
library's own flags from a test program's (:mod:`.target_scope`), and what
gives the export-policy diff (ADR-029 D9) something to compare.

Only files are read, except for ``ninja -t``, which runs only when the caller
allows build-system queries (``allow_tools``).
"""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Iterable, Sequence
from pathlib import Path, PureWindowsPath

from ..model.link_facts import normalize_source_path
from .adapters.adapter_shared import derive_build_options
from .adapters.cmake_file_api import CMakeFileApiAdapter, has_file_api_reply
from .adapters.link_commands import (
    expand_response_files,
    link_unit_from_argv,
    output_from_argv,
    recipe_commands,
)
from .adapters.link_flags import stamp_export_map_digests
from .adapters.meson_intro import MesonIntroAdapter, has_meson_info
from .adapters.ninja import NinjaAdapter
from .build_evidence import (
    BuildEvidence,
    CompileUnit,
    Confidence,
    LinkUnit,
    Target,
    TargetKind,
)
from .model import ExtractorRecord
from .redaction import DEFAULT_REDACTION

#: Prefix of the diagnostic each missing generated-file dependency leaves.
MISSING_DEPENDENCY = "ninja missingdeps: "

#: The per-target object directory both CMake generator families use.
_CMAKE_OBJECT_DIR_RE = re.compile(
    r"^(?P<prefix>(?:.*/)?)CMakeFiles/(?P<name>[^/]+)\.dir/"
)

#: How far above a compile command's working directory its build root may be:
#: CMake's Makefile generators run each compile in the target's own subdirectory.
_MAX_ROOT_ASCENT = 12

_KIND_BY_LINK = {
    "shared_library": TargetKind.SHARED_LIBRARY,
    "static_library": TargetKind.STATIC_LIBRARY,
    "executable": TargetKind.EXECUTABLE,
}


def is_build_tree(directory: Path) -> bool:
    """Whether *directory* is a configured build root this module can read."""
    return (
        (directory / "CMakeCache.txt").is_file()
        or has_file_api_reply(directory)
        or has_meson_info(directory)
        or (directory / "build.ninja").is_file()
    )


def has_compile_facts(directory: Path, *, ninja: bool) -> bool:
    """Whether *directory* can yield compile units without a compile database.

    *ninja*: whether the ``ninja`` executable is there to print a ``build.ninja``.
    """
    return has_file_api_reply(directory) or (
        ninja and (directory / "build.ninja").is_file()
    )


def find_build_root(
    compile_db: Path, compile_units: Sequence[CompileUnit]
) -> Path | None:
    """The build directory *compile_db* describes, or ``None``.

    Usually the database's own directory. A database copied or symlinked to the
    source root is traced back through its first commands' working directories.
    """
    starts = [compile_db.parent, compile_db.resolve().parent]
    for unit in compile_units[:1]:
        starts.append(Path(os.path.expanduser(unit.directory)))
    for i, start in enumerate(starts):
        ascent = _MAX_ROOT_ASCENT if i == 2 else 0
        for candidate in [start, *list(start.parents)[:ascent]]:
            if is_build_tree(candidate):
                return candidate
    return None


def collect_build_tree(
    root: Path,
    ev: BuildEvidence,
    extractors: list[ExtractorRecord],
    *,
    allow_tools: bool,
) -> None:
    """Fill *ev* from a build directory that has no compile database."""
    if has_file_api_reply(root):
        ev.compile_units = CMakeFileApiAdapter(root).compile_units()
    elif allow_tools:
        ninja = NinjaAdapter(root).collect()
        ev.compile_units = ninja.compile_units
        ev.diagnostics.extend(d for d in ninja.diagnostics if "graph captured" not in d)
    ev.build_options = derive_build_options(ev.compile_units)
    extractors.append(
        ExtractorRecord(
            name="build_tree",
            status="ok" if ev.compile_units else "partial",
            inputs=[DEFAULT_REDACTION.path(str(root))],
            detail=(
                f"{len(ev.compile_units)} compile unit(s) read from the build "
                "directory (it has no compile_commands.json)"
            ),
        )
    )
    enrich_from_build_tree(root, ev, extractors, allow_tools=allow_tools)


def enrich_from_build_tree(
    root: Path | None,
    ev: BuildEvidence,
    extractors: list[ExtractorRecord],
    *,
    allow_tools: bool,
) -> None:
    """Join *root*'s targets, link steps and toolchains onto *ev* in place.

    Never raises for an unreadable or inconsistent tree: this adds to evidence
    that is already complete without it.
    """
    if root is None:
        return
    try:
        tree, sources = _read_tree(root, ev.compile_units, allow_tools=allow_tools)
        _join(root, ev, tree)
        if allow_tools and _record_missing_dependencies(root, ev):
            sources.append("ninja -t missingdeps")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        ev.diagnostics.append(f"build_tree: could not read target facts: {exc}")
        return
    if not sources:
        return
    extractors.append(
        ExtractorRecord(
            name="build_tree",
            status="ok",
            inputs=[DEFAULT_REDACTION.path(str(root))],
            detail=(
                f"{len(ev.targets)} target(s), {len(ev.link_units)} link unit(s), "
                f"{len(ev.toolchains)} toolchain(s) from {', '.join(sources)}"
            ),
        )
    )


def _read_tree(
    root: Path, units: list[CompileUnit], *, allow_tools: bool
) -> tuple[BuildEvidence, list[str]]:
    """The tree's own facts, and which files or tools they came from."""
    tree = BuildEvidence()
    sources: list[str] = []
    if has_file_api_reply(root):
        tree.merge(_cmake_reply(root))
        sources.append("the CMake File API")
    elif has_meson_info(root):
        tree.merge(MesonIntroAdapter(root).collect())
        sources.append("Meson introspection")

    commands = _link_txt_units(root, units)
    if commands:
        sources.append("link.txt")
    elif (
        allow_tools
        and (root / "build.ninja").is_file()
        # Meson's own data already has the full link command.
        and not has_meson_info(root)
    ):
        commands = NinjaAdapter(root, graph="").collect().link_units
        if commands:
            sources.append("ninja -t compdb")
    if commands:
        tree.link_units = _prefer_commands(tree.link_units, commands)
    return tree, sources


def _cmake_reply(root: Path) -> BuildEvidence:
    """The File API reply, in the terms the compile database uses.

    CMake writes sources and headers relative to the source root; the database
    has them absolute. A utility target only orders the build: it ships nothing
    and a library depending on it links nothing.
    """
    reply = CMakeFileApiAdapter(root).collect()
    source_root = reply.source_root
    libraries = [t for t in reply.targets if t.kind is not TargetKind.UNKNOWN]
    dropped = {t.id for t in reply.targets} - {t.id for t in libraries}
    for target in libraries:
        target.source_files = _rooted(target.source_files, source_root)
        target.public_headers = _rooted(target.public_headers, source_root)
        target.private_headers = _rooted(target.private_headers, source_root)
        target.dependencies = [d for d in target.dependencies if d not in dropped]
    reply.targets = libraries
    reply.generated_files = _rooted(reply.generated_files, source_root)
    return reply


def _rooted(paths: Iterable[str], root: str) -> list[str]:
    return [_project_path(root, p) for p in paths]


def _is_absolute(path: str) -> bool:
    """Also for ``~/src``, a home directory after redaction, and ``C:/src``."""
    return path.startswith(("/", "~/")) or bool(PureWindowsPath(path).drive)


def _project_path(root: str, path: str) -> str:
    """*path* under *root*, unless it is already absolute."""
    path = normalize_source_path(path)
    if not _is_absolute(path):
        path = posixpath.join(normalize_source_path(root), path)
    return posixpath.normpath(path)


def _record_missing_dependencies(root: Path, ev: BuildEvidence) -> bool:
    edges = NinjaAdapter(root).missing_dependencies()
    ev.diagnostics.extend(MISSING_DEPENDENCY + edge for edge in edges)
    return bool(edges)


def _prefer_commands(
    stated: list[LinkUnit], commands: list[LinkUnit]
) -> list[LinkUnit]:
    """Real link commands, keeping a stated unit no command covers.

    The real command carries what the generator added itself (``-soname``) and
    the link inputs; the codemodel's unit carries the target id.
    """
    stated_by_output = {normalize_source_path(u.output): u for u in stated}
    out: list[LinkUnit] = []
    for command in commands:
        twin = stated_by_output.pop(normalize_source_path(command.output), None)
        if twin is not None:
            command.target_id = twin.target_id
        out.append(command)
    covered = {u.target_id for u in out if u.target_id}
    return out + [u for u in stated_by_output.values() if u.target_id not in covered]


# -- CMake Makefile generators: CMakeFiles/<target>.dir/link.txt --------------


def _object_path(unit: CompileUnit, root: Path) -> str:
    """The unit's object file relative to *root*, or ``""`` when unknown."""
    spelled = unit.output or output_from_argv(unit.argv)
    return _root_relative(spelled, unit.directory, root) if spelled else ""


def _root_relative(spelled: str, directory: str, root: Path) -> str:
    """*spelled*, written by a command run in *directory*, relative to *root*."""
    path = os.path.expanduser(spelled)
    if not os.path.isabs(path):
        path = os.path.join(os.path.expanduser(directory) or str(root), path)
    path = os.path.normpath(path)
    for base in (str(root), os.path.realpath(root)):
        if path.startswith(base.rstrip(os.sep) + os.sep):
            return normalize_source_path(os.path.relpath(path, base))
    return normalize_source_path(DEFAULT_REDACTION.path(path))


def _link_txt_units(root: Path, units: list[CompileUnit]) -> list[LinkUnit]:
    object_dirs = {
        (m["prefix"], m["name"])
        for u in units
        if (m := _CMAKE_OBJECT_DIR_RE.match(_object_path(u, root)))
    }
    out: list[LinkUnit] = []
    for prefix, name in sorted(object_dirs):
        script = root / prefix / "CMakeFiles" / f"{name}.dir" / "link.txt"
        try:
            text = script.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # The Makefile runs the script from the target's own binary dir.
        directory = root / prefix
        for line in text.splitlines():
            unit = _link_line_unit(line, directory, root)
            if unit is not None:
                unit.target_id = f"target://{name}"
                out.append(unit)
                break
    stamp_export_map_digests(out)
    return out


def _link_line_unit(line: str, directory: Path, root: Path) -> LinkUnit | None:
    for _first, argv, where in recipe_commands(line, directory):
        argv, _expanded = expand_response_files(argv, where, root)
        unit = link_unit_from_argv(argv, where, DEFAULT_REDACTION)
        if unit is not None:
            # Two subdirectories spell the same relative object name; one
            # build-wide spelling is what lets an input match its producer.
            unit.output = _root_relative(unit.output, str(where), root)
            unit.inputs = [_root_relative(i, str(where), root) for i in unit.inputs]
            unit.id = f"link://{unit.output}"
            return unit
    return None


# -- joining ------------------------------------------------------------------


def _join(root: Path, ev: BuildEvidence, tree: BuildEvidence) -> None:
    known = {t.id for t in tree.targets}
    objects = {id(u): _object_path(u, root) for u in ev.compile_units}
    by_dir = _meson_object_dirs(tree.targets)
    by_source = _unique_source_owner(tree.targets)
    for unit in ev.compile_units:
        obj = objects[id(unit)]
        if obj and not unit.output:
            unit.output = obj
        if unit.target_id:
            continue
        unit.target_id = (
            _cmake_target(obj)
            or by_dir.get(os.path.dirname(obj), "")
            or by_source.get(_project_path(unit.directory, unit.source), "")
        )
        if known and unit.target_id not in known:
            unit.target_id = ""
    if not known:
        tree.targets = _targets_from_objects(ev.compile_units)
    _name_link_targets(ev.compile_units, tree)
    compilers = {tc.language: tc.id for tc in tree.toolchains}
    for unit in ev.compile_units:
        unit.compiler = unit.compiler or compilers.get(unit.language, "")
    ev.merge(tree)


def _cmake_target(obj: str) -> str:
    m = _CMAKE_OBJECT_DIR_RE.match(obj)
    return f"target://{m['name']}" if m else ""


def _meson_object_dirs(targets: list[Target]) -> dict[str, str]:
    """Meson compiles each target's objects into ``<output file>.p/``."""
    return {
        f"{normalize_source_path(output)}.p": t.id
        for t in targets
        if t.build_system == "meson"
        for output in t.outputs
    }


def _unique_source_owner(targets: list[Target]) -> dict[str, str]:
    """Absolute source to its target, for sources exactly one target compiles."""
    owners: dict[str, set[str]] = {}
    for t in targets:
        for source in t.source_files:
            path = _project_path("", source)
            if _is_absolute(path):
                owners.setdefault(path, set()).add(t.id)
    return {s: next(iter(ids)) for s, ids in owners.items() if len(ids) == 1}


def _targets_from_objects(units: list[CompileUnit]) -> list[Target]:
    """Targets recovered from object directories alone."""
    targets: dict[str, Target] = {}
    for unit in units:
        if unit.target_id:
            target = targets.setdefault(
                unit.target_id,
                Target(
                    id=unit.target_id,
                    name=unit.target_id.removeprefix("target://"),
                    kind=TargetKind.OBJECT_LIBRARY,
                    build_system="cmake",
                    confidence=Confidence.REDUCED,
                ),
            )
            target.source_files.append(unit.source)
    return list(targets.values())


def _name_link_targets(units: list[CompileUnit], tree: BuildEvidence) -> None:
    """Give each link unit its target, and recovered targets their link facts."""
    owner_of_object = {
        normalize_source_path(u.output): u.target_id
        for u in units
        if u.output and u.target_id
    }
    by_id = {t.id: t for t in tree.targets}
    owner_of_output = {
        normalize_source_path(o): t.id for t in tree.targets for o in t.outputs
    }
    for link in tree.link_units:
        if not link.target_id:
            link.target_id = owner_of_output.get(
                normalize_source_path(link.output), ""
            ) or next(
                (
                    owner
                    for i in link.inputs
                    if (owner := owner_of_object.get(normalize_source_path(i)))
                ),
                "",
            )
        target = by_id.get(link.target_id)
        if target is not None and target.confidence is Confidence.REDUCED:
            target.kind = _KIND_BY_LINK.get(link.kind, TargetKind.UNKNOWN)
            target.outputs.append(link.output)
            owner_of_output[normalize_source_path(link.output)] = target.id
    for link in tree.link_units:
        target = by_id.get(link.target_id)
        if target is None or target.confidence is not Confidence.REDUCED:
            continue
        for i in link.inputs:
            key = normalize_source_path(i)
            dep = owner_of_object.get(key) or owner_of_output.get(key, "")
            if dep and dep != target.id and dep not in target.dependencies:
                target.dependencies.append(dep)
