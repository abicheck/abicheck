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
"""How a parse of a build with OpenMP finds ``omp.h``.

Clang and CastXML ship no ``omp.h``. A compiler on the machine does, often in the
directory of its own intrinsics headers, which the parser cannot read. That
directory is searched last, so only a header found nowhere else comes from it. It
is added to the parser's command and not to the recorded compile context: it says
nothing about the build.
"""

from __future__ import annotations

import re
import subprocess
import warnings
from collections.abc import Sequence
from pathlib import Path

from ..deadline import PROBE_HANG_TIMEOUT_S, run_bounded
from ..model.execution_cache import memoized
from ..model.intel_options import OPENMP_MACRO

__all__ = ["with_omp_header"]

_LINE_MARKER = re.compile(r'^# \d+ "(.*[/\\]omp\.h)"', re.MULTILINE)
#: GCC's macro value. The lock types of its ``omp.h`` are not LLVM's.
_GCC = f"{OPENMP_MACRO}201511"


@memoized(maxsize=16)
def _omp_header_directory(compiler: str) -> str | None:
    """The directory *compiler* finds ``omp.h`` in."""
    command = [compiler, "-fopenmp", "-E", "-x", "c++", "-"]
    try:
        text = run_bounded(
            command,
            input="#include <omp.h>\n",
            capture_output=True,
            text=True,
            timeout=PROBE_HANG_TIMEOUT_S,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = _LINE_MARKER.search(text)
    return Path(found.group(1)).parent.as_posix() if found else None


def with_omp_header(command: Sequence[str], *compilers: str) -> list[str]:
    """*command* able to read a header that includes ``<omp.h>`` under OpenMP.

    The file comes from a compiler of the family that built the library when there
    is one, else from one of *compilers*. With no ``omp.h`` on the machine the parse
    runs without OpenMP, and says so: a header that includes it could not be read at
    all.
    """
    derived = [arg for arg in command if arg.startswith(OPENMP_MACRO)]
    if not derived and "-fopenmp" not in command:
        return list(command)
    llvm = bool(derived) and derived[-1] != _GCC
    order = ("clang++", "icpx", "g++") if llvm else ("g++", "clang++", "icpx")
    candidates = dict.fromkeys((*order, *compilers))
    directory = next(filter(None, map(_omp_header_directory, candidates)), None)
    if directory:
        return [*command, "-idirafter", directory]
    if not derived:
        return list(command)
    warnings.warn(
        "The library is built with OpenMP, but no omp.h was found. The headers are "
        "read without _OPENMP, so a type that depends on it is compared as if "
        "OpenMP were off. Install GCC or the LLVM OpenMP headers.",
        UserWarning,
        stacklevel=1,
    )
    return [arg for arg in command if not arg.startswith(OPENMP_MACRO)]
