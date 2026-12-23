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

"""Build options that change generated code and not the ABI contract.

The optimization level and the ``-f`` switches outside the ABI-relevant set
explain why two builds of one source differ (inlining, folding, emitted
helpers) without changing layout, mangling or calling convention. The build
diff reports a change as ``build_context_changed``, which is compatible.

They are derived from the recorded commands when two builds are compared, not
stored, so a baseline of any age compares on the same terms.

Options that say nothing about the generated code stay out: warnings, debug
info, diagnostics, dependency output, include paths and anything naming a file.
A plain ``-D`` stays out too: a macro that reaches a public header shows in the
declarations, and one that does not (a version string) changes every release.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .abi_flags import is_abi_relevant_flag
from .build_evidence import BuildOption, CompileUnit

__all__ = ["codegen_build_options"]

OPTIMIZATION = "optimization"

#: ``-ObjC`` and other words that start alike are not levels.
_GNU_OPTIMIZATION = re.compile(r"-O(\d|s|g|z|fast)?$")
_MSVC_OPTIMIZATION = frozenset({"/O1", "/O2", "/Od", "/Ox", "/Os", "/Ot"})

#: ``-f`` switches that steer the compiler's own output or speed.
_NOT_CODEGEN_PREFIXES = (
    "-fansi-",
    "-fcaret-",
    "-fcolor-",
    "-fconstexpr-",
    "-fdebug-",
    "-fdiagnostics-",
    "-fdump-",
    "-ferror-limit",
    "-ffile-",
    "-ffixit-",
    "-flto",
    "-fmacro-",
    "-fmax-errors",
    "-fmessage-length",
    "-fmodule",
    "-fdeps-",
    "-fno-ansi-",
    "-fno-caret-",
    "-fno-color-",
    "-fno-diagnostics-",
    "-fno-record-",
    "-fno-show-",
    "-fno-working-directory",
    "-fopt-info",
    "-fpermissive",
    "-frandom-seed",
    "-frecord-",
    "-freport-",
    "-fshow-",
    "-fstack-usage",
    "-fsyntax-only",
    "-ftabstop",
    "-ftemplate-",
    "-ftime-",
    "-fuse-ld",
    "-fverbose-asm",
    "-fworking-directory",
)


def codegen_build_options(compile_units: Iterable[CompileUnit]) -> list[BuildOption]:
    """One option per distinct ``(key, value)`` across *compile_units*."""
    seen: dict[tuple[str, str], str] = {}
    for unit in compile_units:
        # The last spelling wins on one command line.
        effective: dict[str, tuple[str, str]] = {}
        for flag in unit.argv:
            option = _codegen_option(flag)
            if option is not None:
                effective[option[0]] = (option[1], flag)
        for key, (value, raw) in effective.items():
            seen.setdefault((key, value), raw)
    return [
        BuildOption(key=key, value=value, abi_relevant=False, raw=raw)
        for (key, value), raw in seen.items()
    ]


def _codegen_option(flag: str) -> tuple[str, str] | None:
    """``(key, value)`` when *flag* only changes generated code."""
    if _GNU_OPTIMIZATION.match(flag) or flag in _MSVC_OPTIMIZATION:
        # A bare -O is -O1.
        return OPTIMIZATION, flag if flag != "-O" else "-O1"
    if (
        not flag.startswith("-f")
        or len(flag) < 4
        or "/" in flag
        or is_abi_relevant_flag(flag)
        or flag.startswith(_NOT_CODEGEN_PREFIXES)
    ):
        return None
    name, _, value = flag.partition("=")
    if name.startswith("-fno-"):
        return f"-f{name.removeprefix('-fno-')}", "off"
    return name, value or "on"
