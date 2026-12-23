# SPDX-License-Identifier: Apache-2.0
"""Capture, validate and pack every client baseline a client matrix declares.

``capture-baselines`` is the creating half of ``compare-clients``: it reads
the same matrix (:mod:`.client_matrix_spec`), resolves each library's
profile through the same ``profile-map`` selection
(:func:`.bundle_facts_library_overrides.select_release_profiles`), and
writes the archive ``compare-clients`` reads, keyed by each client's
``baseline-member`` (or its name). Nothing is written to the output path
until every client's capture has been checked for library, depth, header and
frontend coverage.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ..deadline import run_bounded
from ..errors import SnapshotError
from .child_process import abicheck_child_command
from .client_frontends import (
    FRONTEND_PRODUCERS,
    ResolvedLibrary,
    check_client_frontends,
    resolve_client_libraries,
)
from .client_matrix import ClientProfile
from .client_matrix_spec import ClientMatrix
from .release_bundle_facts_dump import RELEASE_PROFILE_MAP_ENV

#: The capture timeout per distinct client configuration.
CAPTURE_TIMEOUT_S = 6 * 60 * 60


class BaselineCaptureError(RuntimeError):
    """A capture failed or did not cover what the matrix requires."""


@dataclass(frozen=True)
class CapturedClient:
    client: str
    member: str
    libraries: dict[str, dict[str, str]]
    #: The client whose capture this one reuses (identical inputs), if any.
    reused_from: str | None = None


@dataclass(frozen=True)
class CaptureResult:
    output: Path
    packed: bool
    clients: tuple[CapturedClient, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": "abicheck.client-baseline-capture/v1",
            "output": str(self.output),
            "packed": self.packed,
            "clients": [
                {
                    "client": c.client,
                    "member": c.member,
                    "reused_from": c.reused_from,
                    "libraries": c.libraries,
                }
                for c in self.clients
            ],
        }


def member_name(client: ClientProfile) -> str:
    """The archive entry ``compare-clients`` selects for *client*."""
    return client.baseline_member or client.name


def capture_client_baselines(
    matrix: ClientMatrix,
    sdk: Path,
    output: Path,
    *,
    label: str | None,
    depth: str = "headers",
    build_gcc_plugin: bool = False,
    notify: Callable[[str], None] = lambda _line: None,
) -> CaptureResult:
    clients = matrix.clients
    if output.resolve() in matrix.inputs:
        raise BaselineCaptureError(f"Output would overwrite an input: {output}")
    members = [member_name(c) for c in clients]
    if len(set(members)) != len(members):
        raise BaselineCaptureError(
            "Clients must select distinct baseline-member names in one archive"
        )
    plans = {c.name: resolve_client_libraries(c) for c in clients}
    for client in clients:
        if not plans[client.name]:
            raise BaselineCaptureError(
                f"client {client.name}: {client.config} declares no release.libraries"
            )
    for client in clients:
        _require_headers(client, plans[client.name], sdk)
    check_client_frontends(clients, build_gcc_plugin=build_gcc_plugin)
    budgets = {c.name: decode_budget(c) for c in clients}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".abicheck-capture-", dir=output.parent
    ) as tmp:
        work = Path(tmp)
        env = dict(os.environ, ABICHECK_SNAPSHOT_CACHE_WRITE="1")
        env.setdefault("ABICHECK_TEMPORARY_SNAPSHOT_DIR", str(work / "cache"))
        captured: dict[tuple[str, ...], tuple[str, Path]] = {}
        files: list[Path] = []
        results = []
        for client in clients:
            key = _capture_key(client, plans[client.name])
            reused = captured.get(key)
            target = work / "profiles" / member_name(client)
            target.parent.mkdir(parents=True, exist_ok=True)
            if reused is None:
                notify(f"Capturing client {client.name}")
                # The .zip suffix selects the G40 archive format.
                raw = work / "captures" / f"{client.name}.bundlefacts.zip"
                raw.parent.mkdir(parents=True, exist_ok=True)
                _dump(client, sdk, raw, label=label, depth=depth, env=env)
                shutil.copyfile(raw, target)
                captured[key] = (client.name, target)
            else:
                notify(f"Client {client.name} reuses the capture of {reused[0]}")
                shutil.copyfile(reused[1], target)
            libraries = validate_client_capture(
                client.name,
                target,
                plans[client.name],
                depth=depth,
                sdk=sdk,
                max_json_object_nodes=budgets[client.name],
            )
            files.append(target)
            results.append(
                CapturedClient(
                    client.name,
                    member_name(client),
                    libraries,
                    None if reused is None else reused[0],
                )
            )
        staged = work / "result.zip"
        packed = len(clients) > 1 or clients[0].baseline_member is not None
        if packed:
            from abicheck.storage.client_baseline_archive import (
                DEFAULT_PACK_JSON_NODES,
                pack_client_baselines,
            )

            pack_client_baselines(
                staged,
                files,
                max_json_nodes=max(
                    [DEFAULT_PACK_JSON_NODES]
                    + [b for b in budgets.values() if b is not None]
                ),
            )
            for client in clients:
                validate_client_capture(
                    client.name,
                    staged,
                    plans[client.name],
                    depth=depth,
                    profile=member_name(client),
                    sdk=sdk,
                    max_json_object_nodes=budgets[client.name],
                )
        else:
            shutil.copyfile(files[0], staged)
        os.replace(staged, output)
    return CaptureResult(output, packed, tuple(results))


def decode_budget(client: ClientProfile) -> int | None:
    """``resource_limits.max_bundle_facts_decode_nodes`` from *client*'s config.

    The matrix names each config explicitly -- an operator's deliberate
    choice, not an auto-discovered file -- so it may raise the budget past
    the default, exactly as an explicit ``--config`` does for ``compare``.
    """
    from .bundle_facts_stored_request import (
        BundleFactsCompareError,
        load_request_config,
        resolve_max_json_object_nodes_cfg,
    )

    try:
        cfg = load_request_config(client.config)
    except BundleFactsCompareError as exc:
        raise BaselineCaptureError(f"client {client.name}: {exc}") from exc
    return resolve_max_json_object_nodes_cfg(
        cfg.resource_limits_max_bundle_facts_decode_nodes if cfg else None,
        config_explicit=True,
        default=0,
    )


def _require_headers(
    client: ClientProfile, plan: Mapping[str, ResolvedLibrary], sdk: Path
) -> None:
    # The release dump expands header inputs with expand_header_inputs; apply
    # the same contract here so preflight and dump cannot disagree (a missing
    # path, or a directory with no supported header file, is refused).
    from abicheck.dry_run_estimate import expand_header_inputs
    from abicheck.errors import ValidationError

    for item in plan.values():
        for header in item.headers:
            path = Path(header)
            path = path if path.is_absolute() else sdk / path
            try:
                expand_header_inputs([path])
            except ValidationError as exc:
                raise BaselineCaptureError(
                    f"client {client.name}, library {item.library}: "
                    f"required header {header} is missing from {sdk} ({exc})"
                ) from exc


def _capture_key(
    client: ClientProfile, plan: Mapping[str, ResolvedLibrary]
) -> tuple[str, ...]:
    """Identical config file and identical resolved per-library contexts
    give byte-identical capture inputs; nothing weaker (a matching .so name)
    is treated as equivalent."""
    return (
        str(client.config.resolve()),
        *(
            f"{lib}={item.profile}:{item.context!r}"
            for lib, item in sorted(plan.items())
        ),
    )


def _dump(
    client: ClientProfile,
    sdk: Path,
    target: Path,
    *,
    label: str | None,
    depth: str,
    env: dict[str, str],
) -> None:
    args = [
        *abicheck_child_command(),
        "dump",
        str(sdk),
        "--config",
        str(client.config),
        "--depth",
        depth,
        "--bundle-facts-out",
        str(target),
    ]
    if label:
        args.extend(["--label", label])
    child = dict(env)
    child.pop(RELEASE_PROFILE_MAP_ENV, None)
    if client.profile_map:
        child[RELEASE_PROFILE_MAP_ENV] = json.dumps(dict(client.profile_map))
    try:
        code = run_bounded(args, env=child, timeout=CAPTURE_TIMEOUT_S).returncode
    except subprocess.TimeoutExpired as exc:
        raise BaselineCaptureError(f"client {client.name}: capture timed out") from exc
    if code:
        raise BaselineCaptureError(f"client {client.name}: dump exited with {code}")


def validate_client_capture(
    client: str,
    path: Path,
    plan: Mapping[str, ResolvedLibrary],
    *,
    depth: str,
    profile: str | None = None,
    sdk: Path | None = None,
    max_json_object_nodes: int | None = None,
) -> dict[str, dict[str, str]]:
    """Check a capture covers *plan*; return per-library provenance.

    *max_json_object_nodes* is the decode budget the capture is read back
    with (``None``: the storage default); :func:`decode_budget` gives the one
    the client's own config declares, so the capture validates under the
    same limit its ``dump`` and later ``compare-clients`` read it with."""
    from abicheck.storage.bundle_facts_codec import load_bundle_facts
    from abicheck.storage.client_baseline_archive import (
        CLIENT_BASELINE_PROFILE_ENV,
    )

    previous = os.environ.get(CLIENT_BASELINE_PROFILE_ENV)
    try:
        if profile is None:
            os.environ.pop(CLIENT_BASELINE_PROFILE_ENV, None)
        else:
            os.environ[CLIENT_BASELINE_PROFILE_ENV] = profile
        facts = load_bundle_facts(path, max_json_object_nodes=max_json_object_nodes)
    except (OSError, ValueError, SnapshotError) as exc:
        raise BaselineCaptureError(
            f"client {client}: unreadable capture: {exc}"
        ) from exc
    finally:
        if previous is None:
            os.environ.pop(CLIENT_BASELINE_PROFILE_ENV, None)
        else:
            os.environ[CLIENT_BASELINE_PROFILE_ENV] = previous
    report: dict[str, dict[str, str]] = {}
    for library, item in sorted(plan.items()):
        where = f"client {client}, library {library}"
        key = _capture_key_for(facts, library)
        snapshot = facts.per_library_snapshots.get(key)
        if snapshot is None:
            raise BaselineCaptureError(f"{where}: missing from the capture")
        if key in facts.degraded_members:
            raise BaselineCaptureError(
                f"{where}: capture degraded: {facts.degraded_members[key]}"
            )
        producer = snapshot.ast_producer or ""
        if depth != "binary":
            if not snapshot.from_headers or snapshot.elf_only_mode:
                raise BaselineCaptureError(
                    f"{where}: header depth not reached (headers not processed)"
                )
            if snapshot.ast_toolchain_supported is False:
                # Only an explicit unsupported-CastXML override produces this;
                # it is not eligible to become a strict baseline.
                reasons = "; ".join(snapshot.ast_toolchain_unsupported_reasons)
                raise BaselineCaptureError(
                    f"{where}: header frontend toolchain is unsupported"
                    + (f": {reasons}" if reasons else "")
                )
            if snapshot.ast_fallback_reason:
                raise BaselineCaptureError(
                    f"{where}: header frontend fell back: {snapshot.ast_fallback_reason}"
                )
            dropped = _dropped_required_headers(snapshot, item, sdk)
            if dropped:
                raise BaselineCaptureError(
                    f"{where}: header parse excluded required header(s) "
                    f"{', '.join(dropped)}"
                )
            if item.headers and not _has_header_declarations(snapshot, item, sdk):
                raise BaselineCaptureError(
                    f"{where}: no declaration from headers {', '.join(item.headers)}"
                )
            accepted = FRONTEND_PRODUCERS.get(item.context.frontend)
            if accepted is not None and producer not in accepted:
                raise BaselineCaptureError(
                    f"{where}: profile {item.profile} selects frontend "
                    f"{item.context.frontend}, capture recorded {producer or 'none'}"
                )
        report[library] = {
            "profile": item.profile,
            "frontend": producer,
            "compiler": item.compiler or "",
            "depth": "headers" if snapshot.from_headers else "binary",
            "compile_args": " ".join(snapshot.ast_compile_args),
        }
    return report


def _has_header_declarations(
    snapshot: object, item: ResolvedLibrary, sdk: Path | None
) -> bool:
    """A declaration located in one of *item*'s headers or include roots
    proves its header set was parsed (umbrella headers declare nothing
    themselves; their included headers sit under an include root)."""
    roots = []
    for raw in (*item.headers, *item.includes):
        path = Path(raw)
        if not path.is_absolute() and sdk is not None:
            path = sdk / path
        roots.append(path.resolve(strict=False))
    roots.extend(r.parent for r in list(roots) if r.suffix)
    declarations = getattr(snapshot, "declarations", None)
    for family in ("functions", "variables", "types", "enums"):
        for decl in getattr(declarations, family, None) or ():
            location = getattr(decl, "source_location", None)
            if not location:
                continue
            path = Path(location.rsplit(":", 1)[0] if ":" in location else location)
            if not roots or (sdk is None and not path.is_absolute()):
                return True
            resolved = path.resolve(strict=False)
            if any(resolved == r or resolved.is_relative_to(r) for r in roots):
                return True
    # A typedef-only header records its declarations in the typedef maps,
    # which carry no location. Count only a typedef whose recorded origin is
    # one of the provided public headers (ADR-015), never one from a system
    # or private header. The required headers are parsed as one translation
    # unit, so a header absent from the exclusion records (checked above)
    # was part of that parse.
    from abicheck.model.vocabulary import ScopeOrigin

    origins = getattr(snapshot, "typedef_origins", None) or {}
    return any(origin == ScopeOrigin.PUBLIC_HEADER for origin in origins.values())


def _resolve(raw: str, sdk: Path | None) -> Path:
    path = Path(raw)
    if not path.is_absolute() and sdk is not None:
        path = sdk / path
    return path.resolve(strict=False)


def _dropped_required_headers(
    snapshot: object, item: ResolvedLibrary, sdk: Path | None
) -> list[str]:
    """Required headers the Clang retry or the CastXML unparseable-header
    pass recorded as excluded from the parse."""
    from abicheck.model.header_exclusion_record import excluded_headers_from_toolchain
    from abicheck.model.header_parse_coverage import header_parse_excluded

    excluded = {
        _resolve(raw, sdk)
        for raw in (
            *header_parse_excluded(snapshot),  # type: ignore[arg-type]
            *excluded_headers_from_toolchain(getattr(snapshot, "ast_toolchain", None)),
        )
    }
    if not excluded:
        return []
    dropped = []
    for header in item.headers:
        root = _resolve(header, sdk)
        if any(e == root or e.is_relative_to(root) for e in excluded):
            dropped.append(header)
    return dropped


def _capture_key_for(facts: object, library: str) -> str:
    """The capture's canonical key for a ``release.libraries`` filename
    (``libfoo.so.1`` is stored under ``libfoo.so``)."""
    snapshots = getattr(facts, "per_library_snapshots", {})
    if library in snapshots:
        return library
    for key, filename in (getattr(facts, "library_filenames", None) or {}).items():
        if filename == library or Path(filename).name == library:
            return str(key)
    for key in snapshots:
        if library.startswith(f"{key}."):
            return str(key)
    return library
