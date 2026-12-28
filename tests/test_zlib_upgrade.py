# SPDX-License-Identifier: Apache-2.0
"""Exercise the target checks for the real zlib upgrade runner."""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path
from typing import Any

import pytest

from abiforge.run import elf_release_upgrade as upgrade
from abiforge.run.lzma_upgrade import PROBE as XZ
from abiforge.run.zlib_upgrade import PROBE as ZLIB


@pytest.mark.parametrize(
    ("machine", "expected"), [(62, "EM_X86_64"), (183, "EM_AARCH64")]
)
def test_elf_machine_must_match_the_requested_target(
    tmp_path: Path, machine: int, expected: str
) -> None:
    program = tmp_path / "client"
    ident = b"\x7fELF" + bytes((2, 1, 1)) + bytes(9)
    program.write_bytes(
        ident
        + struct.pack("<HHIQQQIHHHHHH", 2, machine, 1, 0, 0, 0, 0, 64, 0, 0, 0, 0, 0)
    )
    upgrade._require_elf(program, expected)
    other = "EM_X86_64" if expected == "EM_AARCH64" else "EM_AARCH64"
    with pytest.raises(ValueError, match=other):
        upgrade._require_elf(program, other)


def test_qemu_sets_the_zlib_path_in_the_guest_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    header = tmp_path / "zlib.h"
    header.write_text('#define ZLIB_VERSION "1.3.1"\n', encoding="utf-8")
    release = upgrade.Release(header, tmp_path / "libz.so.1")
    arm = upgrade.ArmRuntime(
        tmp_path / "sysroot", tmp_path, "ld.lld-19", "qemu-aarch64"
    )
    client = tmp_path / "client"
    monkeypatch.setenv("LD_LIBRARY_PATH", "/x86_64/tools")

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert command == [
            arm.emulator,
            "-L",
            str(arm.sysroot),
            "-E",
            f"LD_LIBRARY_PATH={release.library.parent}",
            str(client),
        ]
        assert kwargs["env"]["LD_LIBRARY_PATH"] == "/x86_64/tools"
        return subprocess.CompletedProcess(
            command, 0, "\n".join(("1.3.1", *ZLIB.checks)) + "\n", ""
        )

    monkeypatch.setattr(upgrade.subprocess, "run", run)
    assert upgrade._run_client(client, release, arm, ZLIB) == "1.3.1"


def test_readelf_branch_notes_check_the_l2_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    header = tmp_path / "zlib.h"
    old = upgrade.Release(header, tmp_path / "old" / "libz.so.1")
    new = upgrade.Release(header, tmp_path / "new" / "libz.so.1")
    notes = {
        str(old.library): "GNU NT_GNU_BUILD_ID",
        str(new.library): "Properties: AArch64 feature: PAC, BTI\n",
    }
    monkeypatch.setattr(upgrade, "_run", lambda args, cwd: notes[args[-1]])
    l2 = {
        "findings": [
            [
                "BRANCH_PROTECTION_IMPROVED",
                ".note.gnu.property",
                "COMPATIBLE",
                None,
                "(none)",
                "BTI, PAC",
            ]
        ]
    }
    assert upgrade._verify_arm_features(old, new, l2) == {
        "old": [],
        "new": ["BTI", "PAC"],
    }
    with pytest.raises(ValueError, match="differs from readelf"):
        upgrade._verify_arm_features(new, old, l2)


def test_missing_runtime_witness_fails_the_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    header = tmp_path / "lzma.h"
    header.write_text("", encoding="utf-8")
    (tmp_path / "lzma").mkdir()
    (tmp_path / "lzma/version.h").write_text(
        "#define LZMA_VERSION_MAJOR 5\n#define LZMA_VERSION_MINOR 8\n"
        "#define LZMA_VERSION_PATCH 1\n",
        encoding="utf-8",
    )
    release = upgrade.Release(header, tmp_path / XZ.soname)
    client = tmp_path / "client"

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert kwargs["env"]["LD_LIBRARY_PATH"] == str(tmp_path)
        stdout = "\n".join(("5.8.1", *XZ.checks[:-1])) + "\n"
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr(upgrade.subprocess, "run", run)
    with pytest.raises(ValueError, match="expected 5.8.1 and all checks"):
        upgrade._run_client(client, release, None, XZ)
