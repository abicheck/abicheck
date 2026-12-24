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

"""One :class:`CompileUnit` from one compiler command.

Adapters that recover a full compiler command (Make transcripts, ``ninja -t
compdb``, a CMake File API compile group) differ in where the command comes
from, not in what it says, so they normalize it here.
"""

from __future__ import annotations

from pathlib import Path

from ...build_context import _extract_flags
from ..build_evidence import CompileUnit
from ..redaction import RedactionPolicy
from .adapter_shared import (
    compile_unit_id,
    effective_language,
    extract_abi_relevant_flags,
)


def compile_unit_from_argv(
    argv: list[str],
    source: str,
    directory: Path,
    redaction: RedactionPolicy,
    *,
    output: str = "",
    target_id: str = "",
) -> CompileUnit:
    """Normalize *argv*, which compiles *source* from *directory*."""
    ctx = _extract_flags(argv, directory)
    red_argv = redaction.argv(argv)
    red_source = redaction.path(source)
    red_output = redaction.path(output)
    return CompileUnit(
        id=compile_unit_id(red_source, red_argv, red_output),
        source=red_source,
        output=red_output,
        directory=redaction.path(str(directory)),
        target_id=target_id,
        argv=red_argv,
        language=effective_language(argv, source),
        standard=ctx.language_standard or "",
        defines={k: redaction.define_value(k, v or "") for k, v in ctx.defines.items()},
        undefines=sorted(ctx.undefines),
        include_paths=[redaction.path(str(p)) for p in ctx.include_paths],
        system_include_paths=[redaction.path(str(p)) for p in ctx.system_includes],
        include_paths_explicit=list(ctx.include_paths_explicit),
        system_include_paths_explicit=list(ctx.system_includes_explicit),
        sysroot=redaction.path(str(ctx.sysroot)) if ctx.sysroot else None,
        target_triple=ctx.target_triple or "",
        abi_relevant_flags=[redaction.arg(f) for f in extract_abi_relevant_flags(argv)],
    )
