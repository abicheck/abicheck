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

"""Which L2 header frontend a real run will use, and whether it can run.

``--dry-run`` used to list ``castxml``/``clang`` availability side by side
and estimate a runtime, while the real run resolved ``auto`` to castxml
(``extract.header_ast_backend._resolve_header_backend``) and failed with
"castxml not found in PATH" -- clang being present changed nothing, since
``auto`` only falls back to clang when ``ABICHECK_ALLOW_AST_FALLBACK`` opts
in. This module answers the question with the *same* resolution functions
the real dump calls, so the preview cannot disagree with the run.
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "HeaderFrontendPreflight",
    "operand_parses_headers",
    "preflight_header_frontend",
    "require_castxml_if_needed",
]


def operand_parses_headers(
    path: Path, effective_headers: Sequence[Path], dump_manifest: object | None
) -> bool:
    """Will the real run parse headers for this operand?

    The same two facts ``resolve_input`` acts on: a stored snapshot is loaded
    (``is_stored_snapshot_operand``), so its headers are never parsed whatever
    ``-H`` says; anything extracted live parses headers when it has an
    effective header list *or* a dump manifest (whose TUs carry their own).
    """
    from .input_resolution import is_stored_snapshot_operand

    if not effective_headers and dump_manifest is None:
        return False
    return not is_stored_snapshot_operand(path)


@dataclass(frozen=True)
class HeaderFrontendPreflight:
    """The resolved frontend, the tools it needs, and any missing one."""

    requested: str
    resolved: str
    required_tools: tuple[str, ...]
    missing_tools: tuple[str, ...]
    #: ``auto`` may fall back castxml -> clang at run time (opt-in only).
    clang_fallback_enabled: bool
    castxml_compiler: str | None = None

    @property
    def runnable(self) -> bool:
        return not self.missing_tools

    def describe(self) -> str:
        line = f"header frontend: {self.resolved} (requested: {self.requested})"
        if self.clang_fallback_enabled:
            line += "; castxml->clang fallback enabled (ABICHECK_ALLOW_AST_FALLBACK)"
        if self.resolved == "gcc":
            line += "; GCC driver and matching plugin validated at extraction"
        if self.resolved in ("castxml", "hybrid"):
            compiler = self.castxml_compiler or "selected at extraction"
            line += f"; CastXML compiler environment: {compiler}"
        return line

    def blocker(self) -> str | None:
        """The error the real run will raise, or ``None`` when it can run."""
        if self.runnable:
            return None
        missing = ", ".join(self.missing_tools)
        hint = ""
        if "castxml" in self.missing_tools:
            hint = (
                " Install castxml, or select the clang backend explicitly "
                "(--set compile.frontend=clang, compile.frontend: clang, or "
                "ABICHECK_AST_FRONTEND=clang)."
            )
        return (
            f"header frontend {self.resolved!r} needs {missing}, which is not "
            f"found on PATH; the real run would fail before parsing any header.{hint}"
        )


def preflight_header_frontend(
    requested: str,
    *,
    lang: str = "c++",
    gcc_path: str | None = None,
    gcc_prefix: str | None = None,
) -> HeaderFrontendPreflight:
    """Resolve *requested* exactly as the dump will, then check its tools.

    Tool presence is a ``PATH`` lookup only (no subprocess), matching the
    dump's own ``_resolve_selected_tool``/``clang_available`` checks.
    """
    from ..errors import SnapshotError
    from ..extract.compiler_driver import resolve_clang_bin
    from ..extract.header_ast_backend import _resolve_header_backend
    from ..extract.headers.ast_config import _resolve_compiler_binary
    from ..extract.headers.toolchain import (
        _ast_fallback_enabled,
        _auto_ast_fallback_eligible,
    )

    resolved = _resolve_header_backend(requested)
    compiler = "cc" if lang == "c" else "c++"
    fallback = _auto_ast_fallback_eligible(requested) and _ast_fallback_enabled()

    def _clang_tool() -> tuple[str, bool]:
        try:
            return resolve_clang_bin(compiler, gcc_path, gcc_prefix), True
        except SnapshotError:
            return ("clang" if lang == "c" else "clang++"), False

    required: list[str] = []
    missing: list[str] = []
    castxml_compiler = None
    if resolved in ("castxml", "hybrid"):
        required.append("castxml")
        castxml_missing = [] if shutil.which("castxml") else ["castxml"]
        # castxml emulates a host compiler. An explicit gcc_path/gcc_prefix
        # selects it through the dump's own resolver (``dumper._castxml_dump``
        # passes *compiler* unchanged in that case), and castxml fails when
        # that binary is absent. The implicit default is not asserted here:
        # the dump picks gcc vs g++ from the parsed headers' content.
        if gcc_path or gcc_prefix:
            cc_bin, _ = _resolve_compiler_binary(compiler, gcc_path, gcc_prefix)
            castxml_compiler = cc_bin
            required.append(cc_bin)
            if shutil.which(cc_bin) is None:
                castxml_missing.append(cc_bin)
        # An opted-in auto fallback reaches clang when castxml fails.
        if castxml_missing and not (fallback and _clang_tool()[1]):
            missing.extend(castxml_missing)
    if resolved in ("clang", "hybrid"):
        name, ok = _clang_tool()
        required.append(name)
        if not ok:
            missing.append(name)
    return HeaderFrontendPreflight(
        requested=requested,
        resolved=resolved,
        required_tools=tuple(required),
        missing_tools=tuple(missing),
        clang_fallback_enabled=fallback,
        castxml_compiler=castxml_compiler,
    )


def require_castxml_if_needed(
    requested: str,
    *,
    lang: str = "c++",
    gcc_path: str | None = None,
    gcc_prefix: str | None = None,
) -> None:
    """Fail at request time when the header pass needs castxml and it is absent.

    Called by the real dump (``workflows.dump.native._run_dump_uncached``)
    only when that dump will parse headers, *before* any binary extraction,
    so a missing castxml no longer surfaces after the binary/debug work
    (issue #1710). Raises the very ``SnapshotError`` (same message, same exit
    status) the castxml backend raises at parse time; a run that does not
    parse headers, or whose frontend does not need castxml, is untouched.
    Only a missing *castxml* is pre-empted here: other tool gaps keep their
    existing late diagnostics.
    """
    from ..errors import SnapshotError
    from ..extract.headers.castxml.backend import CASTXML_NOT_FOUND_MESSAGE

    pf = preflight_header_frontend(
        requested, lang=lang, gcc_path=gcc_path, gcc_prefix=gcc_prefix
    )
    if "castxml" in pf.missing_tools:
        raise SnapshotError(CASTXML_NOT_FOUND_MESSAGE)
    if "castxml" in pf.required_tools:
        _require_supported_castxml(
            requested, lang=lang, gcc_path=gcc_path, gcc_prefix=gcc_prefix
        )


def _require_supported_castxml(
    requested: str,
    *,
    lang: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
) -> None:
    """Run the CastXML version gate at request time, not at header-parse time.

    An out-of-policy castxml (for example, the old PyPI 0.4.5 release) used to be
    rejected only once the header pass started, after the binary and debug-info
    extraction had already run. This calls the backend's own gate
    (``_resolve_gated_castxml_bin``) and decides with the dump's own
    ``_castxml_fallback_reason``, so the error, its wording and the opt-ins
    (``ABICHECK_ALLOW_UNSUPPORTED_CASTXML``, the auto castxml->clang fallback)
    are the ones the late path applies. When the fallback would take over,
    nothing is raised and the dump proceeds exactly as before.
    """
    from ..errors import SnapshotError, UnsupportedCastxmlVersionError
    from ..extract.headers.backend_plan import BackendPlan
    from ..extract.headers.castxml.backend import _resolve_gated_castxml_bin
    from ..extract.headers.castxml_fallback import _castxml_fallback_reason

    try:
        _resolve_gated_castxml_bin(None)
    except UnsupportedCastxmlVersionError as exc:
        plan = BackendPlan.from_environment()
        reason = _castxml_fallback_reason(
            exc,
            auto_selected=plan.auto_selected(requested),
            compiler="cc" if lang == "c" else "c++",
            gcc_path=gcc_path,
            gcc_prefix=gcc_prefix,
            plan=plan,
        )
        if reason is None:
            raise
    except SnapshotError:
        # Unresolvable binary: the missing-tool branch above owns that case.
        return
