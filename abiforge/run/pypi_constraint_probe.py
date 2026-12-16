# SPDX-License-Identifier: Apache-2.0
"""Compile planned PyPI headers with one explicitly selected frontend."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import BadZipFile

from abicheck.compare.concept_constraints import diff_concept_constraint_tables
from abicheck.dumper_clang_errors import CLANG_AST_TIMEOUT_ENV
from abicheck.extract.cache_dep_manifest import read_depfile
from abicheck.extract.headers.ast_config import (
    MODULE_INTERFACE_SUFFIXES,
    clang_aggregate_text,
    clang_module_input,
)
from abicheck.model import AbiSnapshot
from abicheck.model.concept_constraint import NATIVE_TEXT_CONSTRAINTS
from abicheck.model.header_exclusion_record import excluded_headers_from_toolchain
from abicheck.model.header_parse_coverage import header_parse_excluded
from abicheck.serialization import load_snapshot
from abiforge.checkers.abicheck_cli import ABICHECK
from abiforge.checkers.tools import run_tool
from abiforge.run.header_coverage import Profile

from .pypi_constraint_coverage import (
    constrained_declaration_changes,
    constraint_coverage,
    coverage_gate_passes,
)
from .pypi_constraint_plan import Wheel, _archive, cxx_constraint_entries, header_index
from .pypi_constraint_summary import COMPLETE_SUMMARY_STATUSES, Scope, _wheel_pair
from .pypi_wheel_coverage import (
    _compare,
    _compiler_include_roots,
    _header_dump_argv,
    _relative_path,
)

_PHASES = {
    "cpu": (),
    "host": ("-fsycl", "--offload-new-driver", "--offload-host-only"),
    "device": ("-fsycl", "-fsycl-device-only"),
}


def _platform_target(platform: str) -> str | None:
    if platform in ("win_amd64", "win32", "win_arm64"):
        arch = {"win_amd64": "x86_64", "win32": "i686", "win_arm64": "aarch64"}
        return f"{arch[platform]}-pc-windows-msvc"
    if match := re.fullmatch(r"macosx_(\d+)_(\d+)_(x86_64|arm64)", platform):
        major, minor, arch = match.groups()
        return f"{arch}-apple-macosx{major}.{minor}"
    if match := re.fullmatch(
        r"(?:manylinux\w*|linux)_(x86_64|i686|aarch64|ppc64le|s390x|riscv64)", platform
    ):
        return f"{match[1]}-unknown-linux-gnu"
    return None


def materialize_headers(wheel: Wheel, local: Path | None, target: Path) -> list[Path]:
    """Extract validated header paths and discover their wheel include roots."""
    include_dirs = set()
    with ExitStack() as stack:
        archive = _archive(wheel, local, stack)
        headers = header_index(archive, wheel.filename)
        for key in sorted(
            headers,
            key=lambda name: archive.getinfo(headers[name].source).header_offset,
        ):
            path = PurePosixPath(key)
            dest = target / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(headers[key].source) as source, dest.open("wb") as output:
                shutil.copyfileobj(source, output)
            include_dirs.update(
                target / parent for parent in _compiler_include_roots(path)
            )
    return sorted(include_dirs)


def _pair_key(sides: dict[str, Wheel]) -> str:
    return hashlib.sha256(
        json.dumps(
            [(wheel.filename, wheel.sha256) for wheel in sides.values()]
        ).encode()
    ).hexdigest()


def _checkpoint_batch(out: Path, receipt: dict[str, Any]) -> None:
    checkpoint = out / ".receipt.tmp"
    checkpoint.write_text(json.dumps(receipt, sort_keys=True) + "\n", encoding="utf-8")
    checkpoint.replace(out / "receipt.json")


def _entry_batches(entries: list[str], size: int | None) -> list[list[str]]:
    ordinary = [
        entry
        for entry in entries
        if PurePosixPath(entry).suffix.lower() not in MODULE_INTERFACE_SUFFIXES
    ]
    modules = [
        [entry]
        for entry in entries
        if PurePosixPath(entry).suffix.lower() in MODULE_INTERFACE_SUFFIXES
    ]
    size = size or max(1, len(ordinary))
    return [
        ordinary[start : start + size] for start in range(0, len(ordinary), size)
    ] + modules


def _capture_batches(
    groups: list[list[str]],
    out: Path,
    capture: Callable[[list[str], Path], dict[str, Any]],
    *,
    split_failures: bool,
    on_batch: Callable[[list[dict[str, Any]]], None] | None = None,
) -> list[dict[str, Any]]:
    """Keep the original diagnostics and use only leaf attempts for coverage."""
    results = []

    def attempt(entries: list[str], directory: Path) -> None:
        receipt = capture(entries, directory)
        _checkpoint_batch(directory, receipt)
        if (
            split_failures
            and len(entries) > 1
            and receipt["status"] in {"dump_failed", "constraint_evidence_partial"}
        ):
            middle = len(entries) // 2
            for index, half in enumerate((entries[:middle], entries[middle:]), 1):
                attempt(half, directory / f"retry-{index}")
        else:
            results.append(receipt)
            if on_batch is not None:
                on_batch(results)

    for index, entries in enumerate(groups, 1):
        attempt(entries, out / f"batch-{index:04d}")
    return results


def _compare_compiled_headers(
    args: argparse.Namespace,
    sides: dict[str, Wheel],
    locations: dict[Wheel, tuple[Path, list[Path]] | str],
    probes: dict[str, dict[str, Any]],
    on_progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    entries = [
        entry
        for entry, evidence in probes.items()
        if all(side["status"] == "compiled" for side in evidence.values())
    ]
    entry_set = set(entries)
    excluded = [entry for entry in probes if entry not in entry_set]
    receipt: dict[str, Any] = {"entries": entries, "excluded_entries": excluded}
    if not entries:
        return {**receipt, "status": "no_jointly_compiled_headers"}
    out = args.out / "comparisons" / _pair_key(sides)
    groups = _entry_batches(entries, args.comparison_batch_size)
    (out / "receipt.json").unlink(missing_ok=True)
    for checkpoint in out.glob("batch-*/**/receipt.json"):
        checkpoint.unlink()
    split_failures = getattr(args, "split_failed_batches", False)
    if len(groups) == 1 and not split_failures:
        batch = _compare_batch(args, sides, locations, entries, out)
        _checkpoint_batch(out, batch)
        result = {**receipt, **batch}
        if on_progress is not None:
            on_progress(result)
        return result

    def capture(entries: list[str], directory: Path) -> dict[str, Any]:
        return _compare_batch(args, sides, locations, entries, directory)

    def publish(batches: list[dict[str, Any]]) -> None:
        if on_progress is not None:
            on_progress({**receipt, "status": "in_progress", "batches": batches})

    batches = _capture_batches(
        groups, out, capture, split_failures=split_failures, on_batch=publish
    )
    completed = sum(batch["status"] == "reported" for batch in batches)
    status = (
        "reported"
        if completed == len(batches)
        else "partial"
        if completed
        else "no_comparison_completed"
    )
    return {**receipt, "status": status, "batches": batches}


def _compiler_options(args: argparse.Namespace, side: str) -> tuple[str, ...]:
    return (*args.compiler_option, *getattr(args, f"{side}_compiler_option", ()))


def _retry_entries(
    path: Path, args: argparse.Namespace
) -> dict[tuple[str, ...], list[str]]:
    """Select missing AST evidence from summaries for this compiler scope."""
    with args.plan.open(encoding="utf-8") as plan:
        planned = {
            _wheel_pair(row): set(
                cxx_constraint_entries(row.get("changed_headers", []))[0]
            )
            for row in map(json.loads, plan)
            if any(tag.rsplit("-", 1)[-1] == args.platform for tag in row["tags"])
        }
    pending: dict[tuple[str, ...], list[str]] = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            scope = Scope(**row["scope"])
            if args.project and row["project"] not in args.project:
                continue
            if (scope.platform, scope.frontend, scope.language, scope.standard) != (
                args.platform,
                args.frontend,
                args.language,
                args.standard,
            ) or not all(
                scope.accepts(
                    [
                        *args.phase_args,
                        "-x",
                        args.language,
                        f"-std={args.standard}",
                        *_compiler_options(args, side),
                        "retry-input",
                    ]
                )
                for side in ("old", "new")
            ):
                raise ValueError(
                    f"retry summary has a different compiler scope: {row['scope']}"
                )
            pair = _wheel_pair(row)
            if pair in pending:
                raise ValueError(f"duplicate wheel pair in retry summary: {pair}")
            if pair not in planned:
                raise ValueError(
                    f"retry summary wheel pair is absent from the plan: {pair}"
                )
            selected = set(row["pending"])
            if not selected <= planned[pair]:
                raise ValueError("retry summary selects entries outside the wheel plan")
            if not selected and row["status"] not in COMPLETE_SUMMARY_STATUSES:
                raise ValueError(
                    f"retry summary has no planned headers for incomplete pair: {pair}"
                )
            pending[pair] = sorted(selected)
    return pending


def _capture_dependencies(
    args: argparse.Namespace,
    root: Path,
    headers: list[Path],
    include_args: list[str],
    out: Path,
    side: str,
    env: dict[str, str],
) -> dict[str, Any]:
    entry = clang_module_input(headers)
    if entry is None:
        entry = out / f"dependencies-{side}.hpp"
        entry.write_text(clang_aggregate_text(headers), encoding="utf-8")
    depfile = out / f"dependencies-{side}.d"
    depfile.unlink(missing_ok=True)
    command = [
        args.compiler,
        *args.phase_args,
        f"-std={args.standard}",
        "-x",
        args.language,
        *_compiler_options(args, side),
        *include_args,
        "-M",
        "-MF",
        str(depfile),
        str(entry),
    ]
    try:
        result = run_tool(
            command, out / f"dependencies-{side}.log", timeout=args.timeout, env=env
        )
    except OSError as exc:
        return {"status": "unavailable", "argv": command, "error": str(exc)}
    paths = read_depfile(depfile) if result.exit == 0 else None
    if paths is None:
        return {"status": "unavailable", **result.to_json()}
    wheel_root = root.resolve()
    members = {
        path.relative_to(wheel_root).as_posix()
        for name in paths
        if (path := Path(name)).is_relative_to(wheel_root)
    }
    return {
        "status": "recorded",
        "wheel_entries": sorted(members),
        "depfile": depfile.name,
        **result.to_json(),
    }


def _dump_headers(
    args: argparse.Namespace,
    location: tuple[Path, list[Path]],
    entries: list[str],
    out: Path,
    label: str,
    *,
    constraints_only: bool = False,
) -> tuple[str | None, dict[str, Any]]:
    context = None if args.frontend == "cpu" else args.frontend
    options = _compiler_options(args, label)
    if context == "host":
        selector = (
            "--offload-host-only" if args.legacy_sycl_host else "--offload-new-driver"
        )
        options = (selector, *options)
    profile = Profile(args.compiler, context)
    timeout = args.comparison_timeout or args.timeout
    cache_variable = "LOCALAPPDATA" if sys.platform == "win32" else "XDG_CACHE_HOME"
    root, includes = location
    snapshot = out / f"{label}.json.zst"
    snapshot.unlink(missing_ok=True)
    include_args = [
        arg for path in (*includes, *args.include) for arg in ("-I", str(path))
    ]
    headers = [root / entry for entry in entries]
    command = _header_dump_argv(
        headers,
        include_args,
        profile,
        args.language,
        args.standard,
        options,
        snapshot,
        entrypoint=(sys.executable, "-m", "abiforge.run._constraint_snapshot")
        if constraints_only
        else ABICHECK,
    )
    # A dump killed by its outer timeout cannot clean up its raw AST.
    # Keep scratch files and cached ASTs in the same disposable directory.
    dependencies = None
    with TemporaryDirectory(prefix="ast-cache-", dir=out) as ast_cache:
        scratch_dir = str(Path(ast_cache).resolve())
        env = {
            **os.environ,
            cache_variable: scratch_dir,
            "TMPDIR": scratch_dir,
            "TEMP": scratch_dir,
            "TMP": scratch_dir,
        }
        if args.comparison_timeout is not None:
            env[CLANG_AST_TIMEOUT_ENV] = str(args.comparison_timeout)
        result = run_tool(
            command,
            out / f"dump-{label}.log",
            timeout=timeout,
            env=env,
        )
        if (
            getattr(args, "record_dependencies", False)
            and result.exit == 0
            and snapshot.is_file()
        ):
            dependencies = _capture_dependencies(
                args, root, headers, include_args, out, label, env
            )
    metadata = {
        **result.to_json(),
        "ast_timeout_seconds": env.get(CLANG_AST_TIMEOUT_ENV, "120"),
    }
    if dependencies is not None:
        metadata["dependencies"] = dependencies
    return (
        str(snapshot) if result.exit == 0 and snapshot.is_file() else None
    ), metadata


def _compare_batch(
    args: argparse.Namespace,
    sides: dict[str, Wheel],
    locations: dict[Wheel, tuple[Path, list[Path]] | str],
    entries: list[str],
    out: Path,
) -> dict[str, Any]:
    receipt: dict[str, Any] = {"entries": entries}
    out.mkdir(parents=True, exist_ok=True)
    report_path = out / "compare.json"
    report_path.unlink(missing_ok=True)
    timeout = args.comparison_timeout or args.timeout
    dumps = {}
    snapshots = []
    for label, wheel in sides.items():
        location = locations[wheel]
        assert not isinstance(location, str)
        snapshot, dumps[label] = _dump_headers(
            args,
            location,
            entries,
            out,
            label,
            constraints_only=args.constraint_report_only,
        )
        if snapshot is not None:
            snapshots.append(snapshot)
    receipt["dumps"] = dumps
    if len(snapshots) != 2:
        return {**receipt, "status": "dump_failed"}
    if args.constraint_report_only:
        return {**receipt, **_compare_constraint_snapshots(*snapshots, report_path)}
    comparison = _compare(snapshots, out, timeout)
    if comparison["status"] == "reported":
        report = json.loads(report_path.read_text(encoding="utf-8"))
        receipt["header_context"] = (report.get("analysis_assurance") or {}).get(
            "header_context_status"
        )
        receipt["constraint_findings"] = [
            {
                key: change.get(key)
                for key in ("kind", "symbol", "old_value", "new_value")
            }
            for change in report["changes"]
            if change["kind"].startswith(("static_assert_", "concept_"))
        ]
    return {**receipt, **comparison}


def _snapshot_dropped_headers(snapshot: AbiSnapshot) -> list[str]:
    return sorted(
        set(header_parse_excluded(snapshot))
        | set(excluded_headers_from_toolchain(snapshot.ast_toolchain))
    )


def _compare_constraint_snapshots(old: str, new: str, report: Path) -> dict[str, Any]:
    tables = []
    dropped_headers = {}
    for side, path in (("old", old), ("new", new)):
        snapshot = load_snapshot(path)
        table = snapshot.cxx_concept_constraints
        if not snapshot.from_headers or table is None:
            return {"status": "constraint_evidence_unavailable", "side": side}
        dropped = _snapshot_dropped_headers(snapshot)
        if dropped:
            dropped_headers[side] = dropped
        tables.append(table)
        del snapshot
    if dropped_headers:
        return {
            "status": "constraint_evidence_partial",
            "dropped_headers": dropped_headers,
        }
    before, after = tables
    if (NATIVE_TEXT_CONSTRAINTS in before) != (NATIVE_TEXT_CONSTRAINTS in after):
        return {"status": "constraint_evidence_incomparable"}
    findings = [
        {
            "kind": change.kind.value,
            "symbol": change.symbol,
            "description": change.description,
            "old_value": change.old_value,
            "new_value": change.new_value,
        }
        for change in diff_concept_constraint_tables(before, after)
    ]
    result = {
        "status": "reported",
        "comparison_scope": "clang_constraint_tables",
        "constraint_findings": findings,
        "constrained_declarations": constrained_declaration_changes(before, after),
    }
    report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return {**result, "report": str(report)}


def _capture_one_sided_constraints(
    args: argparse.Namespace,
    sides: dict[str, Wheel],
    locations: dict[Wheel, tuple[Path, list[Path]] | str],
    probes: dict[str, dict[str, Any]],
    on_progress: Callable[[dict[str, list[dict[str, Any]]]], None] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    captures = {}
    base = args.out / "one-sided" / _pair_key(sides)
    for checkpoint in base.glob("*/batch-*/**/receipt.json"):
        checkpoint.unlink()
    for side, other in (("old", "new"), ("new", "old")):
        entries = [
            entry
            for entry, evidence in probes.items()
            if evidence[side]["status"] == "compiled"
            and evidence[other]["status"] == "entry_absent"
        ]
        if not entries:
            continue
        location = locations[sides[side]]
        assert not isinstance(location, str)

        def publish(batches: list[dict[str, Any]]) -> None:
            if on_progress is not None:
                on_progress({**captures, side: batches})

        captures[side] = _capture_batches(
            _entry_batches(entries, args.comparison_batch_size),
            base / side,
            partial(_capture_side_batch, args, location, side),
            split_failures=getattr(args, "split_failed_batches", False),
            on_batch=publish,
        )
    return captures


def _capture_side_batch(
    args: argparse.Namespace,
    location: tuple[Path, list[Path]],
    side: str,
    entries: list[str],
    out: Path,
) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    snapshot, dump = _dump_headers(
        args, location, entries, out, side, constraints_only=True
    )
    report = out / "constraints.json"
    report.unlink(missing_ok=True)
    receipt: dict[str, Any] = {
        "entries": entries,
        "dump": dump,
        "status": "dump_failed",
        "capture_scope": "header_entry_translation_unit",
    }
    if snapshot is None:
        return receipt
    facts = load_snapshot(snapshot)
    dropped = _snapshot_dropped_headers(facts)
    table = facts.cxx_concept_constraints if facts.from_headers else None
    del facts
    if dropped:
        receipt.update(status="constraint_evidence_partial", dropped_headers=dropped)
    elif table is None:
        receipt["status"] = "constraint_evidence_unavailable"
    else:
        with report.open("w", encoding="utf-8") as stream:
            json.dump(table, stream, indent=2)
            stream.write("\n")
        receipt.update(
            status="captured", report=str(report), constraint_table_entries=len(table)
        )
    return receipt


def _compile_input(
    args: argparse.Namespace,
    cache: dict[Wheel, tuple[Path, list[Path]] | str],
    header_unit: Path,
    wheel: Wheel,
    source: str | Path,
    options: tuple[str, ...],
    kind: str,
) -> dict[str, Any]:
    location = cache[wheel]
    if isinstance(location, str):
        return {"status": "headers_unavailable", "error": location}
    root, includes = location
    path = source if isinstance(source, Path) else root / _relative_path(source)
    if not path.is_file():
        return {"status": "entry_absent"}
    argv = [
        args.compiler,
        *args.phase_args,
        f"-std={args.standard}",
        "-x",
        args.language,
        "-fsyntax-only",
        *options,
    ]
    for include in (*includes, *args.include):
        argv.extend(("-I", str(include)))
    if kind == "header" and path.suffix.lower() not in MODULE_INTERFACE_SUFFIXES:
        argv.extend(("-include", str(path), str(header_unit)))
    else:
        argv.append(str(path))
    key = hashlib.sha256(
        json.dumps([wheel.filename, wheel.sha256, kind, str(source), options]).encode()
    )
    log = args.out / f"{key.hexdigest()}.log"
    try:
        result = run_tool(argv, log, timeout=args.timeout)
    except OSError as exc:
        return {
            "status": "compiler_unavailable",
            "error": str(exc),
            "argv": argv,
        }
    status = (
        "timeout"
        if result.timed_out
        else "compiled"
        if result.exit == 0
        else "compiler_rejected"
    )
    evidence = {"status": status, **result.to_json()}
    if status == "compiler_rejected":
        with log.with_name(log.name + ".stderr").open(encoding="utf-8") as errors:
            for line in errors:
                if match := re.search(r"(?:^|: )((?:fatal )?error: .+)", line):
                    evidence["primary_diagnostic"] = match[1].strip()
                    break
    return evidence


def _finish_pair(
    args: argparse.Namespace,
    sides: dict[str, Wheel],
    cache: dict[Wheel, tuple[Path, list[Path]] | str],
    row: dict[str, Any],
    selection: str,
    counts: Counter[str],
) -> None:
    pair_dir = args.out / "pairs" / _pair_key(sides)
    pair_dir.mkdir(parents=True, exist_ok=True)
    if args.compare_constraints or args.capture_one_sided_constraints:
        _checkpoint_batch(pair_dir, {**row, "checkpoint_status": "syntax_complete"})

    def checkpoint_progress(key: str, value: Any) -> None:
        current = {**row, key: value, "checkpoint_status": "ast_in_progress"}
        current["constraint_coverage"] = constraint_coverage(current, selection)
        _checkpoint_batch(pair_dir, current)

    if args.compare_constraints:
        row["constraint_comparison"] = _compare_compiled_headers(
            args,
            sides,
            cache,
            row["probes"],
            partial(checkpoint_progress, "constraint_comparison"),
        )
        counts[f"comparison_{row['constraint_comparison']['status']}"] += 1
    if args.capture_one_sided_constraints:
        row["one_sided_constraint_capture"] = _capture_one_sided_constraints(
            args,
            sides,
            cache,
            row["probes"],
            partial(checkpoint_progress, "one_sided_constraint_capture"),
        )
        for batches in row["one_sided_constraint_capture"].values():
            counts.update(f"one_sided_{batch['status']}" for batch in batches)
    if args.constraint_report_only or (
        args.capture_one_sided_constraints and not args.compare_constraints
    ):
        coverage = constraint_coverage(row, selection)
        row["constraint_coverage"] = coverage
        counts[f"constraint_coverage_{coverage['status']}"] += 1
        if args.require_complete and not coverage_gate_passes(row, coverage):
            counts["incomplete_pairs"] += 1
    _checkpoint_batch(pair_dir, {**row, "checkpoint_status": "finished"})


def _selected_headers(
    args: argparse.Namespace, row: dict[str, Any], headers: dict[str, Any]
) -> tuple[list[str], str]:
    retry = getattr(args, "retry_entries", None)
    if retry is not None:
        selected = retry.get(_wheel_pair(row), [])
        selection = "explicit"
    elif args.header:
        selected = sorted(set(args.header))
        selection = "explicit"
    elif args.all_changed:
        selected, inventory_only = cxx_constraint_entries(
            row.get("changed_headers", [])
        )
        if inventory_only:
            row["non_cxx_include_entries"] = inventory_only
        selection = "all_changed"
    else:
        selected, _ = cxx_constraint_entries(sorted(headers))
        selection = "candidates"
    return selected, selection


def _compiler_version(args: argparse.Namespace) -> dict[str, Any]:
    version_log = args.out / "compiler-version.log"
    try:
        version = run_tool(
            [args.compiler, "--version"], version_log, timeout=args.timeout
        )
        version_receipt = version.to_json()
        if version.exit == 0:
            version_receipt["version"] = version_log.read_text(encoding="utf-8").strip()
    except OSError as exc:
        version_receipt = {"error": str(exc)}
    return version_receipt


def _probe_status(row: dict[str, Any], selected: list[str], all_changed: bool) -> str:
    if selected:
        return "attempted"
    elif row["status"] == "inventory_unavailable":
        return "inventory_unavailable"
    elif all_changed and row.get("non_cxx_include_entries"):
        return "no_cxx_entries"
    elif row["status"] == "changed_headers" and "candidate_headers" not in row:
        return "scan_required"
    else:
        return "no_selected_candidates"


def run_campaign(args: argparse.Namespace) -> Counter[str]:
    counts: Counter[str] = Counter(pairs=0)
    version_receipt = _compiler_version(args)
    with (
        args.plan.open(encoding="utf-8") as plan,
        (args.out / "receipts.jsonl").open("w", encoding="utf-8") as receipts,
        TemporaryDirectory(prefix="headers-", dir=args.out) as scratch,
        ThreadPoolExecutor(args.workers) as pool,
    ):
        # Force-include the header from an empty TU so pragma once and
        # headers already included by the configured prelude behave normally.
        header_unit = Path(scratch) / "header-probe"
        header_unit.touch()
        cache: dict[Wheel, tuple[Path, list[Path]] | str] = {}
        probes: dict[tuple[Wheel, str, tuple[str, ...]], dict[str, Any]] = {}
        consumers: dict[tuple[Wheel, Path, tuple[str, ...]], dict[str, Any]] = {}

        def ensure_headers(wheel: Wheel) -> None:
            if wheel in cache:
                return
            key = hashlib.sha256(
                f"{wheel.filename}:{wheel.sha256}".encode()
            ).hexdigest()
            root = Path(scratch) / key
            try:
                includes = materialize_headers(wheel, args.wheel_dir, root)
                includes.extend(
                    root / _relative_path(path) for path in args.wheel_include
                )
                cache[wheel] = root, includes
            except (BadZipFile, OSError, ValueError) as exc:
                cache[wheel] = str(exc)

        def compile_header(job: tuple[Wheel, str, tuple[str, ...]]) -> dict[str, Any]:
            return _compile_input(args, cache, header_unit, *job, "header")

        def compile_consumer(
            job: tuple[Wheel, Path, tuple[str, ...]],
        ) -> dict[str, Any]:
            return _compile_input(args, cache, header_unit, *job, "consumer")

        def compile_consumers(
            sides: dict[str, Wheel], options: dict[str, tuple[str, ...]]
        ) -> dict[str, Any]:
            new_consumers = sorted(
                {
                    (wheel, source, options[side])
                    for side, wheel in sides.items()
                    for source in args.consumer
                    if (wheel, source, options[side]) not in consumers
                },
                key=lambda job: (job[0].filename, job[1], job[2]),
            )
            for wheel in dict.fromkeys(wheel for wheel, _, _ in new_consumers):
                ensure_headers(wheel)
            consumers.update(
                zip(
                    new_consumers,
                    pool.map(compile_consumer, new_consumers),
                    strict=True,
                )
            )
            return {
                str(source): {
                    side: consumers[wheel, source, options[side]]
                    for side, wheel in sides.items()
                }
                for source in args.consumer
            }

        for line in plan:
            row = json.loads(line)
            if args.project and row["project"] not in args.project:
                continue
            if not any(tag.rsplit("-", 1)[-1] == args.platform for tag in row["tags"]):
                continue
            sides = {side: Wheel(**row[side]) for side in ("old", "new")}
            options = {side: _compiler_options(args, side) for side in sides}
            headers = row.get("candidate_headers", {})
            selected, selection = _selected_headers(args, row, headers)
            if not selected and getattr(args, "retry_entries", None) is not None:
                continue
            jobs = {
                (wheel, entry, options[side])
                for side, wheel in sides.items()
                for entry in selected
                if args.capture_one_sided_constraints
                or headers.get(entry, {}).get(side) != "absent"
            }
            missing = sorted(
                jobs - probes.keys(), key=lambda job: (job[0].filename, job[1], job[2])
            )
            for wheel in dict.fromkeys(wheel for wheel, _, _ in missing):
                ensure_headers(wheel)
            probes.update(zip(missing, pool.map(compile_header, missing), strict=True))
            if args.consumer:
                row["consumers"] = compile_consumers(sides, options)
            row["probe_frontend"] = args.frontend
            row["probe_compiler"] = version_receipt
            row["probe_status"] = _probe_status(row, selected, args.all_changed)
            row["probes"] = {
                entry: {
                    side: probes.get(
                        (wheel, entry, options[side]), {"status": "entry_absent"}
                    )
                    for side, wheel in sides.items()
                }
                for entry in selected
            }
            _finish_pair(args, sides, cache, row, selection, counts)
            counts["pairs"] += 1
            for result in row["probes"].values():
                counts.update(side["status"] for side in result.values())
            print(json.dumps(row, sort_keys=True), file=receipts, flush=True)
    return counts


def _configure_compiler(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> None:
    explicit_target = any(
        flag in ("--target", "-target") or flag.startswith("--target=")
        for flag in args.compiler_option
    )
    if not explicit_target and args.platform != "any":
        target = _platform_target(args.platform)
        if target is None:
            parser.error(
                "use --compiler-option=--target=TRIPLE for this wheel platform"
            )
        args.compiler_option.insert(0, f"--target={target}")
    args.phase_args = (
        ("-fsycl", "--offload-host-only")
        if args.legacy_sycl_host
        else _PHASES[args.frontend]
    )


def _validate_arguments(
    args: argparse.Namespace, parser: argparse.ArgumentParser
) -> None:
    if args.timeout <= 0 or args.workers < 1:
        parser.error("--timeout and --workers must be positive")
    if args.comparison_timeout is not None and args.comparison_timeout <= 0:
        parser.error("--comparison-timeout must be positive")
    if args.comparison_batch_size is not None and args.comparison_batch_size < 1:
        parser.error("--comparison-batch-size must be positive")
    if args.constraint_report_only and not args.compare_constraints:
        parser.error("--constraint-report-only requires --compare-constraints")
    if args.split_failed_batches and not (
        args.compare_constraints or args.capture_one_sided_constraints
    ):
        parser.error("--split-failed-batches requires AST comparison or capture")
    if args.require_complete and not (
        args.constraint_report_only
        and (args.all_changed or args.header or args.retry_from)
    ):
        parser.error(
            "--require-complete needs --constraint-report-only and an explicit header selection"
        )
    if args.legacy_sycl_host and args.frontend != "host":
        parser.error("--legacy-sycl-host requires --frontend host")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform", required=True, help="Exact wheel platform tag")
    parser.add_argument("--project", action="append", default=[])
    entries = parser.add_mutually_exclusive_group()
    entries.add_argument("--header", action="append", default=[])
    entries.add_argument("--all-changed", action="store_true")
    entries.add_argument(
        "--retry-from",
        type=Path,
        help="Recheck pending headers from a pypi_constraint_summary JSONL",
    )
    parser.add_argument("--wheel-dir", type=Path)
    parser.add_argument("--wheel-include", action="append", default=[])
    parser.add_argument("--include", type=Path, action="append", default=[])
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--frontend", choices=sorted(_PHASES), required=True)
    parser.add_argument("--legacy-sycl-host", action="store_true")
    parser.add_argument(
        "--require-complete", action="store_true", help="Require AST coverage"
    )
    parser.add_argument(
        "--record-dependencies",
        action="store_true",
        help="Save a compiler dependency report for each successfully captured AST",
    )
    parser.add_argument("--compiler-option", action="append", default=[])
    for side in ("old", "new"):
        parser.add_argument(
            f"--{side}-compiler-option",
            action="append",
            default=[],
            help=f"Append a compiler option for the {side} wheel only",
        )
    parser.add_argument(
        "--consumer",
        type=Path,
        action="append",
        default=[],
        help="Compile a standalone client in both wheel contexts",
    )
    parser.add_argument(
        "--compare-constraints",
        action="store_true",
        help="Compare grouped AST snapshots for headers accepted by both compilers",
    )
    parser.add_argument(
        "--constraint-report-only",
        action="store_true",
        help="Report the L2 constraint detector findings without an overall ABI verdict",
    )
    parser.add_argument(
        "--capture-one-sided-constraints",
        action="store_true",
        help="Capture constraint tables for headers present on only one side",
    )
    parser.add_argument("--language", choices=("c", "c++"), default="c++")
    parser.add_argument("--standard", default="c++20")
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument(
        "--comparison-timeout",
        type=float,
        help="Per-command timeout for the grouped snapshots and comparison",
    )
    parser.add_argument(
        "--comparison-batch-size",
        type=int,
        help="Maximum number of jointly compiled headers per AST comparison",
    )
    parser.add_argument(
        "--split-failed-batches",
        action="store_true",
        help="Retry failed or partial AST captures in smaller header groups",
    )
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    _validate_arguments(args, parser)
    args.consumer = list(dict.fromkeys(source.resolve() for source in args.consumer))
    for source in args.consumer:
        if not source.is_file():
            parser.error(f"consumer source does not exist: {source}")
    for entry in (*args.header, *args.wheel_include):
        try:
            _relative_path(entry)
        except ValueError as exc:
            parser.error(str(exc))
    _configure_compiler(args, parser)
    if args.retry_from is not None:
        if not args.constraint_report_only:
            parser.error("--retry-from requires --constraint-report-only")
        try:
            args.retry_entries = _retry_entries(args.retry_from, args)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(str(exc))
        if args.retry_entries and not any(args.retry_entries.values()):
            print(json.dumps({"pairs": 0, "nothing_to_retry": len(args.retry_entries)}))
            return 0
    args.out.mkdir(parents=True, exist_ok=True)
    counts = run_campaign(args)
    print(json.dumps(counts, sort_keys=True))
    return int(
        args.require_complete
        and (not counts["pairs"] or bool(counts["incomplete_pairs"]))
    )


if __name__ == "__main__":
    raise SystemExit(main())
