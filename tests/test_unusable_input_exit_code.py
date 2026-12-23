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

"""A supplied file the run cannot use is a usage error (64), on every route.

``docs/reference/exit-codes.md`` promises ``64`` for "an unreadable/unrecognised
input". Exit ``1`` is an analysis that failed on usable input, and in CI it is
also a severity-policy failure, so a mistyped consumer or a corrupt baseline
read as an ABI finding. The oracle is the documented number, asked of the real
process entry point (``main``'s own exit remap included).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from abicheck.cli import main
from abicheck.elf_metadata import ElfMetadata
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.serialization import snapshot_to_json

USAGE = 64


def _run(*args: str | Path) -> Result:
    return CliRunner().invoke(main, [str(a) for a in args])


def _snapshot(path: Path, *names: str) -> Path:
    path.write_text(
        snapshot_to_json(
            AbiSnapshot(
                library="libfoo.so.1",
                version="1",
                functions=[
                    Function(
                        name=n,
                        mangled=n,
                        return_type="int",
                        visibility=Visibility.PUBLIC,
                    )
                    for n in names
                ],
                from_headers=True,
                elf=ElfMetadata(soname="libfoo.so.1"),
            )
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    return _snapshot(tmp_path / "old.json", "f"), _snapshot(tmp_path / "new.json", "f")


# ── the --used-by consumer ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "content",
    [b"#!/bin/sh\nexec app\n", b"", b"\x7fELF", b"\x7fELF\x02\x01\x01" + b"\0" * 9],
    ids=["script", "empty", "elf-magic-only", "elf-ident-only"],
)
def test_an_unreadable_consumer_is_a_usage_error(
    pair: tuple[Path, Path], tmp_path: Path, content: bytes
) -> None:
    app = tmp_path / "app"
    app.write_bytes(content)
    result = _run("compare", *pair, "--used-by", app)
    assert result.exit_code == USAGE, result.output
    assert "--used-by consumer" in result.output


@pytest.mark.skipif(sys.platform != "linux", reason="needs an ELF program at hand")
def test_an_unread_library_table_stays_an_analysis_failure(
    pair: tuple[Path, Path],
) -> None:
    """Negative control: the consumer is readable, the operands load, and only
    the library's export table is recorded as unread. That is exit 1."""
    result = _run("compare", *pair, "--used-by", Path(sys.executable).resolve())
    assert result.exit_code == 1, result.output
    assert "--used-by library" in result.output


# ── the suppression file ─────────────────────────────────────────────────────

_RULE = "version: 1\nsuppressions:\n  - symbol: f\n"
_REFUSED_FILES = {
    "expired": (_RULE + "    reason: r\n    expires: 2020-01-01\n", "strict"),
    "no-reason": (_RULE, "require_justification"),
    "blank-reason": (_RULE + "    reason: ''\n", "require_justification"),
    "malformed": ("version: 1\nsuppressions: 7\n", "strict"),
    "not-yaml": ("suppressions: [\n", "strict"),
}
_SHAPES = ("pair", "no-baseline", "directories")


def _suppressed_compare(
    pair: tuple[Path, Path], tmp_path: Path, shape: str, text: str, key: str | None
) -> Result:
    rules = tmp_path / "rules.yml"
    rules.write_text(text, encoding="utf-8")
    config = tmp_path / "config.yml"
    config.write_text(
        f"suppression: {{{key}: true}}\n" if key else "{}\n", encoding="utf-8"
    )
    operands: list[str | Path]
    if shape == "pair":
        operands = list(pair)
    elif shape == "no-baseline":
        operands = [pair[1], "--no-baseline"]
    else:
        operands = []
        for side, path in zip(("old", "new"), pair, strict=True):
            directory = tmp_path / f"{side}-dir"
            directory.mkdir(exist_ok=True)
            (directory / "libfoo.json").write_bytes(path.read_bytes())
            operands.append(directory)
    return _run("compare", *operands, "--suppress", rules, "--config", config)


@pytest.mark.parametrize("shape", _SHAPES)
@pytest.mark.parametrize("case", sorted(_REFUSED_FILES))
def test_a_refused_suppression_file_is_a_usage_error(
    pair: tuple[Path, Path], tmp_path: Path, case: str, shape: str
) -> None:
    """One file, one exit code: why the file is refused does not change it."""
    text, key = _REFUSED_FILES[case]
    result = _suppressed_compare(pair, tmp_path, shape, text, key)
    assert result.exit_code == USAGE, result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize("case", ["expired", "no-reason"])
def test_without_the_strict_setting_the_same_file_is_accepted(
    pair: tuple[Path, Path], tmp_path: Path, case: str
) -> None:
    """Negative control: only the opted-into setting refuses these files."""
    result = _suppressed_compare(pair, tmp_path, "pair", _REFUSED_FILES[case][0], None)
    assert result.exit_code == 0, result.output


