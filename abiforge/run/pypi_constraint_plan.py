# SPDX-License-Identifier: Apache-2.0
"""Resolve a PyPI matrix into a reproducible header constraint campaign plan."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import BadZipFile, ZipFile

from packaging.utils import parse_wheel_filename
from packaging.version import Version

from .pypi_wheel_coverage import (
    _HEADER_SUFFIXES,
    _include_roots,
    _relative_path,
    _scheme_path,
)
from .pypi_wheel_ranges import RemoteWheel

_TOKEN = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|'
    r"(?P<constraint>\b(?:_Static_assert|static_assert|requires)\b)"
)
_MAX_HEADER_BYTES = 16 * 1024 * 1024
_OTHER_INCLUDE_MEMBERS = {
    ".f90": "fortran_source",
    ".fi": "fortran_include",
    ".mod": "fortran_module",
    ".txt": "text_document",
}


def cxx_constraint_entries(entries: Iterable[str]) -> tuple[list[str], dict[str, str]]:
    """Select translation-unit entries while retaining include-tree inventory."""
    selected = []
    excluded = {}
    for entry in entries:
        path = PurePosixPath(entry)
        reason = (
            "format_configuration"
            if path.name in {".clang-format", "_clang-format"}
            else _OTHER_INCLUDE_MEMBERS.get(path.suffix.lower())
        )
        if reason:
            excluded[entry] = reason
        else:
            selected.append(entry)
    return selected, excluded


@dataclass(frozen=True)
class Wheel:
    filename: str
    url: str
    sha256: str


@dataclass
class Pair:
    project: str
    old: Wheel
    new: Wheel
    tags: list[str]


@dataclass(frozen=True)
class Header:
    source: str
    size: int
    crc: int


def wheel_pairs(matrix: dict[str, Any], projects: set[str]) -> list[Pair]:
    pairs: dict[tuple[str, Wheel, Wheel], Pair] = {}
    for project, entry in sorted(matrix["projects"].items()):
        if projects and project not in projects:
            continue
        for tag, releases in sorted(entry["tags"].items()):
            if len(releases) != 2:
                continue
            old, new = sorted(releases, key=Version)
            for old_artifact in releases[old]:
                for new_artifact in releases[new]:
                    prior, current = Wheel(**old_artifact), Wheel(**new_artifact)
                    key = project, prior, current
                    pairs.setdefault(
                        key, Pair(project, prior, current, [])
                    ).tags.append(tag)
    return list(pairs.values())


def recorded_pairs(lines: Iterable[str], projects: set[str]) -> list[Pair]:
    """Replay the wheel coordinates recorded in an earlier campaign."""
    pairs = []
    for line in lines:
        row = json.loads(line)
        if projects and row["project"] not in projects:
            continue
        old, new = (
            Wheel(row[side], row["wheel_urls"][side], row["wheel_sha256"][side])
            for side in ("old", "new")
        )
        pairs.append(Pair(row["project"], old, new, row["tags"]))
    return pairs


def _archive(wheel: Wheel, directory: Path | None, stack: ExitStack) -> ZipFile:
    parse_wheel_filename(wheel.filename)
    if Path(wheel.filename).name != wheel.filename or "\\" in wheel.filename:
        raise ValueError(f"invalid wheel filename: {wheel.filename!r}")
    local = directory / wheel.filename if directory is not None else None
    if local is not None and local.is_file():
        stream = stack.enter_context(local.open("rb"))
        if hashlib.file_digest(stream, "sha256").hexdigest() != wheel.sha256:
            raise ValueError(f"wheel hash differs from PyPI: {wheel.filename}")
        stream.seek(0)
    else:
        stream = stack.enter_context(RemoteWheel(wheel.url))
    return stack.enter_context(ZipFile(stream))


def _header(path: PurePosixPath) -> bool:
    return path.parts[0] != ".dist-info" and (
        path.suffix.lower() in _HEADER_SUFFIXES or bool(_include_roots(path))
    )


def header_index(archive: ZipFile, filename: str) -> dict[str, Header]:
    distribution, version, *_ = filename.split("-")
    stem = f"{distribution}-{version}"
    result = {}
    for member in archive.infolist():
        if member.is_dir():
            continue
        path = _scheme_path(_relative_path(member.filename), stem)
        if _header(path):
            name = path.as_posix()
            if name in result:
                raise ValueError(f"duplicate header identity: {name!r}")
            result[name] = Header(member.filename, member.file_size, member.CRC)
    return result


def constraint_hint(text: str) -> bool:
    """Select a source candidate. Macro expansion and compilation are later phases."""
    return any(match.group("constraint") is not None for match in _TOKEN.finditer(text))


def _hints(
    wheel: Wheel,
    headers: dict[str, Header],
    requested: set[str],
    directory: Path | None,
) -> dict[str, str]:
    result = {}
    with ExitStack() as stack:
        archive = _archive(wheel, directory, stack)
        for name in sorted(
            requested,
            key=lambda key: archive.getinfo(headers[key].source).header_offset,
        ):
            header = headers[name]
            if header.size > _MAX_HEADER_BYTES:
                result[name] = "scan_size_limit"
                continue
            with archive.open(header.source) as stream:
                content = stream.read(_MAX_HEADER_BYTES + 1)
            if len(content) > _MAX_HEADER_BYTES:
                result[name] = "scan_size_limit"
            else:
                result[name] = (
                    "constraint_spelling"
                    if constraint_hint(content.decode("utf-8", "replace"))
                    else "no_spelling"
                )
    return result


def _index(wheel: Wheel, directory: Path | None) -> dict[str, Header] | str:
    try:
        with ExitStack() as stack:
            return header_index(_archive(wheel, directory, stack), wheel.filename)
    except (BadZipFile, OSError, ValueError) as exc:
        return str(exc)


def _pair_row(
    pair: Pair, indexes: dict[Wheel, dict[str, Header] | str]
) -> dict[str, Any]:
    old, new = indexes[pair.old], indexes[pair.new]
    row = asdict(pair)
    if isinstance(old, str) or isinstance(new, str):
        row.update(
            status="inventory_unavailable",
            errors={
                label: error
                for label, error in (("old", old), ("new", new))
                if isinstance(error, str)
            },
        )
        return row
    changed = [
        key
        for key in sorted(old.keys() | new.keys())
        if key not in old
        or key not in new
        or (old[key].size, old[key].crc) != (new[key].size, new[key].crc)
    ]
    row.update(
        status="changed_headers"
        if changed
        else "header_metadata_equal"
        if old or new
        else "no_header_members",
        old_headers=len(old),
        new_headers=len(new),
        changed_headers=changed,
    )
    return row


def make_plan(
    pairs: list[Pair], directory: Path | None, *, workers: int, scan: bool
) -> list[dict[str, Any]]:
    wheels = list(
        dict.fromkeys(wheel for pair in pairs for wheel in (pair.old, pair.new))
    )
    with ThreadPoolExecutor(workers) as pool:
        indexes = dict(
            zip(
                wheels,
                pool.map(lambda wheel: _index(wheel, directory), wheels),
                strict=True,
            )
        )
        rows = [_pair_row(pair, indexes) for pair in pairs]
        if not scan:
            return rows
        requests: dict[Wheel, set[str]] = defaultdict(set)
        for pair, row in zip(pairs, rows, strict=True):
            changed, _ = cxx_constraint_entries(row.get("changed_headers", []))
            if changed:
                for wheel in (pair.old, pair.new):
                    index = indexes[wheel]
                    assert isinstance(index, dict)
                    requests[wheel].update(index.keys() & set(changed))

        def fetch(wheel: Wheel) -> dict[str, str]:
            index = indexes[wheel]
            assert isinstance(index, dict)
            try:
                return _hints(wheel, index, requests[wheel], directory)
            except (BadZipFile, OSError, ValueError) as exc:
                return dict.fromkeys(requests[wheel], f"scan_failed: {exc}")

        hints = dict(zip(requests, pool.map(fetch, requests), strict=True))
        for pair, row in zip(pairs, rows, strict=True):
            candidates = {}
            old_hints = hints.get(pair.old, {})
            new_hints = hints.get(pair.new, {})
            changed, _ = cxx_constraint_entries(row.get("changed_headers", []))
            for key in changed:
                old = old_hints.get(key, "absent")
                new = new_hints.get(key, "absent")
                if old not in ("absent", "no_spelling") or new not in (
                    "absent",
                    "no_spelling",
                ):
                    candidates[key] = {"old": old, "new": new}
            row["candidate_headers"] = candidates
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Matrix JSON or archived campaign JSONL"
    )
    parser.add_argument(
        "--recorded-pairs", action="store_true", help="Reuse archived wheel coordinates"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wheel-dir", type=Path)
    parser.add_argument("--project", action="append", default=[])
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Read changed header payloads to select compiler candidates",
    )
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    projects = set(args.project)
    open_source = gzip.open if args.source.suffix == ".gz" else open
    with open_source(args.source, "rt", encoding="utf-8") as stream:
        pairs = (
            recorded_pairs(stream, projects)
            if args.recorded_pairs
            else wheel_pairs(json.load(stream), projects)
        )
    if not pairs:
        parser.error("no comparable wheel pairs selected")
    rows = make_plan(pairs, args.wheel_dir, workers=args.workers, scan=args.scan)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    inventory = Counter(row["status"] for row in rows)
    print(json.dumps({"pairs": len(rows), "inventory": inventory}))
    return int(
        bool(inventory["inventory_unavailable"])
        or any(
            status.startswith(("scan_failed", "scan_size_limit"))
            for row in rows
            for entry in row.get("candidate_headers", {}).values()
            for status in entry.values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
