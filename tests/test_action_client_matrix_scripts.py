"""Run the client-matrix Action helper scripts for real.

``run-compare-clients.sh`` must publish only a gate the current run wrote and
never delete a caller file; ``prepare-gcc-plugin.sh`` must reuse a compiler's
installed plugin without asking for that compiler's plugin headers.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _action_run_sh_harness import REQUIRES_POSIX_SHELL
from _workflow_exec import bash_executable, require_bash

pytestmark = REQUIRES_POSIX_SHELL

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "action" / "run-compare-clients.sh"
PREPARE = ROOT / "action" / "prepare-gcc-plugin.sh"

# Stands in for the venv interpreter: `-m abicheck ...` runs FAKE_ABICHECK
# (a bash snippet), anything else is the real interpreter.
_STUB = """#!/usr/bin/env bash
if [[ "$1" == -I && "$2" == -m && "$3" == abicheck ]]; then
  shift 3; printf '%s\\n' "$*" >> "$CALLS"; eval "$FAKE_ABICHECK"; exit $?
fi
if [[ "$1" == -I && "$2" == -c && "$3" == *ensure_gcc_plugin* ]]; then
  printf 'probe %s\\n' "$4" >> "$CALLS"
  [[ " $REUSABLE " == *" $4 "* ]]; exit $?
fi
exec "$REAL_PYTHON" "$@"
"""


def _stub(tmp_path: Path) -> Path:
    stub = tmp_path / "python"
    stub.write_text(_STUB)
    stub.chmod(0o755)
    return stub


def _run(script: Path, args: list[str], tmp_path: Path, **env: str):
    require_bash()
    out = tmp_path / "github_output"
    out.write_text("")
    calls = tmp_path / "calls"
    calls.write_text("")
    full = {
        **os.environ,
        "REAL_PYTHON": sys.executable,
        "CALLS": str(calls),
        "GITHUB_OUTPUT": str(out),
        "RUNNER_TEMP": str(tmp_path),
        "FAKE_ABICHECK": "exit 0",
        "REUSABLE": "",
        **env,
    }
    proc = subprocess.run(
        [bash_executable(), str(script), *args],
        env=full,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc, out.read_text().splitlines(), calls.read_text().splitlines()


@pytest.mark.parametrize(
    ("fake", "code", "gate"),
    [
        ('echo \'{"status": "pass"}\' > "$REPORTS/gate.json"', 0, "pass"),
        (
            'echo \'{"status": "pass_with_approved_break"}\' > "$REPORTS/gate.json"',
            0,
            "pass_with_approved_break",
        ),
        (
            'echo \'{"status": "fail_break"}\' > "$REPORTS/gate.json"; exit 4',
            4,
            "fail_break",
        ),
        ("exit 64", 64, "fail"),  # preflight refusal: no gate written
        ('echo "{" > "$REPORTS/gate.json"; exit 1', 1, "fail"),  # unreadable gate
    ],
)
def test_gate_output_reflects_this_run(tmp_path, fake, code, gate):
    reports = tmp_path / "reports"
    reports.mkdir()
    proc, output, _ = _run(
        RUN,
        [str(_stub(tmp_path)), str(reports), "sdk", "m.yml"],
        tmp_path,
        FAKE_ABICHECK=fake,
        REPORTS=str(reports),
    )
    assert proc.returncode == code, proc.stderr
    assert output == [f"gate={gate}"]


def test_stale_gate_is_neither_published_nor_deleted(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    # A matrix the caller stored where the gate would go: the CLI refuses
    # the collision; the action must not delete it first or report its status.
    caller_file = reports / "gate.json"
    caller_file.write_text(json.dumps({"status": "pass", "clients": {}}))
    proc, output, calls = _run(
        RUN,
        [str(_stub(tmp_path)), str(reports), "sdk", str(caller_file)],
        tmp_path,
        FAKE_ABICHECK="exit 64",
    )
    assert proc.returncode == 64
    assert output == ["gate=fail"]
    assert json.loads(caller_file.read_text())["status"] == "pass"
    assert calls == [f"compare-clients sdk {caller_file}"]


def test_reusable_plugin_skips_its_headers(tmp_path):
    # gcc-a has a reusable plugin; gcc-b needs a build and has headers.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    plugin = tmp_path / "plugin-b"
    (plugin / "include").mkdir(parents=True)
    (plugin / "include" / "gcc-plugin.h").write_text("")
    for name, answer in (("gcc-a", tmp_path / "no-headers"), ("gcc-b", plugin)):
        tool = bin_dir / name
        tool.write_text(f"#!/usr/bin/env bash\necho {answer}\n")
        tool.chmod(0o755)
    # A recording apt-get/sudo, so the test never touches the real system.
    for name in ("apt-get", "sudo"):
        tool = bin_dir / name
        tool.write_text(f'#!/usr/bin/env bash\necho "{name} $*" >> "$CALLS"\n')
        tool.chmod(0o755)
    listing = "printf 'gcc-a\\tgcc-1-plugin-dev\\ngcc-b\\tgcc-2-plugin-dev\\n'"
    fake = f'if [[ "$*" == *--list-gcc* ]]; then {listing}; fi'
    proc, _, calls = _run(
        PREPARE,
        [str(_stub(tmp_path)), "m.yml"],
        tmp_path,
        FAKE_ABICHECK=fake,
        REUSABLE="gcc-a",
        PATH=f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Installing" not in proc.stdout
    assert calls == [
        "project prepare-frontends m.yml --list-gcc",
        "probe gcc-a",
        "probe gcc-b",
        "project prepare-frontends m.yml --build-gcc-plugin",
    ]
