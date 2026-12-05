# SPDX-License-Identifier: Apache-2.0
"""ABICHECK_SNAPSHOT_ZSTD_LEVEL changes how hard a baseline-class zstd write
compresses, never what a reader decodes."""

from __future__ import annotations

import json
import zipfile

import pytest
import zstandard

from abicheck.snapshot_io import (
    ZSTD_LEVEL_BASELINE,
    read_snapshot_text,
    write_snapshot_text,
)
from abicheck.storage.bundle_archive import BundleArchiveWriter
from abicheck.storage.snapshot_codec import write_snapshot_text_stream
from abicheck.storage.zstd_level import ZSTD_LEVEL_ENV, baseline_zstd_level

# Compressible enough that level 1 and level 19 frames differ in size.
_TEXT = json.dumps(
    {"functions": [{"name": f"fn_{i}", "ret": "int", "i": i} for i in range(3000)]}
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, ZSTD_LEVEL_BASELINE),
        ("", ZSTD_LEVEL_BASELINE),
        ("3", 3),
        (" 1 ", 1),
        ("22", 22),
        ("0", ZSTD_LEVEL_BASELINE),
        ("23", ZSTD_LEVEL_BASELINE),
        ("-5", ZSTD_LEVEL_BASELINE),
        ("fast", ZSTD_LEVEL_BASELINE),
        ("3.5", ZSTD_LEVEL_BASELINE),
    ],
)
def test_level_resolution(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv(ZSTD_LEVEL_ENV, raising=False)
    else:
        monkeypatch.setenv(ZSTD_LEVEL_ENV, raw)
    assert baseline_zstd_level() == expected


def _frame_for_level(level: int) -> bytes:
    return zstandard.ZstdCompressor(level=level).compress(_TEXT.encode())


def _write(writer: str, path, **kw) -> bytes:
    if writer == "text":
        write_snapshot_text(_TEXT, path, **kw)
    else:
        write_snapshot_text_stream(iter([_TEXT]), path, **kw)
    return path.read_bytes()


@pytest.mark.parametrize("level", [1, 3, 19])
@pytest.mark.parametrize("writer", ["text", "stream"])
def test_snapshot_writers_honour_level_and_round_trip(
    tmp_path, monkeypatch, level, writer
):
    monkeypatch.delenv(ZSTD_LEVEL_ENV, raising=False)
    explicit = _write(writer, tmp_path / "explicit.json.zst", zstd_level=level)
    default = _write(writer, tmp_path / "default.json.zst")
    monkeypatch.setenv(ZSTD_LEVEL_ENV, str(level))
    path = tmp_path / "env.json.zst"
    assert _write(writer, path) == explicit
    assert (explicit == default) == (level == ZSTD_LEVEL_BASELINE)
    assert read_snapshot_text(path) == _TEXT


def test_explicit_level_wins_over_env(tmp_path, monkeypatch):
    monkeypatch.delenv(ZSTD_LEVEL_ENV, raising=False)
    cache = _write("text", tmp_path / "a.json.zst", zstd_level=3)
    monkeypatch.setenv(ZSTD_LEVEL_ENV, "19")
    assert _write("text", tmp_path / "b.json.zst", zstd_level=3) == cache


@pytest.mark.parametrize("level", [1, 3, 19])
def test_bundle_archive_blobs_honour_level(tmp_path, monkeypatch, level):
    monkeypatch.setenv(ZSTD_LEVEL_ENV, str(level))
    path = tmp_path / "a.zip"
    with BundleArchiveWriter(path) as writer:
        digest = writer.put_blob(_TEXT.encode())
        writer.write_manifest({"blobs": [digest]})
    with zipfile.ZipFile(path) as zf:
        (member,) = [n for n in zf.namelist() if n.startswith("blobs/")]
        stored = zf.read(member)
    assert stored == _frame_for_level(level)
    assert zstandard.ZstdDecompressor().decompress(stored) == _TEXT.encode()