# ── the operands ─────────────────────────────────────────────────────────────


def _truncated_elf() -> bytes:
    """A 64-bit header whose section table lies past the end of the file."""
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    header[16:20] = b"\x03\x00\x3e\x00"  # ET_DYN, x86-64
    header[20:24] = b"\x01\x00\x00\x00"
    header[40:48] = (0x4000).to_bytes(8, "little")  # e_shoff
    header[52:64] = b"\x40\x00\x38\x00\x00\x00\x40\x00\x05\x00\x04\x00"
    return bytes(header)


_FACTS = '{"artifact_type": "abicheck.bundle-facts", '
_BAD_OPERANDS = {
    "snapshot-cut-short.json": b'{"library": "libfoo.so.1", ',
    "snapshot-wrong-shape.json": b'{"library": "l", "version": "1", "functions": 7}',
    "snapshot-future.json": b'{"library": "l", "version": "1", "schema_version": 9999}',
    "snapshot-not-utf8.json": b'{"library": "\xff\xfe"}',
    "facts-cut-short.json": (_FACTS + '"schema_version": 1, ').encode(),
    "facts-future.json": (_FACTS + '"schema_version": 9999}').encode(),
    "facts-wrong-shape.json": (
        _FACTS + '"schema_version": 1, "per_library_snapshots": 7}'
    ).encode(),
    "elf-truncated.so": _truncated_elf(),
}


@pytest.fixture(params=sorted(_BAD_OPERANDS))
def bad_operand(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    path = tmp_path / request.param
    path.write_bytes(_BAD_OPERANDS[request.param])
    return path


@pytest.mark.parametrize("side", ["old", "new"])
def test_a_corrupt_operand_is_a_usage_error(
    pair: tuple[Path, Path], bad_operand: Path, side: str
) -> None:
    operands = (bad_operand, pair[1]) if side == "old" else (pair[0], bad_operand)
    result = _run("compare", *operands)
    assert result.exit_code == USAGE, result.output
    assert "Traceback" not in result.output


def test_a_corrupt_bundle_baseline_is_a_usage_error_against_a_directory(
    pair: tuple[Path, Path], bad_operand: Path, tmp_path: Path
) -> None:
    if not bad_operand.name.startswith("facts-"):
        pytest.skip("a plain file against a directory is a member, not a baseline")
    directory = tmp_path / "lib"
    directory.mkdir()
    (directory / "libfoo.json").write_bytes(pair[1].read_bytes())
    result = _run("compare", bad_operand, directory)
    assert result.exit_code == USAGE, result.output


@pytest.mark.parametrize("command", ["dump", "audit"])
def test_a_corrupt_single_operand_is_a_usage_error(
    tmp_path: Path, command: str
) -> None:
    binary = tmp_path / "libfoo.so"
    binary.write_bytes(_truncated_elf())
    args = (
        ("dump", binary, "-o", tmp_path / "out.json")
        if command == "dump"
        else ("compare", binary, "--no-baseline")
    )
    result = _run(*args)
    assert result.exit_code == USAGE, result.output


@pytest.mark.parametrize("content", [b"text", _truncated_elf()], ids=["text", "elf"])
@pytest.mark.parametrize("command", ["tree", "compare"])
def test_an_unreadable_deps_binary_is_a_usage_error(
    tmp_path: Path, command: str, content: bytes
) -> None:
    for root in ("a", "b"):
        (tmp_path / root).mkdir()
        (tmp_path / root / "app").write_bytes(content)
    args: tuple[str | Path, ...] = ("tree", tmp_path / "a" / "app")
    if command == "compare":
        roots = (f"old={tmp_path / 'a'}", f"new={tmp_path / 'b'}")
        args = ("compare", "app", "--root", roots[0], "--root", roots[1])
    result = _run("deps", *args)
    assert result.exit_code == USAGE, result.output


@pytest.mark.parametrize("command", ["dump", "audit", "compare"])
def test_a_failed_analysis_of_a_usable_input_stays_exit_1(
    pair: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    """Negative control: the file is fine, the toolchain is not."""
    from abicheck.errors import SnapshotError

    def broken(*args: object, **kwargs: object) -> AbiSnapshot:
        raise SnapshotError("castxml exited with 1")

    monkeypatch.setattr("abicheck.dumper.dump", broken)
    binary = tmp_path / "libfoo.so"
    binary.write_bytes(_truncated_elf())
    args: dict[str, tuple[str | Path, ...]] = {
        "dump": ("dump", binary, "-o", tmp_path / "out.json"),
        "audit": ("compare", binary, "--no-baseline"),
        "compare": ("compare", binary, pair[1]),
    }
    result = _run(*args[command])
    assert result.exit_code == 1, result.output
    assert "castxml exited with 1" in result.output
