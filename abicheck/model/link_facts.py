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

"""Facts a link command states, and which link step uses which file.

Pure functions over recorded argv and paths, shared by the stage that collects
build evidence and the stage that compares it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import PurePosixPath
from typing import Protocol

#: Link kinds that ship as a file of their own, unlike an archive.
_SHIPPED_KINDS = frozenset({"shared_library", "executable"})


class LinkStep(Protocol):
    """The part of a recorded link unit these functions read."""

    target_id: str
    output: str
    kind: str
    inputs: list[str]


class CompileStep(Protocol):
    """The part of a recorded compile unit these functions read."""

    target_id: str
    output: str
    source: str


def normalize_source_path(path: str) -> str:
    """Normalize a source/object path for cross-evidence matching.

    ``PurePosixPath`` (not ``Path``) so normalization is platform-independent
    — the evidence being compared may have been collected on a different OS
    than this process runs on. Strips a leading ``./`` only; deliberately
    does NOT resolve ``..`` or make the path absolute, since doing so would
    require knowing a real filesystem root this pure function has no access
    to and no need for (every path compared here already went through the
    same adapter-relative convention).
    """
    return PurePosixPath(path.replace("\\", "/")).as_posix().removeprefix("./")


def link_key(unit: LinkStep) -> str:
    """The id a link unit goes by: the target it builds, or its own output."""
    return unit.target_id or f"output://{normalize_source_path(unit.output)}"


def claimed_inputs(links: Sequence[LinkStep]) -> dict[str, set[str]]:
    """Object/source path to the shipped files that link it, through archives."""
    by_output = {normalize_source_path(u.output): u for u in links}
    claims: dict[str, set[str]] = {}
    for unit in links:
        if unit.kind not in _SHIPPED_KINDS:
            continue
        stack = [normalize_source_path(i) for i in unit.inputs]
        seen: set[str] = set()
        while stack:
            path = stack.pop()
            if path in seen:
                continue
            seen.add(path)
            claims.setdefault(path, set()).add(link_key(unit))
            nested = by_output.get(path)
            if nested is not None and nested.kind not in _SHIPPED_KINDS:
                stack.extend(normalize_source_path(i) for i in nested.inputs)
    return claims


def unit_owner_names(
    units: Iterable[CompileStep], links: Sequence[LinkStep]
) -> list[str]:
    """What each compile unit belongs to: its target, else the files linking it.

    ``""`` when the build does not say. Aligned with *units*.
    """
    claims = claimed_inputs(links)
    return [
        unit.target_id
        or ", ".join(
            sorted(
                {
                    owner.removeprefix("output://")
                    for path in (unit.output, unit.source)
                    if path
                    for owner in claims.get(normalize_source_path(path), ())
                }
            )
        )
        for unit in units
    ]


#: Options whose value is the export map, in ``--flag=FILE`` or ``--flag FILE`` form.
_EXPORT_MAP_OPTIONS = (
    "--version-script",
    "-version-script",
    "-exported_symbols_list",
    "-unexported_symbols_list",
    "-export-symbols",  # libtool
)
#: Options whose value is the library's recorded name.
_SONAME_OPTIONS = ("-soname", "--soname", "-h", "-install_name")


def linker_tokens(argv: list[str]) -> list[str]:
    """Flatten linker sub-options into individual tokens.

    ``-Wl,a,b`` groups are split on commas; bare ``-Xlinker`` markers are
    dropped so the linker arg they introduce becomes a plain token.
    """
    tokens: list[str] = []
    for arg in argv:
        if arg == "-Xlinker":
            continue
        if arg.startswith("-Wl,"):
            tokens.extend(arg[len("-Wl,") :].split(","))
        else:
            tokens.append(arg)
    return tokens


def _option_value(tokens: list[str], i: int, options: tuple[str, ...]) -> str | None:
    """The value *tokens[i]* gives one of *options* (joined or separate), or None."""
    name, joined, value = tokens[i].partition("=")
    if name not in options:
        return None
    if joined:
        return value
    return tokens[i + 1] if i + 1 < len(tokens) else None


def export_policy_from_argv(argv: list[str]) -> tuple[str, str]:
    """Extract ``(export_map, soname)`` from a link command's arguments.

    Handles the GNU/Clang spellings whether passed directly or via ``-Wl,`` /
    ``-Xlinker``, the Apple exported-symbols lists, and the MSVC/clang-cl
    module-definition file ``/DEF:FILE`` / ``/DEF FILE``. The last occurrence
    wins, as it does for the linker.
    """
    tokens = linker_tokens(argv)
    export_map = ""
    soname = ""
    for i, tok in enumerate(tokens):
        upper = tok.upper()
        if (value := _option_value(tokens, i, _EXPORT_MAP_OPTIONS)) is not None:
            export_map = value
        elif (value := _option_value(tokens, i, _SONAME_OPTIONS)) is not None:
            soname = value
        elif upper.startswith("/DEF:"):  # not /DEFAULTLIB:
            export_map = tok.split(":", 1)[1]
        elif upper == "/DEF" and i + 1 < len(tokens):
            export_map = tokens[i + 1]
    return export_map, soname
