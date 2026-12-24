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

"""CMake File API adapter (ADR-029 D4).

Reads the CMake File API *reply* directory
(``<build>/.cmake/api/v1/reply/``) — never parses ``CMakeLists.txt``. The
codemodel gives the target graph; ``fileSets`` give public/private header
intent; ``toolchains`` give compiler provenance; each target's ``link`` and
``compileGroups`` give its link flags and compile commands. This is pure
on-disk JSON reading: no build, no execution (ADR-028 D6).

The reply directory is produced when a *query* file exists before configure
(e.g. ``<build>/.cmake/api/v1/query/codemodel-v2``). abicheck writes the query
only into the out-of-tree build dir it configures itself
(:func:`write_file_api_query`); for any other tree it reads a reply an IDE or
an earlier run left there, and ``collect`` returns empty evidence with a
diagnostic when there is none. Paths are reported as CMake wrote them (relative
to ``source_root``, or to ``build_root`` for outputs); ``build_tree_facts`` joins
them with the compile database of the same directory.

``collect`` leaves ``compile_units`` empty by default because a compile DB,
when the generator writes one, holds the exact commands. The Visual Studio and
Xcode generators write none, so :meth:`CMakeFileApiAdapter.compile_units`
rebuilds the commands from the compile groups for them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..._compiler_options import split_command_line
from ...model.link_facts import export_policy_from_argv
from ..build_evidence import (
    BuildEvidence,
    CompileUnit,
    Confidence,
    Generator,
    LinkUnit,
    Target,
    TargetKind,
    Toolchain,
)
from ..redaction import DEFAULT_REDACTION, RedactionPolicy
from .link_flags import stamp_export_map_digests
from .unit_from_argv import compile_unit_from_argv

# CMake target type → normalized TargetKind.
_KIND_BY_TYPE: dict[str, TargetKind] = {
    "EXECUTABLE": TargetKind.EXECUTABLE,
    "STATIC_LIBRARY": TargetKind.STATIC_LIBRARY,
    "SHARED_LIBRARY": TargetKind.SHARED_LIBRARY,
    "MODULE_LIBRARY": TargetKind.SHARED_LIBRARY,
    "OBJECT_LIBRARY": TargetKind.OBJECT_LIBRARY,
    "INTERFACE_LIBRARY": TargetKind.INTERFACE,
}

_REPLY_REL = Path(".cmake/api/v1/reply")
_QUERY_REL = Path(".cmake/api/v1/query")

#: Target types whose own link step writes a library or program.
_LINKED_KINDS: dict[TargetKind, str] = {
    TargetKind.SHARED_LIBRARY: "shared_library",
    TargetKind.EXECUTABLE: "executable",
}


def write_file_api_query(build_dir: Path) -> None:
    """Ask the next CMake configure of *build_dir* for a File API reply."""
    query = build_dir / _QUERY_REL
    query.mkdir(parents=True, exist_ok=True)
    for kind in ("codemodel-v2", "toolchains-v1"):
        (query / kind).touch()


def has_file_api_reply(build_dir: Path) -> bool:
    """Whether *build_dir* holds a readable File API reply index."""
    return any((build_dir / _REPLY_REL).glob("index-*.json"))


class CMakeFileApiAdapter:
    """Normalize a CMake File API reply into :class:`BuildEvidence`."""

    name = "cmake_file_api"

    def __init__(
        self,
        build_dir: Path | str,
        *,
        redaction: RedactionPolicy | None = None,
    ) -> None:
        self.build_dir = Path(build_dir)
        self.reply_dir = self.build_dir / _REPLY_REL
        self.redaction = redaction or DEFAULT_REDACTION

    def collect(self) -> BuildEvidence:
        ev = BuildEvidence()
        if not self.reply_dir.is_dir():
            ev.diagnostics.append(
                f"cmake_file_api: no reply directory at {self.reply_dir} "
                "(query not registered before configure); skipping"
            )
            return ev

        index = self._load_index()
        if index is None:
            ev.diagnostics.append("cmake_file_api: no index-*.json in reply directory")
            return ev

        objects = _objects_by_kind(index)
        self._collect_generator(index, ev)
        self._collect_toolchains(objects.get("toolchains"), ev)
        self._collect_codemodel(objects.get("codemodel"), ev)
        stamp_export_map_digests(ev.link_units, [self.build_dir])
        return ev

    def compile_units(self) -> list[CompileUnit]:
        """The compile commands of every target, rebuilt from its compile groups."""
        index = self._load_index()
        objects = _objects_by_kind(index) if index is not None else {}
        model = self._load_object(objects.get("codemodel"))
        if model is None:
            return []
        toolchains = self._load_object(objects.get("toolchains")) or {}
        compilers = {
            str(tc.get("language", "")): str(_dict(tc.get("compiler")).get("path", ""))
            for tc in _dicts(toolchains.get("toolchains"))
        }
        source_root = Path(str(_dict(model.get("paths")).get("source", ".")))
        units: dict[str, CompileUnit] = {}
        for detail in self._target_details(model):
            for unit in self._units_of_target(detail, compilers, source_root):
                units.setdefault(unit.id, unit)
        return list(units.values())

    def _units_of_target(
        self, detail: dict[str, Any], compilers: dict[str, str], source_root: Path
    ) -> list[CompileUnit]:
        sources = _dicts(detail.get("sources"))
        units: list[CompileUnit] = []
        for group in _dicts(detail.get("compileGroups")):
            language = str(group.get("language", ""))
            argv = [compilers.get(language) or "c++"]
            argv += _split_fragments(group.get("compileCommandFragments"))
            argv += [f"-D{d.get('define', '')}" for d in _dicts(group.get("defines"))]
            for inc in _dicts(group.get("includes")):
                flag = "-isystem" if inc.get("isSystem") else "-I"
                argv += [flag, str(inc.get("path", ""))]
            for i in group.get("sourceIndexes", []):
                if not isinstance(i, int) or not 0 <= i < len(sources):
                    continue
                source = str(source_root / str(sources[i].get("path", "")))
                units.append(
                    compile_unit_from_argv(
                        [*argv, "-c", source],
                        source,
                        self.build_dir,
                        self.redaction,
                        target_id=f"target://{detail.get('name', '')}",
                    )
                )
        return units

    # -- index --------------------------------------------------------------

    def _load_index(self) -> dict[str, Any] | None:
        candidates = sorted(self.reply_dir.glob("index-*.json"))
        if not candidates:
            return None
        return _read(candidates[-1])  # latest by lexical (timestamped) name

    def _load_object(self, ref: dict[str, Any] | None) -> dict[str, Any] | None:
        return self._ref(str(ref.get("jsonFile", ""))) if ref else None

    def _target_details(self, model: dict[str, Any]) -> list[dict[str, Any]]:
        """Every target's detail object, across configurations."""
        details: list[dict[str, Any]] = []
        for config in _dicts(model.get("configurations")):
            for target_ref in _dicts(config.get("targets")):
                detail = self._ref(str(target_ref.get("jsonFile", "")))
                if detail is not None:
                    details.append(detail)
        return details

    def _ref(self, json_file: str) -> dict[str, Any] | None:
        if not json_file:
            return None
        path = self.reply_dir / json_file
        return _read(path) if path.is_file() else None

    # -- generator ----------------------------------------------------------

    def _collect_generator(self, index: dict[str, Any], ev: BuildEvidence) -> None:
        cmake = index.get("cmake", {})
        gen = cmake.get("generator", {})
        ev.generators.append(
            Generator(
                kind="cmake",
                version=str(cmake.get("version", {}).get("string", "")),
                generator=str(gen.get("name", "")),
            )
        )

    # -- toolchains ---------------------------------------------------------

    def _collect_toolchains(
        self, ref: dict[str, Any] | None, ev: BuildEvidence
    ) -> None:
        obj = self._load_object(ref)
        if obj is None:
            return
        for tc in _dicts(obj.get("toolchains")):
            compiler = _dict(tc.get("compiler"))
            implicit = _dict(compiler.get("implicit"))
            lang = str(tc.get("language", ""))
            ev.toolchains.append(
                Toolchain(
                    id=f"toolchain://{compiler.get('id', 'unknown')}-{lang}".lower(),
                    path=self.redaction.path(str(compiler.get("path", ""))),
                    compiler_id=str(compiler.get("id", "")),
                    version=str(compiler.get("version", "")),
                    language=lang,
                    implicit_include_dirs=self._paths(
                        implicit.get("includeDirectories")
                    ),
                    implicit_link_dirs=self._paths(implicit.get("linkDirectories")),
                    target_triple=str(compiler.get("target", "")),
                )
            )

    # -- codemodel ----------------------------------------------------------

    def _collect_codemodel(self, ref: dict[str, Any] | None, ev: BuildEvidence) -> None:
        obj = self._load_object(ref)
        if obj is None:
            return
        roots = _dict(obj.get("paths"))
        ev.source_root = self.redaction.path(str(roots.get("source", "")))
        ev.build_root = self.redaction.path(str(roots.get("build", "")))
        generated: set[str] = set()
        seen: set[str] = set()
        for detail in self._target_details(obj):
            target = self._target_from_detail(detail)
            generated.update(
                self.redaction.path(str(src.get("path", "")))
                for src in _dicts(detail.get("sources"))
                if src.get("isGenerated") and not _is_rule_stamp(src)
            )
            # A multi-config generator lists each target once per configuration.
            if target.id in seen:
                continue
            seen.add(target.id)
            ev.targets.append(target)
            link = self._link_unit(detail, target)
            if link is not None:
                ev.link_units.append(link)
        ev.generated_files = sorted(generated - {""})

    def _link_unit(self, detail: dict[str, Any], target: Target) -> LinkUnit | None:
        """The target's link step as far as the codemodel states it.

        The codemodel lists the project's own link flags but not the ones CMake
        adds, so ``soname`` stays empty here unless the project passed it; the
        generator's link command (``link.txt``, ``ninja -t compdb``) has it.
        """
        link = detail.get("link")
        kind = _LINKED_KINDS.get(target.kind)
        if not isinstance(link, dict) or kind is None or not target.outputs:
            return None
        argv = _split_fragments(link.get("commandFragments"))
        export_map, soname = export_policy_from_argv(argv)
        output = _primary_output(detail, target)
        return LinkUnit(
            id=f"link://{output}",
            target_id=target.id,
            output=output,
            kind=kind,
            linker_argv=self.redaction.argv(argv),
            version_script=self.redaction.path(export_map) if export_map else "",
            soname=soname,
            directory=self.redaction.path(str(self.build_dir)),
        )

    def _paths(self, raw: Any) -> list[str]:
        """Directory paths; CMake writes strings, early drafts used objects."""
        if not isinstance(raw, list):
            return []
        paths = [d.get("path", "") if isinstance(d, dict) else d for d in raw]
        return [self.redaction.path(str(p)) for p in paths if p]

    def _target_from_detail(self, detail: dict[str, Any]) -> Target:
        name = str(detail.get("name", ""))
        kind = _KIND_BY_TYPE.get(str(detail.get("type", "")), TargetKind.UNKNOWN)
        outputs = [
            self.redaction.path(str(a.get("path", "")))
            for a in detail.get("artifacts", [])
        ]
        deps = [
            f"target://{str(d.get('id', '')).split('::', 1)[0]}"
            for d in detail.get("dependencies", [])
        ]
        public_headers, private_headers, sources = self._partition_sources(detail)
        return Target(
            id=f"target://{name}",
            name=name,
            kind=kind,
            build_system="cmake",
            source_files=sources,
            public_headers=public_headers,
            private_headers=private_headers,
            outputs=outputs,
            dependencies=deps,
            visibility=_visibility_for(public_headers, private_headers),
            confidence=Confidence.HIGH,
        )

    def _partition_sources(
        self, detail: dict[str, Any]
    ) -> tuple[list[str], list[str], list[str]]:
        """Split a target's sources into public headers, private headers, sources.

        Uses ``fileSets`` (CMake >= 3.23) for header visibility when present;
        falls back to extension heuristics otherwise.
        """
        file_sets = detail.get("fileSets", [])
        public: list[str] = []
        private: list[str] = []
        sources: list[str] = []
        for src in detail.get("sources", []):
            path = self.redaction.path(str(src.get("path", "")))
            if not path or _is_rule_stamp(src):
                continue
            fs_index = src.get("fileSetIndex")
            if isinstance(fs_index, int) and 0 <= fs_index < len(file_sets):
                fs = file_sets[fs_index]
                if str(fs.get("type", "")).upper() == "HEADERS":
                    vis = str(fs.get("visibility", "")).upper()
                    (public if vis in ("PUBLIC", "INTERFACE") else private).append(path)
                    continue
            if path.lower().endswith((".h", ".hh", ".hpp", ".hxx", ".h++")):
                private.append(path)
            else:
                sources.append(path)
        return public, private, sources


