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

"""The castxml header-AST backend (lane B, stage B2b).

:class:`CastxmlBackend` runs CastXML over a header set and returns the
:class:`~abicheck.extract.headers.castxml.dumper._CastxmlParser` built from its XML -- the
IR-fragment producer
:func:`~abicheck.extract.header_ast_fields.parse_header_ast_fields` reads.
:func:`castxml_dump` is the cached, coordinated, C-to-C++-retrying tool run
it wraps, moved verbatim from ``dumper._castxml_dump``.

The process runner and the scan-deadline check are injected:
``CastxmlBackend(runner=..., check_deadline=...)`` hands both to
:func:`castxml_dump`. A castxml run failure surfaces as
:class:`CastxmlRunError`, so the dump's castxml-to-clang fallback policy (in
``dumper._header_ast_parser``) can tell a failed run apart from a failure
after it.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast
from xml.etree.ElementTree import Element, tostring

from ....dumper_ast_config_cpp20 import _detect_cpp20_headers
from ....errors import SnapshotError, UnsupportedCastxmlVersionError
from ....model.header_surface_inputs import CxxAbiTarget, ExportTable
from ....storage.ast_cache_location import AST_DISK_CACHE, ast_cache_store
from ....storage.castxml_xml import parse_castxml_text
from ....storage.header_ast_cache import (
    ast_acquisition_active,
    run_ast_acquisition,
)
from ....storage.tu_parse_store import TuParseStore
from ... import cache_dep_manifest
from ...cache_input_digest import compiler_search_dirs, search_dirs_material
from ...castxml_header_compat import is_aggregate_file, write_castxml_aggregate
from ...extraction_limitations import join_gaps, note_parser_limitation
from ...header_surface import HeaderRebinding, attach_rebinding, observation_input_key
from ...path_aliases import absolutize_include_roots
from ..ast_config import (
    _build_castxml_command,
    _cache_key,
    _resolve_compiler_binary,
)
from ..backend_protocol import HeaderParseRequest
from ..clang.abi_target import compile_binary_abi_tokens, exported_cxx_abi
from ..preprocessor_branches import hidden_declarations_for_headers
from ..toolchain import (
    _allow_unsupported_castxml_enabled,
    _resolve_force_cpp,
    _resolve_selected_tool,
    _stamp_ast_parser,
    _tool_identity,
    _tool_identity_metadata,
)
from .abi_fundamental import probe_plain_char_unsigned, probe_target_triple
from .calling_convention import calling_conventions_in
from .clang_semantics_join import join_clang_semantics
from .dumper import _CastxmlParser
from .hidden_declarations import attach_hidden_declarations
from .policy import evaluate_castxml_version
from .preprocessed_text import attach_preprocessed_text, resolve_preprocessed_text
from .probe import (
    _castxml_cpp_retry_allowed,
    _validate_castxml_output,
    castxml_dump_excluding_unparseable,
    castxml_supports_templates,
    check_scan_deadline,
    record_unparseable_headers,
    run_castxml,
)
from .variable_template_join import join_variable_templates
from .vector_join import join_vector_spellings

# The orchestrator's logger name, kept from before the move.
log = logging.getLogger("abicheck.dumper")

#: Runs one castxml command (``cmd``, ``timeout``) and returns the completed
#: process with captured text output.
CastxmlRunner = Callable[..., subprocess.CompletedProcess[str]]


class CastxmlRunError(SnapshotError):
    """The castxml run itself failed; :attr:`original` is the run's error.

    A :class:`SnapshotError`, so a caller that only catches that keeps
    working; the dump's fallback policy catches this narrower type to decide
    whether clang may take over.
    """

    def __init__(self, original: SnapshotError) -> None:
        super().__init__(str(original))
        self.original = original


#: The one missing-castxml message: raised here at parse time and by the
#: request-time preflight (``workflows.header_frontend_preflight``).
CASTXML_NOT_FOUND_MESSAGE = (
    "castxml not found in PATH. Install with: apt install castxml, "
    "brew install castxml, conda install -c conda-forge castxml, "
    "or choco install castxml (Windows); then ensure castxml is in PATH. "
    "On a clang-only host, set compile.frontend: clang in .abicheck.yml "
    "(or ABICHECK_AST_FRONTEND=clang) to use the clang JSON-AST backend "
    "instead — note it does not carry record size/alignment/offset "
    "layout, so layout-only breaks need castxml or debug info (L1)."
)


def _resolve_gated_castxml_bin(castxml_bin: str | None) -> str:
    """Resolve the castxml executable and fail closed on an out-of-policy build.

    The version gate (``castxml_policy``) runs *before* any header is parsed. An
    out-of-policy build (for example, the old PyPI 0.4.5 release) is
    rejected unless the caller explicitly opted in via
    ``ABICHECK_ALLOW_UNSUPPORTED_CASTXML``. Skipped when the executable itself
    could not even be resolved/probed (``"error"`` key) — that is a different,
    pre-existing failure mode (missing/unreadable binary) that the actual castxml
    invocation reports precisely; this gate only judges a version it could
    actually observe.
    """
    try:
        resolved = castxml_bin or _resolve_selected_tool("castxml")
    except OSError as exc:
        raise SnapshotError(CASTXML_NOT_FOUND_MESSAGE) from exc
    meta = _tool_identity_metadata(resolved)
    if "error" not in meta:
        check = evaluate_castxml_version(meta.get("version", ""))
        if not check.supported and not _allow_unsupported_castxml_enabled():
            raise UnsupportedCastxmlVersionError(check.message(found_at=resolved))
    return resolved


def _write_castxml_cache(
    store: TuParseStore,
    key: str,
    out_xml: Path,
    *,
    castxml_bin: str,
    cc_bin: str,
    frontend_identity: str,
    compiler_identity: str,
) -> None:
    """Publish a fresh castxml XML dump under *key*, unless the toolchain moved underneath us.

    The cache key encodes the frontend/compiler identities observed *before* the
    run; if either changed while castxml was executing, the produced XML no
    longer describes that key, so the write is skipped rather than poisoning the
    cache. The store's publish is best-effort, so an I/O failure never fails the
    dump, which already succeeded.
    """
    if (
        _tool_identity(castxml_bin) != frontend_identity
        or _tool_identity(cc_bin) != compiler_identity
    ):
        log.warning(
            "AST toolchain changed during CastXML execution; skipping cache write"
        )
        return
    try:
        text = out_xml.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("Could not read CastXML XML for the AST cache: %s", exc)
        return
    store.publish(key, text, ())


def _read_castxml_cache(store: TuParseStore, key: str) -> Element | None:
    """The parsed castxml tree stored under *key*, or ``None`` on a miss.

    A payload the parser rejects is a miss, never an error: the caller re-runs
    castxml, and the fresh publish replaces the unusable entry.
    """
    payload = store.lookup(key)
    if payload is None:
        return None
    try:
        root = parse_castxml_text(payload)
    except Exception:
        store.evict(key)
        AST_DISK_CACHE.record(hit=False)
        return None
    AST_DISK_CACHE.record(hit=True)
    return root


def _joined_ast_key(
    raw_key: str, force_cpp: bool, clang_tokens: tuple[str, ...]
) -> str:
    """Key for a CastXML AST with Clang evidence (ADR-097 D2)."""
    inputs = ("castxml-clang-joins-v2", raw_key, force_cpp, clang_tokens)
    return hashlib.sha256(repr(inputs).encode()).hexdigest()


def castxml_dump(
    headers: list[Path],
    extra_includes: list[Path],
    compiler: str = "c++",
    *,
    gcc_path: str | None = None,
    gcc_prefix: str | None = None,
    gcc_options: str | None = None,
    gcc_option_tokens: tuple[str, ...] = (),
    sysroot: Path | None = None,
    nostdinc: bool = False,
    lang: str | None = None,
    extra_hash_dirs: tuple[Path, ...] = (),
    castxml_bin: str | None = None,
    _selected_tool_out: list[str] | None = None,
    _selected_meta_out: list[tuple[str, bool]] | None = None,
    _surface_key_out: list[tuple[str, CxxAbiTarget]] | None = None,
    exported_symbols: frozenset[str] = frozenset(),
    _coordinated: bool = False,
    _template_capability: bool | None = None,
    _expected_acquisition_key: str | None = None,
    _probe_only: bool = False,
    run: CastxmlRunner = run_castxml,
    check_deadline: Callable[[], None] = check_scan_deadline,
) -> Element:
    """Run CastXML on *headers* and return its parsed XML root.

    *_probe_only* answers only "does this header set parse": the same
    castxml command and failure checks, but no cache read or write, no
    shared acquisition, none of the clang joins, and an empty root (the XML
    is never parsed). The unparseable-header
    search discards a probe's root, and on oneDAL its ~600 probes spent most
    of their time in those joins.

    *run* runs one castxml command (default
    :func:`~abicheck.extract.headers.castxml.probe.run_castxml`: the scan-deadline
    check, then a bounded run) and *check_deadline* is the scan-deadline
    check between attempts. Both are injected, not patched:
    :class:`CastxmlBackend` passes its own.
    """
    # One ``-I`` spelling per root for the acquisition key; see
    # ``clang_header_dump``.
    extra_includes = absolutize_include_roots(list(extra_includes))
    castxml_bin = _resolve_gated_castxml_bin(castxml_bin)
    if _selected_tool_out is not None:
        _selected_tool_out.append(castxml_bin)

    force_cpp = _resolve_force_cpp(
        lang, headers, gcc_options, gcc_option_tokens, exported_symbols
    )
    # The key, coordinated producer and parse must share the same probe result.
    if _template_capability is None and force_cpp:
        _template_capability = castxml_supports_templates(castxml_bin)
    force_cpp20 = force_cpp and _detect_cpp20_headers(headers)
    resolved_compiler = compiler
    if not force_cpp and not gcc_path and not gcc_prefix:
        resolved_compiler = {
            "c++": "cc",
            "g++": "gcc",
            "clang++": "clang",
        }.get(compiler, compiler)
    cc_bin, cc_id = _resolve_compiler_binary(resolved_compiler, gcc_path, gcc_prefix)
    cc_bin = shutil.which(cc_bin) or cc_bin
    frontend_identity = _tool_identity(castxml_bin)
    # The emulated compiler's built-in search dirs reach castxml's parse
    # without being named anywhere: the key folds their spelling, and the
    # entry's dependency manifest the headers read under them (ADR-062 D11).
    compiler_identity = _tool_identity(cc_bin)
    compiler_key_identity = (
        compiler_identity + "\x00" + search_dirs_material(cc_bin, cpp=force_cpp)
    )

    def _make_key() -> str:
        return _cache_key(
            headers,
            extra_includes,
            compiler,
            gcc_path=gcc_path,
            gcc_prefix=gcc_prefix,
            gcc_options=gcc_options,
            gcc_option_tokens=gcc_option_tokens,
            sysroot=sysroot,
            nostdinc=nostdinc,
            lang=lang,
            extra_hash_dirs=extra_hash_dirs,
            frontend_identity=frontend_identity,
            compiler_identity=compiler_key_identity,
            force_cpp=force_cpp,
            force_cpp20=force_cpp20,
            invocation_tool=(cc_bin, cc_id, castxml_bin),
            castxml_templates=bool(_template_capability),
        )

    # A probe needs no cache key or supplementary Clang parse.
    key = "" if _probe_only else _make_key()

    # CastXML's own driver is unchanged. The joined AST and the Clang
    # sidecars must also distinguish the effective target of the side passes.
    clang_tokens = (
        gcc_option_tokens
        if _probe_only
        else compile_binary_abi_tokens(
            compiler,
            gcc_path=gcc_path,
            gcc_prefix=gcc_prefix,
            gcc_options=gcc_options,
            tokens=gcc_option_tokens,
            exported=exported_symbols,
        )
    )
    abi = (
        exported_cxx_abi(exported_symbols)
        if clang_tokens != gcc_option_tokens
        else None
    )
    target = CxxAbiTarget(abi) if abi else CxxAbiTarget.NONE
    joined_key = _joined_ast_key(key, force_cpp, clang_tokens)

    def _with_clang_facts(root: Element, parsed_cpp: bool) -> Element:
        sidecar_key = _joined_ast_key(key, parsed_cpp, clang_tokens)
        clang_inputs: dict[str, Any] = {
            "headers": headers,
            "extra_includes": extra_includes,
            "compiler": compiler,
            "gcc_path": gcc_path,
            "gcc_prefix": gcc_prefix,
            "gcc_options": gcc_options,
            "gcc_option_tokens": clang_tokens,
            "sysroot": sysroot,
            "nostdinc": nostdinc,
            "lang": lang,
            "extra_hash_dirs": extra_hash_dirs,
            "resolved_lang_mode": "c++" if parsed_cpp else "c",
        }
        joined = join_vector_spellings(root, sidecar_key, **clang_inputs)
        joined = join_variable_templates(joined, sidecar_key, **clang_inputs)
        return join_clang_semantics(joined, sidecar_key, **clang_inputs)

    if (
        _expected_acquisition_key is not None
        and joined_key != _expected_acquisition_key
    ):
        raise SnapshotError("header inputs changed before CastXML acquisition started")
    store = ast_cache_store(key, "castxml")
    if not _probe_only and not _coordinated and ast_acquisition_active():
        # Same ordering rule (and reason) as the clang backend above; waiters
        # also get the producer's `(resolved_compiler, force_cpp)` selection.

        def _produce() -> tuple[Element, tuple[str, bool], tuple[str, CxxAbiTarget]]:
            produced_meta: list[tuple[str, bool]] = []
            produced_key: list[tuple[str, CxxAbiTarget]] = []
            produced = castxml_dump(
                headers,
                extra_includes,
                compiler,
                gcc_path=gcc_path,
                gcc_prefix=gcc_prefix,
                gcc_options=gcc_options,
                gcc_option_tokens=gcc_option_tokens,
                sysroot=sysroot,
                nostdinc=nostdinc,
                lang=lang,
                extra_hash_dirs=extra_hash_dirs,
                castxml_bin=castxml_bin,
                _selected_meta_out=produced_meta,
                _surface_key_out=produced_key,
                exported_symbols=exported_symbols,
                _coordinated=True,
                _template_capability=_template_capability,
                _expected_acquisition_key=joined_key,
                run=run,
                check_deadline=check_deadline,
            )
            return produced, produced_meta[-1], produced_key[-1]

        root, selected_meta, surface_key = run_ast_acquisition(
            "castxml",
            joined_key,
            _produce,
            witness=cache_dep_manifest.witnessed,
        )
        if _selected_meta_out is not None:
            _selected_meta_out.append(selected_meta)
        if _surface_key_out is not None:
            _surface_key_out.append(surface_key)
        # The coordinated producer already joined the vector spellings.
        return root

    check_deadline()
    entry = None if _probe_only else store.path(key)
    gate = None if entry is None else cache_dep_manifest.entry_gate(entry)
    if _probe_only:
        _cached_root = None
    elif gate is not None:
        _cached_root = _read_castxml_cache(store, key)
    else:
        store.evict(key)  # a dependency changed (or none recorded): stale
        _cached_root = None
    if _cached_root is not None and gate is not None:
        # The manifest this lookup verified, not one recalled by path.
        cache_dep_manifest.note(gate.manifest)
        check_deadline()
        if _selected_meta_out is not None:
            _selected_meta_out.append((resolved_compiler, force_cpp))
        if _surface_key_out is not None:
            _surface_key_out.append((joined_key, target))
        return _with_clang_facts(_cached_root, force_cpp)

    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as tmp:
        out_xml = Path(tmp.name)

    final_force_cpp = force_cpp
    # A probe never reads the manifest, so it takes no pre-parse witness:
    # that walk hashes every include tree, once per probe.
    parse_deps = cache_dep_manifest.ParseDeps(
        project_roots=()
        if _probe_only
        else (*headers, *extra_includes, *extra_hash_dirs)
    )
    try:
        try:
            root = _run_castxml_attempt(
                cc_bin,
                cc_id,
                headers,
                extra_includes,
                out_xml,
                sysroot=sysroot,
                nostdinc=nostdinc,
                gcc_options=gcc_options,
                gcc_option_tokens=gcc_option_tokens,
                force_cpp=force_cpp,
                castxml_templates=bool(_template_capability),
                castxml_bin=castxml_bin,
                run=run,
                dep_args=parse_deps.args,
                outcome_only=_probe_only,
            )
        except SnapshotError as primary:
            if not _castxml_cpp_retry_allowed(
                primary, force_cpp=force_cpp, headers=headers
            ):
                raise
            log.warning(
                "castxml failed to parse the header(s) under compile.lang: c; the header "
                "contains C++-only constructs (class / namespace / template), so "
                "retrying in C++ mode. Set compile.lang: c++ in .abicheck.yml to "
                "select this directly and silence this warning."
            )
            try:
                root = _run_castxml_attempt(
                    cc_bin,
                    cc_id,
                    headers,
                    extra_includes,
                    out_xml,
                    sysroot=sysroot,
                    nostdinc=nostdinc,
                    gcc_options=gcc_options,
                    gcc_option_tokens=gcc_option_tokens,
                    force_cpp=True,
                    castxml_templates=castxml_supports_templates(castxml_bin),
                    castxml_bin=castxml_bin,
                    run=run,
                    dep_args=parse_deps.args,
                    outcome_only=_probe_only,
                )
                final_force_cpp = True
            except SnapshotError as retry_exc:
                # Both modes failed — surface the originally requested C-mode
                # error (and its hint), not the fallback's, so the diagnostic
                # matches what the user asked for. Mark it as a failed
                # language-mode retry and carry the retry's diagnostics, so
                # the unparseable-header fallback can still attribute it to
                # a header instead of treating it as a toolchain failure.
                primary.language_retry_failed = True
                primary.attribution_stderr = getattr(retry_exc, "stderr", None) or str(
                    retry_exc
                )
                raise primary from None
        if entry is None:  # a probe
            check_deadline()
            return root
        manifest = parse_deps.manifest(
            search_dirs=compiler_search_dirs(cc_bin, cpp=final_force_cpp),
            exclude=is_aggregate_file,
        )
        cache_dep_manifest.note(manifest)
        if manifest is not None:
            cache_dep_manifest.remember(str(entry), manifest)
        if final_force_cpp == force_cpp:
            if _make_key() != key:
                raise SnapshotError(
                    "header inputs changed while CastXML was acquiring L2 "
                    "evidence; discarding the unstable result"
                )
        # A dependency modified mid-parse leaves no manifest: store nothing.
        if (
            final_force_cpp == force_cpp
            and manifest is not None
            and cache_dep_manifest.write_sidecar(entry, manifest)
        ):
            _write_castxml_cache(
                store,
                key,
                out_xml,
                castxml_bin=castxml_bin,
                cc_bin=cc_bin,
                frontend_identity=frontend_identity,
                compiler_identity=compiler_identity,
            )
        check_deadline()
        if _selected_meta_out is not None:
            _selected_meta_out.append((resolved_compiler, final_force_cpp))
        if _surface_key_out is not None:
            _surface_key_out.append(
                (_joined_ast_key(key, final_force_cpp, clang_tokens), target)
            )
        return _with_clang_facts(root, final_force_cpp)
    finally:
        parse_deps.close()
        out_xml.unlink(missing_ok=True)


def _run_castxml_attempt(
    cc_bin: str,
    cc_id: str,
    headers: list[Path],
    extra_includes: list[Path],
    out_xml: Path,
    *,
    sysroot: Path | None,
    nostdinc: bool,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...] = (),
    force_cpp: bool,
    castxml_templates: bool = False,
    castxml_bin: str = "castxml",
    run: CastxmlRunner = run_castxml,
    dep_args: Callable[[], list[str]] = list,
    outcome_only: bool = False,
) -> Element:
    """Run one castxml invocation in a fixed language mode and parse its output.

    *outcome_only* (an unparseable-header probe) keeps the failure checks but
    neither parses the XML nor replays the preprocessor for calling
    conventions: a probe discards its root, and those two steps were most of
    a cold oneDAL probe's Python time. A probe that exits 0 with unreadable
    XML would only fail with a non-header-specific error, which the search
    ignores anyway.

    Writes the aggregate ``#include`` header (``.h`` for C, ``.hpp`` for C++),
    builds and runs the castxml command, and validates the result. Raises
    :class:`SnapshotError` on a non-zero exit, a timeout, or empty/invalid XML —
    leaving *out_xml* in place on success so the caller can cache it. The agg
    header is always cleaned up. Factored out of :func:`_castxml_dump` so the
    C→C++ fallback (G16/A3) can re-run with a different mode without duplicating
    the run/validate plumbing.
    """
    # Detect C++20 concept / requires syntax — castxml's default standard
    # (typically C++17) rejects these, so we override it. Only in C++ mode.
    force_cpp20 = force_cpp and _detect_cpp20_headers(headers)
    agg_ext = ".hpp" if force_cpp else ".h"

    agg_path = write_castxml_aggregate(headers, agg_ext)  # rmtree'd in `finally`

    cmd = _build_castxml_command(
        cc_bin,
        cc_id,
        extra_includes,
        out_xml,
        agg_path,
        sysroot=sysroot,
        nostdinc=nostdinc,
        gcc_options=gcc_options,
        gcc_option_tokens=gcc_option_tokens,
        force_cpp=force_cpp,
        force_cpp20=force_cpp20,
        castxml_templates=castxml_templates,
        castxml_bin=castxml_bin,
    )
    # The depfile request rides only on the parse run, not on the
    # preprocessed-text replays derived from *cmd* below.
    parse_cmd = [*cmd[:-1], *dep_args(), cmd[-1]]

    try:
        try:
            result = run(parse_cmd, timeout=120)
        except subprocess.TimeoutExpired as exc:
            stderr_snippet = ""
            if exc.stderr:
                text = (
                    exc.stderr
                    if isinstance(exc.stderr, str)
                    else exc.stderr.decode("utf-8", errors="replace")
                )
                stderr_snippet = f"\nPartial stderr: {text[:1000].strip()}"
            raise SnapshotError(
                f"castxml timed out after 120 seconds. The header file may contain "
                f"syntax that causes the compiler to hang. Check that the header "
                f"is valid and can be compiled with gcc/g++. The castxml process "
                f"(and any child processes) has been terminated.{stderr_snippet}"
            ) from exc
        if (
            outcome_only
            and result.returncode == 0
            and out_xml.exists()
            and out_xml.stat().st_size > 0
        ):
            return Element("CastXML")
        root = _validate_castxml_output(
            result, out_xml, headers, force_cpp, castxml_bin=castxml_bin
        )
        _record_calling_convention_macros(
            root, cmd, out_xml, agg_path.parent, run, headers
        )
        return root
    finally:
        shutil.rmtree(agg_path.parent, ignore_errors=True)


def _record_calling_convention_macros(
    root: Element,
    cmd: list[str],
    out_xml: Path,
    work_dir: Path,
    run: CastxmlRunner,
    headers: Sequence[Path] = (),
) -> None:
    """Attach the preprocessed text of the declarations spelling a calling
    convention to *root* and to *out_xml* (so the cached AST keeps it); see
    :mod:`.preprocessed_text`. The same run's surviving lines also decide
    which public-header declarations the configuration excluded
    (:mod:`..preprocessor_branches`). A failed preprocess run leaves both
    untouched."""
    present: dict[str, set[int]] = {}
    defined: set[str] = set()
    table = resolve_preprocessed_text(
        cmd,
        root,
        work_dir,
        run,
        lambda t: bool(calling_conventions_in(t)),
        present,
        defined,
    )
    if table is None:
        return
    extra = Element("_")
    attach_preprocessed_text(extra, table)
    attach_preprocessed_text(root, table)
    hidden = hidden_declarations_for_headers(headers, present, defined)
    if hidden is not None:
        attach_hidden_declarations(extra, hidden)
        attach_hidden_declarations(root, hidden)
    data = out_xml.read_bytes()
    close_at = data.rfind(b"</")
    if close_at == -1:
        return
    payload = b"".join(tostring(el) for el in extra)
    out_xml.write_bytes(data[:close_at] + payload + data[close_at:])


class CastxmlBackend:
    """The ``castxml`` :class:`~abicheck.extract.headers.backend_protocol.HeaderAstBackend`.

    *runner* runs one castxml command; *check_deadline* is the scan-deadline
    check between attempts. Defaults: ``dumper_castxml_probe.run_castxml``
    and ``check_scan_deadline``.
    """

    name = "castxml"

    def __init__(
        self,
        runner: CastxmlRunner = run_castxml,
        check_deadline: Callable[[], None] = check_scan_deadline,
    ) -> None:
        self.runner = runner
        self.check_deadline = check_deadline

    def parse(
        self, request: HeaderParseRequest, *, fallback_reason: str | None = None
    ) -> _CastxmlParser:
        """Run castxml for *request* and return its stamped parser.

        Raises :class:`CastxmlRunError` when the castxml run fails.
        """
        r = request
        selected_castxml: list[str] = []
        selected_meta: list[tuple[str, bool]] = []
        surface_keys: list[tuple[str, CxxAbiTarget]] = []

        _dump = functools.partial(
            castxml_dump, run=self.runner, check_deadline=self.check_deadline
        )

        try:
            with cache_dep_manifest.recording() as dependencies:
                xml_root, unparseable = castxml_dump_excluding_unparseable(
                    _dump,
                    r.headers,
                    r.extra_includes,
                    compiler=r.compiler,
                    gcc_path=r.gcc_path,
                    gcc_prefix=r.gcc_prefix,
                    gcc_options=r.gcc_options,
                    gcc_option_tokens=r.gcc_option_tokens,
                    sysroot=r.sysroot,
                    nostdinc=r.nostdinc,
                    lang=r.lang,
                    extra_hash_dirs=r.extra_hash_dirs,
                    _selected_tool_out=selected_castxml,
                    _selected_meta_out=selected_meta,
                    _surface_key_out=surface_keys,
                    exported_symbols=frozenset(r.exported_dynamic | r.exported_static),
                )
        except SnapshotError as exc:
            raise CastxmlRunError(exc) from exc
        plain_char = probe_plain_char_unsigned(
            r.compiler, r.gcc_path, r.gcc_prefix, tuple(r.gcc_option_tokens)
        )
        triple = probe_target_triple(
            r.compiler, r.gcc_path, r.gcc_prefix, tuple(r.gcc_option_tokens)
        )
        parser = _CastxmlParser(
            xml_root,
            r.exported_dynamic,
            r.exported_static,
            public_header_paths=r.public_header_paths,
            public_dir_paths=r.public_dir_paths,
            no_binary_evidence=r.no_binary_evidence,
            plain_char_unsigned=plain_char,
            target_triple=triple,
        )
        for gap in join_gaps(xml_root):
            note_parser_limitation(parser, gap)
        manifest = dependencies.manifest() if surface_keys and not unparseable else None
        raw_key, target = surface_keys[0] if surface_keys else ("", CxxAbiTarget.NONE)
        attach_rebinding(
            parser,
            HeaderRebinding(
                ExportTable.of(
                    r.exported_dynamic,
                    r.exported_static,
                    no_binary_evidence=r.no_binary_evidence,
                ),
                lambda exports: _CastxmlParser(
                    xml_root,
                    set(exports.dynamic),
                    set(exports.static),
                    public_header_paths=r.public_header_paths,
                    public_dir_paths=r.public_dir_paths,
                    no_binary_evidence=exports.no_binary_evidence,
                    plain_char_unsigned=plain_char,
                    target_triple=triple,
                ),
                parser,
                binds_surface=True,
                observation_key=observation_input_key(
                    raw_key, manifest, repr(plain_char), repr(triple)
                ),
                effective_abi=target,
            ),
        )
        meta = selected_meta[0] if selected_meta else (None, None)
        return cast(
            _CastxmlParser,
            record_unparseable_headers(
                _stamp_ast_parser(
                    parser,
                    producer="castxml",
                    executable=selected_castxml[0] if selected_castxml else "castxml",
                    compiler=r.compiler,
                    gcc_path=r.gcc_path,
                    gcc_prefix=r.gcc_prefix,
                    fallback_reason=fallback_reason,
                    resolved_compiler=meta[0],
                    resolved_force_cpp=meta[1],
                    gcc_options=r.gcc_options,
                    gcc_option_tokens=r.gcc_option_tokens,
                ),
                unparseable,
            ),
        )
