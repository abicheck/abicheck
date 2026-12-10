# SPDX-License-Identifier: Apache-2.0
"""The Linux CI bootstrap never runs an unverified micromamba download."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from _workflow_exec import bash_executable

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts/download_micromamba_linux64.sh"


@pytest.mark.skipif(
    sys.platform != "linux"
    or not shutil.which("bash")
    or not shutil.which("sha256sum"),
    reason="requires the Linux bootstrap's shell utilities",
)
def test_pinned_bootstrap_rejects_corrupt_download(tmp_path: Path) -> None:
    mock_bin = tmp_path / "bin"
    mock_bin.mkdir()
    curl = mock_bin / "curl"
    curl.write_text(
        "#!/usr/bin/env bash\n"
        "while (( $# )); do\n"
        '  case "$1" in\n'
        '    --output) dest="$2"; shift ;;\n'
        '    https://*) printf "%s\n" "$1" > "$URL_LOG" ;;\n'
        "  esac\n"
        "  shift\n"
        "done\n"
        "printf 'corrupt binary' > \"$dest\"\n"
    )
    curl.chmod(0o755)
    url_log = tmp_path / "url"
    destination = tmp_path / "micromamba"

    result = subprocess.run(
        [bash_executable(), str(_SCRIPT), str(destination)],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{mock_bin}{os.pathsep}{os.environ['PATH']}",
            "URL_LOG": str(url_log),
        },
        check=False,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "FAILED" in result.stderr
    assert not os.access(destination, os.X_OK)
    assert url_log.read_text().strip() == (
        "https://github.com/mamba-org/micromamba-releases/releases/download/"
        "2.9.0-0/micromamba-linux-64"
    )
