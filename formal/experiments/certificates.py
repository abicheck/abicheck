# SPDX-License-Identifier: Apache-2.0
"""Index canonical case certificates. Trust the index separately from the bundle."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def encode(value: object) -> bytes:
    return (
        json.dumps(
            value, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
        + b"\n"
    )


def store(out: Path, records: Iterable[dict[str, Any]]) -> None:
    out.mkdir(parents=True)
    index = {}
    with (out / "cases.jsonl").open("xb") as stream:
        for record in records:
            key = record["id"]
            if key in index:
                raise ValueError(f"duplicate case {key}")
            data = encode(record)
            index[key] = [stream.tell(), len(data), hashlib.sha256(data).hexdigest()]
            stream.write(data)
    if not index:
        raise ValueError("empty campaign")
    (out / "index.json").write_bytes(encode(index))


def fetch(out: Path, key: str, trusted_index: Path) -> dict[str, Any]:
    offset, length, digest = json.loads(trusted_index.read_bytes())[key]
    with (out / "cases.jsonl").open("rb") as stream:
        stream.seek(offset)
        data = stream.read(length)
    if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("certificate digest mismatch")
    record: dict[str, Any] = json.loads(data)
    if record["id"] != key or encode(record) != data:
        raise ValueError("certificate identity mismatch")
    return record


def replay(out: Path, trusted_index: Path) -> Iterable[dict[str, Any]]:
    """Stream in storage order, rejecting gaps, reordering and trailing data."""
    index = json.loads(trusted_index.read_bytes())
    if not index:
        raise ValueError("empty campaign")
    with (out / "cases.jsonl").open("rb") as stream:
        for key, (offset, length, digest) in sorted(
            index.items(), key=lambda entry: entry[1][0]
        ):
            if stream.tell() != offset:
                raise ValueError("noncontiguous index")
            data = stream.read(length)
            if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("certificate digest mismatch")
            record = json.loads(data)
            if record["id"] != key or encode(record) != data:
                raise ValueError("certificate identity mismatch")
            yield record
        if stream.read(1):
            raise ValueError("unindexed data")
