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

"""``build.configure_args``: project options for abicheck's own build query.

abicheck configures a source tree with the project's defaults. A library whose
shipped build passes ``-DWITH_BIG_API=ON`` or a CMake preset then gets analyzed
under flags it is never built with. This key states those options.

The value may come from an auto-discovered ``.abicheck.yml``, which is not
trusted to name a command (ADR-032 D5). So an argument can only set an option
of the project: each build system accepts the fixed shapes below, and nothing
that would select another action, script, or directory. Setting an option gives
the config no power the build scripts beside it do not already have.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_CMAKE = re.compile(r"-D[\w.+/-]+(?::[A-Z]+)?=.*|--preset=[\w.+ -]+", re.DOTALL)
_MESON = re.compile(
    r"-D[\w.:-]+=.*|--buildtype=\w+|--(?:native|cross)-file=[^-].*", re.DOTALL
)
_BAZEL = re.compile(
    r"--(?:config|define|copt|cxxopt|conlyopt|linkopt|compilation_mode|platforms"
    r"|cpu|features)=.+|--(?:@[\w.+~-]*)?//[\w./+-]*(?::[\w./+-]+)?(?:=.*)?",
    re.DOTALL,
)
#: Make expands ``$`` in a command-line value, ``$(shell ...)`` included.
_MAKE = re.compile(r"[A-Za-z_]\w*=[^$]*")

_SHAPES: dict[str, tuple[re.Pattern[str], str]] = {
    "cmake": (_CMAKE, "-DNAME=VALUE or --preset=NAME"),
    "meson": (
        _MESON,
        "-Doption=VALUE, --buildtype=TYPE, --native-file=FILE or --cross-file=FILE",
    ),
    "bazel": (
        _BAZEL,
        "--config=NAME, --define=K=V, --copt=FLAG, --cxxopt=FLAG, --linkopt=FLAG, "
        "--compilation_mode=MODE, --platforms=LABEL or --//pkg:flag=VALUE",
    ),
    "make": (_MAKE, "NAME=VALUE without $"),
}

#: Options abicheck's own query depends on. ``MAKEFLAGS=`` would turn the dry
#: run into a build; the others would leave the query without its output.
_RESERVED = re.compile(
    r"-DCMAKE_EXPORT_COMPILE_COMMANDS\b.*|(?:MAKEFLAGS|MFLAGS|GNUMAKEFLAGS|MAKEFILES)=.*",
    re.DOTALL,
)


def configure_args_error(args: Sequence[str], system: str = "") -> str:
    """Why *args* cannot be passed to *system*'s query, or ``""``.

    Without a *system* (config load time, before detection) an argument is
    accepted when any system would take it.
    """
    shapes = [_SHAPES[system]] if system in _SHAPES else list(_SHAPES.values())
    for arg in args:
        if "\x00" in arg or "\n" in arg:
            return f"{arg!r} contains a control character"
        if _RESERVED.fullmatch(arg):
            return f"{arg!r} is set by abicheck's own build query"
        if not any(pattern.fullmatch(arg) for pattern, _ in shapes):
            allowed = "; ".join(text for _, text in shapes)
            where = f" for {system}" if system in _SHAPES else ""
            return f"{arg!r} is not a project option{where} (allowed: {allowed})"
    return ""
