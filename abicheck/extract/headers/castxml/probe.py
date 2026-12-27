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

"""``castxml --version`` probe: detect a too-old bundled Clang and fold an
upgrade recommendation into a castxml parse-failure diagnostic.

castxml drives an internal Clang frontend; when it predates the host
headers' requirements (glibc sized-float types, GCC 13+ ``__assume__``), the
parse fails with an opaque error. :func:`_castxml_version_note` probes
``castxml --version`` on that failure path and, when the bundled Clang is
below the recommended floor, returns a one-line note pointing at the real
fix (upgrade castxml) instead of a misleading generic remediation.

Split out of :mod:`abicheck.dumper` (at the file-size hard cap) and
re-exported there, so the public ``dumper._castxml_version_note`` /
``dumper._parse_castxml_version`` surface is unchanged.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import (
    Element,  # type annotation only; parsing uses defusedxml
    ParseError,
)

import abicheck.deadline as deadline

from ....dumper_ast_config_cpp20 import _detect_cpp20_headers
from ....dumper_clang_errors import (
    _is_missing_cpp_stdlib_header_error,
    diagnose_header_compile_failure,
)
from ....errors import (
    HeaderToolchainError,
    SnapshotError,
    UnsupportedCastxmlVersionError,
)
from ....model.execution_cache import memoized, path_witness
from ....storage.castxml_xml import parse_castxml_text, parse_castxml_xml
from ..ast_config import _CPP_ONLY_PATTERNS, _detect_cpp_headers
from .policy import (
    parse_castxml_version_output as _parse_castxml_version,
)

# castxml drives an internal Clang frontend; it must be new enough to parse
# modern host headers. _Float32/_Float64/_Float128 land in Clang 16, and the
# [[assume]] / __assume__ attribute (GCC 13+ libstdc++) in Clang 18. We
# recommend a bundled Clang >= this so both are covered. This is the durable
# fix for the header-scoped toolchain aborts (plan G16) — abicheck cannot
# reliably work around a frontend that is simply older than the host headers,
# so it detects the version and tells the user to upgrade.
_RECOMMENDED_CLANG_MAJOR = 18


@memoized(maxsize=8, witness=lambda castxml_bin: path_witness(castxml_bin))
def _castxml_help(castxml_bin: str) -> tuple[int, str]:
    """``castxml --help``'s exit code and output, once per binary: every
    parse asks, and a cold oneDAL scan's unparseable-header search ran it
    ~600 times. A failure raises and is not remembered."""
    result = deadline.run_bounded(
        [castxml_bin, "--help"],
        capture_output=True,
        text=True,
        timeout=deadline.PROBE_HANG_TIMEOUT_S,
    )
    return result.returncode, result.stdout or ""


def castxml_supports_templates(castxml_bin: str) -> bool:
    """Older releases reject the template output switch."""
    try:
        returncode, stdout = _castxml_help(castxml_bin)
    except deadline.DeadlineExceeded:
        deadline.check()
        return False
    except (OSError, subprocess.SubprocessError):
        return False
    return returncode == 0 and "--castxml-templates=1" in stdout


def castxml_source_options(
    castxml_bin: str, *, header_graph: bool = False, interface: bool = False
) -> tuple[str, ...]:
    """Native source options advertised by this executable."""
    try:
        returncode, stdout = _castxml_help(castxml_bin)
    except deadline.DeadlineExceeded:
        deadline.check()
        return ()
    except (OSError, subprocess.SubprocessError):
        return ()
    candidates: tuple[str, ...] = ("--castxml-source-contracts=1",)
    if header_graph:
        candidates += ("--castxml-header-graph=1",)
    if interface:
        candidates += ("--castxml-interface=1",)
    return tuple(flag for flag in candidates if returncode == 0 and flag in stdout)


@memoized(maxsize=8, witness=lambda castxml_bin: path_witness(castxml_bin))
def castxml_supports_native_template_evidence(castxml_bin: str) -> bool:
    """Probe the capabilities that an empty XML guide set cannot advertise."""
    try:
        result = deadline.run_bounded(
            [
                castxml_bin,
                "--castxml-output=1",
                "--castxml-templates=1",
                "--castxml-interface=1",
                "-std=c++17",
                "-x",
                "c++",
                "-",
                "-o",
                "-",
            ],
            input="template<class T> struct Probe { Probe(T); };"
            "Probe(int) -> Probe<int>;",
            capture_output=True,
            text=True,
            timeout=deadline.PROBE_HANG_TIMEOUT_S,
        )
        if result.returncode != 0 or not result.stdout:
            return False
        root = parse_castxml_text(result.stdout)
        return (
            root.find("./DeductionGuide") is not None
            and root.find('./ClassTemplate[@defined="1"]') is not None
        )
    except deadline.DeadlineExceeded:
        deadline.check()
        return False
    except (OSError, subprocess.SubprocessError, SnapshotError, ParseError):
        return False


def _castxml_version_note(castxml_bin: str = "castxml") -> str:
    """Probe ``castxml --version`` and, when its bundled Clang predates the
    recommended floor, return a one-line upgrade note (else "").

    Best-effort: a probe failure against its OWN hang guard yields "" so the
    base diagnostic still stands. A DeadlineExceeded from the tighter OUTER
    scan deadline instead propagates uncaught (authoritative L2 path, unlike
    an L3+ advisory pass) rather than masquerading as a parse failure —
    ``run_bounded()`` honors an active outer deadline verbatim, not
    ``min(timeout, left)``, so nesting a narrower scope is required to keep
    both caps meaningful (Codex review, PR #591, rounds 1-2). Only called on
    an actual parse failure, so the extra process is incurred rarely.
    """
    probe_timeout = deadline.PROBE_HANG_TIMEOUT_S
    scan_remaining = deadline.remaining()
    bound_by_scan_deadline = (
        scan_remaining is not None and scan_remaining < probe_timeout
    )
    if scan_remaining is not None:
        probe_timeout = min(probe_timeout, scan_remaining)
    try:
        with deadline.deadline_scope(probe_timeout):
            proc = deadline.run_bounded(
                [castxml_bin, "--version"],
                capture_output=True,
                text=True,
                timeout=probe_timeout,
            )
    except deadline.DeadlineExceeded:
        if bound_by_scan_deadline:
            raise
        # The entry-time snapshot said the local hang guard was binding, not
        # the outer scan deadline — but run_bounded's own escalation
        # (SIGTERM -> grace -> SIGKILL, plus a fixed 5s pipe-drain) can push
        # real elapsed time past that snapshot, so the outer deadline can
        # still be exhausted by now even though it wasn't at entry. The
        # nested scope's exit already restored it, so re-check directly
        # instead of trusting the stale snapshot alone (Codex review,
        # PR #591, round 3).
        deadline.check()
        return ""
    except (OSError, subprocess.SubprocessError):
        return ""
    raw, clang = _parse_castxml_version(f"{proc.stdout}\n{proc.stderr}")
    if clang is not None and clang[0] < _RECOMMENDED_CLANG_MAJOR:
        detected = (
            f"castxml {raw} (clang {clang[0]}.{clang[1]})"
            if raw
            else f"clang {clang[0]}.{clang[1]}"
        )
        return (
            f" Detected {detected}; these host headers need clang "
            f">= {_RECOMMENDED_CLANG_MAJOR} — upgrade castxml to a build with a "
            f"newer bundled Clang."
        )
    if raw and clang is None:
        return (
            f" Detected castxml {raw}; upgrade it if its bundled Clang predates "
            f"the host gcc (clang >= {_RECOMMENDED_CLANG_MAJOR} recommended)."
        )
    return ""


# clang's diagnostic for an unrecognised sized-float keyword, e.g.
#   error: unknown type name '_Float32'
_SIZED_FLOAT_RE = re.compile(r"_Float(?:16|32|64|128)(?:x)?\b")


def _is_toolchain_version_failure(stderr: str) -> bool:
    """True when a castxml failure is a bundled-Clang-too-old signature
    (sized-float keywords or the GCC ``__assume__`` attribute) — the only
    failures for which the ``castxml --version`` upgrade note is relevant."""
    return bool(stderr) and (
        bool(_SIZED_FLOAT_RE.search(stderr)) or "__assume__" in stderr
    )


def _castxml_failure_hint(
    stderr: str,
    *,
    force_cpp: bool,
    headers: list[Path],
    version_note: str = "",
) -> str:
    """Map a known castxml/host-toolchain failure to an actionable remediation.

    Returns the empty string when no known signature matches. These three
    signatures account for the header-scoped scan aborts seen across the
    real-world scan campaign (see plan G16); each previously surfaced only as an
    opaque clang stderr dump. The durable fix for the first two is a castxml
    built against a newer Clang (or the libclang extractor, G4) — abicheck cannot
    reliably work around a frontend that is simply older than the host headers,
    so it diagnoses precisely (optionally with the detected version via
    ``version_note``) instead of guessing.
    """
    # 1) glibc sized-float types (the dominant case): _Float32/64/128 keywords
    #    the bundled clang frontend rejects while emulating a newer host GCC.
    if stderr and _SIZED_FLOAT_RE.search(stderr):
        return (
            "\n\nHint: the host glibc declares sized-float types "
            "(_Float32/_Float64/_Float128) that this castxml/clang frontend "
            "cannot parse — the bundled clang is older than the host gcc/glibc. "
            "Install a newer castxml (newer bundled Clang), or point abicheck at "
            f"a clang-parsable toolchain via --compiler / --sysroot.{version_note}"
        )
    # 2) GCC 13+ libstdc++ uses the [[__assume__]] / __attribute__((__assume__))
    #    spelling the bundled clang frontend doesn't know.
    if "__assume__" in stderr:
        return (
            "\n\nHint: the host libstdc++ uses the GCC '__assume__' attribute "
            "that this castxml/clang frontend rejects. Install a newer castxml "
            "matching the host GCC, or scan against an older/clang-parsable "
            f"libstdc++ via --compiler / --sysroot.{version_note}"
        )
    # 3) Explicit --lang c on headers needing C++. _CPP_ONLY_PATTERNS (like the
    # retry gate below) excludes extern "C" so a valid guarded-C header's real
    # failure isn't misreported with this hint (Codex review).
    if not force_cpp and _detect_cpp_headers(headers, _CPP_ONLY_PATTERNS):
        return (
            "\n\nHint: The header files appear to contain C++ syntax "
            "(class, namespace, template) but --lang c was specified. "
            "Try removing --lang or using --lang c++."
        )
    # 4) Generic remediable signatures (missing dependency header, required
    #    config macro, undeclared type from a missing umbrella) — frontend-
    #    agnostic, so the castxml path benefits from the same guidance as clang.
    return diagnose_header_compile_failure(stderr) or ""


def _validate_castxml_output(
    result: subprocess.CompletedProcess[str],
    out_xml: Path,
    headers: list[Path],
    force_cpp: bool,
    castxml_bin: str = "castxml",
) -> Element:
    """Validate castxml output and return parsed XML root."""
    if result.returncode != 0:
        # Only probe `castxml --version` when the failure is a frontend-too-old
        # signature — otherwise the upgrade note is irrelevant (and unused).
        version_note = (
            _castxml_version_note(castxml_bin)
            if _is_toolchain_version_failure(result.stderr)
            else ""
        )
        hint = _castxml_failure_hint(
            result.stderr,
            force_cpp=force_cpp,
            headers=headers,
            version_note=version_note,
        )
        message = (
            f"castxml failed (exit {result.returncode}):\n{result.stderr[:2000]}{hint}"
        )
        # Must mirror _castxml_failure_hint's case-3 predicate exactly
        # (_CPP_ONLY_PATTERNS) or the class and hint text disagree.
        is_toolchain = _is_toolchain_version_failure(result.stderr) or (
            not force_cpp and _detect_cpp_headers(headers, _CPP_ONLY_PATTERNS)
        )
        error = (HeaderToolchainError if is_toolchain else SnapshotError)(message)
        # The full diagnostics, untruncated: the unparseable-header fallback
        # attributes errors to headers from the include chains in here.
        error.stderr = result.stderr or ""
        raise error
    if not out_xml.exists() or out_xml.stat().st_size == 0:
        stderr_snippet = result.stderr[:1000].strip()
        detail = f"\ncastxml stderr: {stderr_snippet}" if stderr_snippet else ""
        raise SnapshotError(
            f"castxml exited 0 but produced no output file (or empty file).{detail}"
        )
    deadline.check()  # before parsing; outside the try below (Exception would swallow it)
    try:
        root = parse_castxml_xml(out_xml)
    except Exception as xml_exc:
        stderr_snippet = result.stderr[:1000].strip()
        detail = f"\ncastxml stderr: {stderr_snippet}" if stderr_snippet else ""
        raise SnapshotError(
            f"castxml produced invalid XML: {xml_exc}{detail}"
        ) from xml_exc
    if len(root) == 0:
        stderr_snippet = result.stderr[:1000].strip()
        detail = f"\ncastxml stderr: {stderr_snippet}" if stderr_snippet else ""
        raise SnapshotError(
            f"castxml produced an empty XML document (no declarations found). "
            f"Check that the header paths are correct and the compiler can "
            f"parse them.{detail}"
        )
    # The parse itself can consume the rest of the budget on a huge fresh
    # XML tree; re-check before handing it off (Codex review, PR #591,
    # round 3, mirrors the cached-hit and clang-AST paths).
    deadline.check()
    return root


def castxml_dump_excluding_unparseable(
    castxml_dump: Any, headers: list[Path], *args: Any, **kwargs: Any
) -> tuple[Element, list[Path]]:
    """``castxml_dump(headers, ...)``, dropping headers that cannot compile.

    A multi-header ``-H`` parse is one aggregate translation unit, so one
    header castxml rejects (oneDNN's ``dnnl_sycl.hpp``: ``#error
    "Unsupported compiler"``) used to sink every header. See
    :mod:`abicheck.extract.unparseable_header_fallback` for the attribution
    and retry rules. A toolchain-version failure or an unsupported castxml
    is not about any one header and is never reduced. Returns the XML root
    and the excluded headers, in input order of exclusion rounds.
    """
    from ...unparseable_header_fallback import (
        parse_excluding_unparseable_headers,
    )

    # Each attempt -- full parse, isolated probe or in-context confirmation,
    # some of them concurrent -- records its selected tool/metadata into its
    # OWN lists; only the attempt whose result is returned (the final
    # full-set parse) forwards them to the caller's out-lists. Sharing the
    # caller's lists let a probe's metadata for a different header set land
    # first and be stamped on the result.
    outputs = {
        name: target
        for name in ("_selected_tool_out", "_selected_meta_out", "_surface_key_out")
        if (target := kwargs.pop(name, None)) is not None
    }

    def attempt(active: list[Path]) -> tuple[Element, dict[str, list[Any]]]:
        attempt_outputs: dict[str, list[Any]] = {name: [] for name in outputs}
        return castxml_dump(active, *args, **kwargs, **attempt_outputs), attempt_outputs

    def probe(active: list[Path]) -> object:
        # Same castxml run and validation with only the parse outcome requested.
        return castxml_dump(active, *args, _probe_only=True, **kwargs)

    (root, attempt_outputs), excluded = parse_excluding_unparseable_headers(
        headers,
        attempt,
        is_header_specific=castxml_failure_is_header_specific,
        probe=probe,
        memo_key=_search_memo_key(headers, args, kwargs),
    )
    for name, target in outputs.items():
        target.extend(attempt_outputs[name])
    return root, excluded


def _search_memo_key(
    headers: list[Path], args: tuple[Any, ...], kwargs: dict[str, Any]
) -> tuple[Any, ...]:
    """What every parse of the search depends on, for the request memo.

    Each probe re-picks C or C++ for its own subset of *headers*. A header
    whose own text is C++ (or flags forcing it) settles that for any subset
    holding it; only a subset made entirely of headers with no such signal
    falls through to the exported symbols, and then only those naming one of
    their identifiers can decide it. The C++20 signal does not count here:
    it reads the whole aggregate, where one header can cancel another's. The key holds exactly that slice of the (per-library)
    symbol table, so libraries whose exports differ elsewhere still share.
    """
    from ...._compiler_options import explicit_c_standard, has_explicit_cpp_std
    from ...unparseable_header_memo import (
        exports_correlating_with,
        header_list_signature,
    )
    from ..ast_config import (
        _CPP_ONLY_PATTERNS,
        _detect_cpp_headers,
        _header_declared_identifiers,
    )
    from ..undecided_language import undecided_header_is_cxx

    lang = kwargs.get("lang")
    options = kwargs.get("gcc_options")
    tokens = tuple(kwargs.get("gcc_option_tokens", ()))
    symbols = frozenset(kwargs.get("exported_symbols", frozenset()))
    if lang or not symbols:
        undecided: list[Path] = []
    elif has_explicit_cpp_std(options, tokens):
        undecided = []  # the flags make every subset C++
    else:
        weak = not explicit_c_standard(options, tokens)
        # Only signals read from one header's own text count: they hold in
        # every subset holding it. The C++20 one is left out: it reads the
        # whole aggregate, where another header can cancel it (a `typedef
        # int constinit;` hides api.h's keyword), so such a header's exports
        # still decide.
        undecided = [
            h
            for h in headers
            if not (
                _detect_cpp_headers([h], _CPP_ONLY_PATTERNS)
                or (weak and _detect_cpp_headers([h]))
            )
        ]
    deciding = exports_correlating_with(
        symbols, _header_declared_identifiers(undecided)
    )
    rest = {k: v for k, v in kwargs.items() if k != "exported_symbols"}
    return (
        "castxml",
        undecided_header_is_cxx(),
        header_list_signature(headers),
        repr(args),
        repr(sorted(rest.items())),
        tuple(sorted(deciding)),
    )


def castxml_failure_is_header_specific(exc: SnapshotError) -> bool:
    """Whether a castxml failure may be reduced by dropping headers.

    A frontend-version mismatch or an unsupported castxml is never about one
    header. A ``HeaderToolchainError`` raised for a *language-mode* mismatch
    (``--lang c`` over C++ syntax) whose C++ retry also failed on ordinary,
    attributable diagnostics is (``language_retry_failed``, set by
    ``dumper``): the retry proved the mode was not the problem.
    """
    if isinstance(exc, UnsupportedCastxmlVersionError):
        return False
    texts = [str(exc), exc.attribution_stderr or ""]
    if any(_is_toolchain_version_failure(t) for t in texts):
        return False
    if isinstance(exc, HeaderToolchainError):
        return exc.language_retry_failed
    return True


def record_unparseable_headers(parser: Any, excluded: list[Path]) -> Any:
    """Record *excluded* on the stamped parser's ``ast_toolchain`` metadata,
    which ``dumper`` copies onto ``AbiSnapshot.ast_toolchain`` -- so the
    reduced L2 evidence survives serialization and reaches the report."""
    if excluded:
        from ....model.header_exclusion_record import EXCLUDED_HEADERS_TOOLCHAIN_KEY

        metadata = dict(getattr(parser, "_abicheck_ast_toolchain", {}) or {})
        metadata[EXCLUDED_HEADERS_TOOLCHAIN_KEY] = json.dumps(
            [str(p) for p in excluded]
        )
        parser._abicheck_ast_toolchain = metadata
    return parser


def _castxml_cpp_retry_allowed(
    primary: SnapshotError, *, force_cpp: bool, headers: list[Path]
) -> bool:
    """Whether a failed C-mode castxml run may be retried in C++ mode (G16/A3).

    An explicit ``--lang c`` on a header that actually requires C++ (a stray
    class/namespace/template, or C++20 concept/requires syntax — Codex review)
    should degrade to a C++ retry rather than hard-fail. No retry when we are
    already in C++ mode, when the failure is a frontend-too-old signature (a mode
    switch won't help), or when the header has no *genuinely C++-only* construct
    (``_CPP_ONLY_PATTERNS`` excludes ``extern "C"``: a guarded ``extern "C"``
    header is valid C, so a C-mode failure there is real and must NOT be masked
    by re-parsing as C++, which would skip the ``#ifndef __cplusplus`` branches —
    Codex review).

    A C-mode failure on a missing C++ ``<cXXX>`` standard header is also
    C++ proof, as in the clang backend's self-heal: a pure-``#include``
    umbrella (oneDAL's ``daal.h``) shows no C++ syntax of its own, and only
    its includes reach ``#include <cstddef>``.
    """
    if force_cpp or _is_toolchain_version_failure(str(primary)):
        return False
    return (
        _detect_cpp_headers(headers, _CPP_ONLY_PATTERNS)
        or _detect_cpp20_headers(headers)
        or _is_missing_cpp_stdlib_header_error(getattr(primary, "stderr", "") or "")
    )


def run_castxml(cmd: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    """The castxml backend's default runner: check the scan deadline, then
    run *cmd* bounded by it with captured text output.

    ``DeadlineExceeded`` propagates uncaught; ``run_scan_core`` maps it to
    ``_BudgetOverflow``.
    """
    deadline.check()
    return deadline.run_bounded(cmd, capture_output=True, text=True, timeout=timeout)


def check_scan_deadline() -> None:
    """The castxml backend's default between-attempt deadline check."""
    deadline.check()
