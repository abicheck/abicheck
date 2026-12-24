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

"""Meson introspection adapter: targets, link flags and compilers.

``meson setup`` writes ``<build>/meson-info/intro-*.json`` next to the compile
database, so a configured Meson tree already states its target graph. Reading
it is pure on-disk JSON (ADR-028 D6): no build, no ``meson`` run.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from ...model.link_facts import export_policy_from_argv
from ..build_evidence import (
    BuildEvidence,
    Confidence,
    Generator,
    LinkUnit,
    Target,
    TargetKind,
    Toolchain,
)
from ..redaction import DEFAULT_REDACTION, RedactionPolicy
from .link_flags import stamp_export_map_digests

_INFO_DIR = "meson-info"

_KIND_BY_TYPE: dict[str, TargetKind] = {
    "executable": TargetKind.EXECUTABLE,
    "static library": TargetKind.STATIC_LIBRARY,
    "shared library": TargetKind.SHARED_LIBRARY,
    "shared module": TargetKind.SHARED_LIBRARY,
}

_LANGUAGES = {"c": "C", "cpp": "CXX", "objc": "OBJC", "objcpp": "OBJCXX"}

#: Meson compiler ids spelled the way every other source of toolchain facts
#: (CMake, ``DW_AT_producer``) spells them.
_COMPILER_IDS = {
    "gcc": "GNU",
    "clang": "Clang",
    "clang-cl": "Clang",
    "msvc": "MSVC",
    "intel-llvm": "IntelLLVM",
    "intel-llvm-cl": "IntelLLVM",
}


def has_meson_info(build_dir: Path) -> bool:
    """Whether *build_dir* is a configured Meson build directory."""
    return (build_dir / _INFO_DIR / "intro-targets.json").is_file()


class MesonIntroAdapter:
    """Normalize ``meson-info/`` into targets, link units and toolchains.

    Compile units are left to the compile database Meson writes beside it.
    """

    name = "meson_intro"

    def __init__(
        self, build_dir: Path | str, *, redaction: RedactionPolicy | None = None
    ) -> None:
        self.build_dir = Path(build_dir)
        self.redaction = redaction or DEFAULT_REDACTION

    def collect(self) -> BuildEvidence:
        ev = BuildEvidence()
        raw = self._read("intro-targets.json")
        if not isinstance(raw, list):
            ev.diagnostics.append(
                f"meson_intro: no readable {_INFO_DIR}/intro-targets.json in "
                f"{self.redaction.path(str(self.build_dir))}"
            )
            return ev
        info = self._read("meson-info.json")
        version = _dict(_dict(info).get("meson_version")).get("full", "")
        ev.generators.append(Generator(kind="meson", version=str(version)))
        targets = [t for t in raw if isinstance(t, dict)]
        names = _unique_names(targets)
        for item in targets:
            kind = _KIND_BY_TYPE.get(str(item.get("type", "")))
            if kind is None:
                continue  # custom/run/alias targets compile nothing
            target = self._target(item, kind, names)
            ev.targets.append(target)
            link = self._link_unit(item, target)
            if link is not None:
                ev.link_units.append(link)
        self._collect_toolchains(ev)
        stamp_export_map_digests(ev.link_units, [self.build_dir])
        return ev

    def _read(self, name: str) -> Any:
        try:
            with (self.build_dir / _INFO_DIR / name).open(encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def _relative(self, path: str) -> str:
        """*path* relative to the build dir, the spelling its commands use."""
        try:
            rel = os.path.relpath(path, self.build_dir) if os.path.isabs(path) else path
        except ValueError:  # another Windows drive
            rel = path
        return self.redaction.path(path if rel.startswith("..") else rel)

    def _target(
        self, item: dict[str, Any], kind: TargetKind, names: dict[str, str]
    ) -> Target:
        sources = [
            self.redaction.path(str(s))
            for group in _dicts(item.get("target_sources"))
            for key in ("sources", "generated_sources")
            for s in group.get(key) or []
        ]
        target_id = str(item.get("id", ""))
        return Target(
            id=f"target://{names[target_id]}",
            name=str(item.get("name", "")),
            kind=kind,
            build_system="meson",
            source_files=sources,
            outputs=[self._relative(str(f)) for f in item.get("filename") or []],
            dependencies=[
                f"target://{names[str(d)]}"
                for d in item.get("depends") or []
                if str(d) in names
            ],
            confidence=Confidence.HIGH,
        )

    def _link_unit(self, item: dict[str, Any], target: Target) -> LinkUnit | None:
        argv = [
            str(a)
            for group in _dicts(item.get("target_sources"))
            if "linker" in group
            for key in ("linker", "parameters")
            for a in group.get(key) or []
        ]
        if (
            not argv
            or not target.outputs
            or target.kind not in (TargetKind.SHARED_LIBRARY, TargetKind.EXECUTABLE)
        ):
            return None
        export_map, soname = export_policy_from_argv(argv)
        return LinkUnit(
            id=f"link://{target.outputs[0]}",
            target_id=target.id,
            output=target.outputs[0],
            kind=target.kind.value,
            linker_argv=self.redaction.argv(argv),
            version_script=self.redaction.path(export_map) if export_map else "",
            soname=soname,
            directory=self.redaction.path(str(self.build_dir)),
        )

    def _collect_toolchains(self, ev: BuildEvidence) -> None:
        host = _dict(_dict(self._read("intro-compilers.json")).get("host"))
        for lang, compiler in sorted(host.items()):
            if lang not in _LANGUAGES or not isinstance(compiler, dict):
                continue
            raw_id = str(compiler.get("id", ""))
            compiler_id = _COMPILER_IDS.get(raw_id, raw_id)
            exelist = compiler.get("exelist") or [""]
            ev.toolchains.append(
                Toolchain(
                    id=f"toolchain://{compiler_id}-{_LANGUAGES[lang]}".lower(),
                    path=self.redaction.path(str(exelist[-1])),
                    compiler_id=compiler_id,
                    version=str(compiler.get("version", "")),
                    language=_LANGUAGES[lang],
                )
            )


def _unique_names(targets: list[dict[str, Any]]) -> dict[str, str]:
    """Meson target id to the name its ``target://`` id uses.

    The plain name reads best and survives a rebuild elsewhere, but Meson allows
    one name for both a library and a program (or in two subdirectories); those
    keep Meson's own id.
    """
    counts: dict[str, int] = {}
    for t in targets:
        name = str(t.get("name", ""))
        counts[name] = counts.get(name, 0) + 1
    return {
        str(t.get("id", "")): (
            str(t.get("name", ""))
            if counts[str(t.get("name", ""))] == 1
            else str(t.get("id", ""))
        )
        for t in targets
    }


def _dict(raw: Any) -> dict[str, Any]:
    return raw if isinstance(raw, dict) else {}


def _dicts(raw: Any) -> list[dict[str, Any]]:
    return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []
