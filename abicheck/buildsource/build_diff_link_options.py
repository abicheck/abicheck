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
"""Link options of the build-evidence diff that change a library's behavior.

The export map and SONAME have their own finding (:mod:`.build_diff_export_policy`).
The options here decide which runtime copy a library carries, which symbols of
the archives it links stay visible, how its own calls bind, and which hardening
the image has. A static C++ runtime also explains symbols that appear or vanish
in the artifact diff with no source change.
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import PurePosixPath

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.link_facts import linker_tokens, normalize_source_path
from .adapters.adapter_shared import _is_msvc_command
from .adapters.link_commands import is_msvc_linker, output_from_argv
from .build_diff_export_policy import is_absolute, output_name
from .build_evidence import BuildEvidence, CompileUnit, LinkUnit
from .target_members import Members, split_library_units

__all__ = ["diff_link_options", "link_options"]

_SANITIZERS = ("san", "asan", "hwasan", "lsan", "tsan", "ubsan")
#: Option to ``(key, value)``. A later one with the same key replaces it. Long
#: linker options are listed with one dash; the linker takes two as well.
_GNU_SWITCHES: dict[str, tuple[str, str]] = {
    "-static-libstdc++": ("-static-libstdc++", "on"),
    "-static-libgcc": ("-static-libgcc", "on"),
    "-shared-libgcc": ("-static-libgcc", "off"),
    "-static-intel": ("-static-intel", "on"),
    "-shared-intel": ("-static-intel", "off"),
    # A sanitizer run-time library inside the library, or one the program shares.
    **{f"-static-lib{name}": (f"-static-lib{name}", "on") for name in _SANITIZERS},
    "-shared-libsan": ("-static-libsan", "off"),
    "-shared-libasan": ("-static-libsan", "off"),
    "-qopenmp-link=static": ("-qopenmp-link", "static"),
    "-qopenmp-link=dynamic": ("-qopenmp-link", "dynamic"),
    "-Bsymbolic": ("-Bsymbolic", "all"),
    "-Bsymbolic-functions": ("-Bsymbolic", "functions"),
    "-Bsymbolic-non-weak": ("-Bsymbolic", "non-weak"),
    "-Bsymbolic-non-weak-functions": ("-Bsymbolic", "non-weak-functions"),
    "-Bno-symbolic": ("-Bsymbolic", "off"),
    "-gc-sections": ("--gc-sections", "on"),
    "-no-gc-sections": ("--gc-sections", "off"),
}
#: Options with a value, joined by ``=`` or in the next argument.
_GNU_VALUES = ("-exclude-libs", "-hash-style", "-icf")
#: ``-z`` keywords that cancel each other.
_Z_PAIRS = {
    "lazy": ("-z now", "off"),
    "now": ("-z now", "on"),
    "norelro": ("-z relro", "off"),
    "relro": ("-z relro", "on"),
    "execstack": ("-z execstack", "on"),
    "noexecstack": ("-z execstack", "off"),
}
#: What the drivers do when none of the switches above is given.
_DEFAULTS = {
    "-static-libgcc": "off",
    "-static-libstdc++": "off",
    "-static-intel": "off",
    "-qopenmp-link": "dynamic",
    "-Bsymbolic": "off",
    "--gc-sections": "off",
    "/LTCG": "off",
    "/GUARD:CF": "off",
    "/CETCOMPAT": "off",
    "/DYNAMICBASE": "on",
    "/NXCOMPAT": "on",
    "/HIGHENTROPYVA": "on",
    "/LARGEADDRESSAWARE": "on",
}
#: Off by default when the image is 32-bit.
_64_BIT_DEFAULTS = frozenset({"/HIGHENTROPYVA", "/LARGEADDRESSAWARE"})
#: ``link.exe`` switches with an on and an off (``:NO``) spelling.
_MSVC_SWITCHES = frozenset(
    {"/DYNAMICBASE", "/NXCOMPAT", "/CETCOMPAT", "/HIGHENTROPYVA", "/LARGEADDRESSAWARE"}
)
#: These decide whether a consumer can replace a symbol the library calls.
_INTERPOSITION_KEYS = frozenset({"-Bsymbolic"})
#: A command that runs the linker itself and not a compiler driver.
_LINKER = re.compile(r"(?:^|[/\\-])(?:ld(?:\.\w+)?|ld64|lld|mold|wild)$")
#: The version in a library name: ``libx.so.1.2``, ``libx.1.dylib``, ``libx-1.2.so``.
_VERSION = re.compile(
    r"(?<=\.so)(?:\.\d+)+$|[-._]\d+(?:\.\d+)*(?=\.(?:so(?:\.\d+)*|dylib|dll)$)"
)
#: The parts of a file path, the last one first.
_Path = tuple[str, ...]
#: Options that only ``link.exe`` has. The CMake File API records a link step as
#: its fragments, without the program.
_MSVC_LINK_OPTION = re.compile(
    r"[/-](?:machine|incremental|ltcg|guard|dynamicbase|nxcompat|cetcompat|subsystem|"
    r"highentropyva|largeaddressaware|opt|manifest|implib)(?::.*)?",
    re.IGNORECASE,
)
_SHARED_FLAGS = frozenset({"-shared", "-dynamiclib", "/LD", "/LDd"})
_COMPILE_ONLY = frozenset({"-c", "-S", "-E", "/c"})
#: ``cl`` options that preprocess or check only, so that ``/LD`` links nothing.
_CL_NO_LINK = frozenset({"/E", "/EP", "/P", "/Zs", "-EP", "-P", "-Zs"})


def link_options(argv: list[str]) -> dict[str, str]:
    """The options in effect on one link command, keyed as they are reported."""
    if is_msvc_linker(argv) or _msvc_link_at(argv) or _is_msvc_fragments(argv):
        found = _msvc_options(argv)
    else:
        found = _gnu_options(linker_tokens(_without_driver_prefix_options(argv)))
    options: dict[str, str] = {}
    libraries: set[str] = set()
    for key, value in found:
        if key == "--exclude-libs":  # each one adds to the list
            libraries |= {v for v in value.replace(":", ",").split(",") if v}
            value = ", ".join(sorted(libraries))
        options[key] = value
    defaults = dict(_DEFAULTS)
    if any(arg[1:].upper() in ("MACHINE:X86", "MACHINE:ARM") for arg in argv):
        defaults.update(dict.fromkeys(_64_BIT_DEFAULTS, "off"))
    return {k: v for k, v in options.items() if defaults.get(k) != v}


def _is_msvc_fragments(argv: list[str]) -> bool:
    return argv[:1] != [] and any(
        _MSVC_LINK_OPTION.fullmatch(arg) and arg.startswith("/") for arg in argv
    )


def _without_driver_prefix_options(argv: list[str]) -> list[str]:
    """*argv* less the ``-Bsymbolic`` a compiler driver reads as ``-B <dir>``.

    GCC, Clang and icpx pass it to the linker only behind ``-Wl,`` or ``-Xlinker``.
    """
    if not argv or _LINKER.search(argv[0]):
        return argv
    return [
        arg
        for before, arg in zip(["", *argv], argv)
        if before == "-Xlinker" or not arg.startswith(("-Bsymbolic", "-Bno-symbolic"))
    ]


def _gnu_options(tokens: list[str]) -> Iterator[tuple[str, str]]:
    for i, token in enumerate(tokens):
        following = tokens[i + 1] if i + 1 < len(tokens) else ""
        spelled = token[1:] if token.startswith("--") else token
        if spelled in _GNU_SWITCHES:
            yield _GNU_SWITCHES[spelled]
            continue
        keyword = following if token == "-z" else token[2:]
        if token.startswith("-z") and keyword:
            name, _, value = keyword.partition("=")
            yield _Z_PAIRS.get(keyword, (f"-z {name}", value or "on"))
            continue
        name, joined, value = spelled.partition("=")
        if name in _GNU_VALUES and (joined or following):
            yield f"-{name}", value if joined else following
    if "-static-openmp" in tokens:  # wins over -qopenmp-link= in either order
        yield "-qopenmp-link", "static"


def _msvc_options(argv: Iterable[str]) -> Iterator[tuple[str, str]]:
    for arg in argv:
        if len(arg) < 2 or arg[0] not in "/-":
            continue
        name, _, value = ("/" + arg[1:].upper()).partition(":")
        if name in _MSVC_SWITCHES:
            yield name, "off" if value == "NO" else "on"
        elif name == "/LTCG":
            yield name, "off" if value == "OFF" else "on"
        elif name == "/GUARD":
            for part in value.split(","):
                kind = part.removeprefix("NO")
                off = part != kind
                yield f"/GUARD:{kind or 'CF'}", "off" if off else "on"
        elif name == "/OPT":
            for part in value.split(","):
                kind = part.removeprefix("NO")
                yield f"/OPT:{kind.partition('=')[0]}", "off" if part != kind else "on"


def _links_itself(unit: CompileUnit) -> bool:
    """A command that compiles one source straight into a shared library."""
    argv = set(unit.argv)
    if argv & _COMPILE_ONLY:
        return False
    if _makes_dll(unit.argv):
        return not argv & _CL_NO_LINK
    return bool(argv & _SHARED_FLAGS)


def _makes_dll(argv: list[str]) -> bool:
    """``cl /LD``. A GNU driver reads ``-LD`` as the library directory ``D``."""
    if {"/LD", "/LDd"} & set(argv):
        return True
    return bool({"-LD", "-LDd"} & set(argv)) and _is_msvc_command(argv)


def _msvc_link_at(argv: list[str]) -> int:
    """Where the linker options of a ``cl`` command start, 0 for no such command."""
    if "/link" in argv:
        return argv.index("/link")
    return argv.index("-link") if "-link" in argv and _is_msvc_command(argv) else 0


def _linked_file(unit: CompileUnit) -> str:
    """The library a command that compiles and links writes.

    ``cl`` names it with ``/OUT:`` after ``/link``, else with ``/Fe``, else after
    its first source. ``/Fo``, which the unit may record as its output, names the
    object file. A GNU driver without ``-o`` writes ``a.out``.
    """
    argv = unit.argv
    if not _makes_dll(argv):
        return unit.output or output_from_argv(argv) or "a.out"
    split = _msvc_link_at(argv) or len(argv)
    named = [a[5:] for a in argv[split:] if a[1:5].upper() == "OUT:"]
    for i, arg in enumerate(argv[:split]):
        if not named and arg[1:3] == "Fe" and arg[0] in "/-":
            named = [arg[3:].removeprefix(":") or "".join(argv[i + 1 : i + 2])]
    if named and named[-1]:
        name = named[-1]
        return (
            name if PurePosixPath(normalize_source_path(name)).suffix else f"{name}.dll"
        )
    return f"{PurePosixPath(normalize_source_path(unit.source)).stem}.dll"


def _library_links(ev: BuildEvidence) -> list[tuple[LinkUnit, bool]]:
    """Every command that writes a shared library, and whether it is the analyzed one."""
    members = Members(ev, set(ev.library_targets)) if ev.library_targets else None
    links: list[tuple[LinkUnit, bool]] = []
    by_target: dict[str, int] = {}
    for unit in ev.link_units:
        if unit.kind != "shared_library" or not unit.linker_argv:
            continue
        own = members is None or members.owns_link(unit)
        known = by_target.get(unit.target_id) if unit.target_id else None
        if known is None:
            by_target[unit.target_id] = len(links)
            links.append((unit, own))
        elif len(unit.linker_argv) > len(links[known][0].linker_argv):
            # One target recorded twice: the whole command and its fragments.
            links[known] = (unit, own)
    written: dict[str, list[_Path]] = {}
    for link, _ in links:
        written.setdefault(output_name(link), []).append(_path(link))
    for units, own in zip(split_library_units(ev), (True, False)):
        for source in units:
            if not _links_itself(source):
                continue
            output = _linked_file(source)
            link = LinkUnit(
                id=f"link://{output}", output=output, directory=source.directory
            )
            link.linker_argv = list(source.argv)
            same_name = written.setdefault(output_name(link), [])
            path = _path(link)
            # The link step may record only the end of the path.
            if not any(all(a == b for a, b in zip(path, p)) for p in same_name):
                same_name.append(path)
                links.append((link, own))
    return links


def _path(unit: LinkUnit) -> _Path:
    """The parts of the file *unit* writes, the name first."""
    output = normalize_source_path(unit.output)
    if unit.directory and not is_absolute(output):
        output = f"{normalize_source_path(unit.directory)}/{output}"
    return PurePosixPath(posixpath.normpath(output)).parts[::-1]


def _unversioned(path: _Path) -> _Path:
    return (_VERSION.sub("", path[0]), *path[1:])


_Libraries = list[tuple[_Path, LinkUnit]]


def _twins(
    old: _Libraries, new: _Libraries, depth: int = 0
) -> Iterator[tuple[LinkUnit, LinkUnit]]:
    """Pairs whose paths end alike, for as many parts as it takes to tell the
    libraries of one name apart. Two checkouts share no absolute path."""
    if not old or not new:
        return
    exhausted = all(len(path) <= depth for path, _ in (*old, *new))
    if exhausted or (depth and len(old) == len(new) == 1):
        yield from ((o, n) for (_, o), (_, n) in zip(old, new))
        return
    groups: dict[str, tuple[_Libraries, _Libraries]] = {}
    for side, libraries in enumerate((old, new)):
        for path, unit in libraries:
            part = path[depth] if len(path) > depth else ""
            groups.setdefault(part, ([], []))[side].append((path, unit))
    for olds, news in groups.values():
        yield from _twins(olds, news, depth + 1)


def _pairs(old: list[LinkUnit], new: list[LinkUnit]) -> list[tuple[LinkUnit, LinkUnit]]:
    """The same library on both sides: by target, by path, by path less version."""
    by_target = {u.target_id: u for u in reversed(new) if u.target_id}
    matched = [(o, by_target.pop(o.target_id)) for o in old if o.target_id in by_target]
    for key in (_path, lambda unit: _unversioned(_path(unit))):
        taken = {id(unit) for pair in matched for unit in pair}
        olds, news = (
            [(key(u), u) for u in side if id(u) not in taken and u.output]
            for side in (old, new)
        )
        matched += [
            (o, n)
            for o, n in _twins(olds, news)
            # Without a version to remove, the first pass told them apart.
            if key is _path or output_name(o) != output_name(n)
        ]
    return matched


def diff_link_options(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """One finding per link option that differs between the two builds.

    A library only one side links has nothing to be compared with, so it adds
    no finding here.
    """
    before, after = _library_links(old), _library_links(new)
    matched = _pairs([u for u, _ in before], [u for u, _ in after])
    names = Counter(output_name(new_unit) for _, new_unit in matched)
    own_ids = {id(unit) for unit, own in (*before, *after) if own}
    changes: list[Change] = []
    for old_unit, new_unit in matched:
        own = id(old_unit) in own_ids or id(new_unit) in own_ids
        name = output_name(new_unit)
        if names[name] > 1:
            name = "/".join(_path(new_unit)[1:2]) + "/" + name
        suffix = "" if len(matched) == 1 else f"@{name}"
        ours, theirs = (link_options(u.linker_argv) for u in (old_unit, new_unit))
        for key in sorted(set(ours) | set(theirs)):
            ov, nv = ours.get(key), theirs.get(key)
            if ov == nv:
                continue
            risky = own and key in _INTERPOSITION_KEYS
            verb = "added" if ov is None else "removed" if nv is None else "changed"
            changes.append(
                Change(
                    kind=(
                        ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED
                        if risky
                        else ChangeKind.BUILD_CONTEXT_CHANGED
                    ),
                    symbol=f"link-option:{key}{suffix}",
                    description=f"Link option {key!r} {verb}: {ov!r} -> {nv!r}",
                    old_value=ov,
                    new_value=nv,
                )
            )
    return changes