def _is_rule_stamp(src: dict[str, Any]) -> bool:
    """CMake lists a custom command as a generated ``<output>.rule`` source."""
    return bool(src.get("isGenerated")) and str(src.get("path", "")).endswith(".rule")


def _primary_output(detail: dict[str, Any], target: Target) -> str:
    """The artifact the link writes, not the import library or PDB beside it."""
    on_disk = str(detail.get("nameOnDisk", ""))
    for output in target.outputs:
        if on_disk and output.rsplit("/", 1)[-1] == on_disk:
            return output
    return target.outputs[0]


def _split_fragments(raw: Any) -> list[str]:
    """Tokens of a list of command-line fragments, each quoted for the shell."""
    tokens: list[str] = []
    for item in _dicts(raw):
        text = str(item.get("fragment", ""))
        try:
            tokens.extend(split_command_line(text))
        except ValueError:
            tokens.append(text)
    return tokens


def _objects_by_kind(index: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(obj.get("kind", "")): obj for obj in _dicts(index.get("objects"))}


def _dict(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _dicts(raw: Any) -> list[dict[str, Any]]:
    return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []


def _visibility_for(public_headers: list[str], private_headers: list[str]) -> str:
    if public_headers:
        return "public"
    if private_headers:
        return "private"
    return "unknown"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None
