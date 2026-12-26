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

"""The clang text AST pass that reads explicit-instantiation facts.

Moved out of :mod:`abicheck.extract.headers.clang.backend`, which runs the
JSON pass; this one runs only when a header spells an explicit
instantiation or specialization.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ....dumper_ast_config_cpp20 import _detect_cpp20_headers
from ....model import ExplicitInstantiation, Fact
from ...path_aliases import absolutize_include_roots
from ..ast_config import (
    _build_clang_header_command,
    clang_aggregate_text,
    clang_module_input,
)
from ..backend_protocol import HeaderParseRequest
from ..sysinc import _resolve_clang_system_includes
from .explicit_instantiation import (
    explicit_instantiation_facts,
    may_hold_explicit_instantiation,
    parse_explicit_dump,
)

log = logging.getLogger("abicheck.dumper")

ClangAstRunner = Callable[..., subprocess.CompletedProcess[str]]


@contextmanager
def text_ast_command(
    request: HeaderParseRequest, clang_bin: str, force_cpp: bool
) -> Iterator[list[str]]:
    """Build the text AST command for the same translation unit as the JSON pass."""
    headers = list(request.headers)
    extra_includes = absolutize_include_roots(list(request.extra_includes))
    system_includes = _resolve_clang_system_includes(
        request.compiler,
        gcc_path=request.gcc_path,
        gcc_prefix=request.gcc_prefix,
        sysroot=request.sysroot,
        nostdinc=request.nostdinc,
        force_cpp=force_cpp,
        gcc_options=request.gcc_options,
        gcc_option_tokens=request.gcc_option_tokens,
    )
    with tempfile.NamedTemporaryFile(
        encoding="utf-8", suffix=".hpp" if force_cpp else ".h", mode="w", delete=False
    ) as agg:
        agg.write(clang_aggregate_text(headers))
    agg_path = Path(agg.name)
    try:
        module_input = clang_module_input(headers)
        cmd = _build_clang_header_command(
            clang_bin,
            "gnu",
            extra_includes,
            module_input or agg_path,
            sysroot=request.sysroot,
            nostdinc=request.nostdinc,
            gcc_options=request.gcc_options,
            gcc_option_tokens=request.gcc_option_tokens,
            force_cpp=force_cpp,
            force_cpp20=force_cpp
            and (module_input is not None or _detect_cpp20_headers(headers)),
            system_includes=system_includes,
        )
        yield ["-ast-dump" if tok == "-ast-dump=json" else tok for tok in cmd]
    finally:
        agg_path.unlink(missing_ok=True)


def _explicit_instantiation_facts(
    request: HeaderParseRequest,
    ast_root: dict[str, Any],
    *,
    clang_bin: str,
    force_cpp: bool,
    run_ast: ClangAstRunner,
) -> dict[int, Fact[ExplicitInstantiation]] | None:
    """The explicit-instantiation facts of *ast_root*, from a text AST pass.

    Runs one extra ``clang -Xclang -ast-dump`` over the same aggregate header
    the JSON pass used, only when a header spells an explicit instantiation or
    specialization (:func:`may_hold_explicit_instantiation`). Not cached: a warm
    and a cold dump read the same facts. A failed text pass answers ``None``:
    the facts stay unset (``NOT_COLLECTED``) rather than guessed, and the
    caller records the gap (:data:`EXPLICIT_INSTANTIATION_GAP`), since an
    unset fact reads as an implicit instance the removal rule then excuses.
    """
    try:
        texts = [
            h.read_text(encoding="utf-8", errors="replace") for h in request.headers
        ]
    except OSError:
        return {}  # the JSON pass owns reporting an unreadable header
    if not may_hold_explicit_instantiation(texts):
        return {}
    dumps: list[Path] = []
    try:
        try:
            with text_ast_command(request, clang_bin, force_cpp) as cmd:
                run = run_ast(cmd, timeout=120, on_created=dumps.append)
        except subprocess.TimeoutExpired:
            # The text pass is optional: a slow pass leaves the facts unset and
            # must not abort the dump the JSON pass already completed.
            log.warning(
                "clang text AST pass timed out; explicit-instantiation facts left unset"
            )
            return None
        if run.returncode != 0 or not dumps:
            log.debug(
                "clang text AST pass failed (rc=%s); explicit-instantiation facts left unset",
                run.returncode,
            )
            return None
        dump = parse_explicit_dump(
            dumps[0].read_text(encoding="utf-8", errors="replace")
        )
        return explicit_instantiation_facts(ast_root, dump)
    finally:
        for path in dumps:
            path.unlink(missing_ok=True)
