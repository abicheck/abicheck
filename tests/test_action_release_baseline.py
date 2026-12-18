# SPDX-License-Identifier: Apache-2.0
"""``action/release_baseline.py``: manifest parsing and the verified download.

``gh`` is replaced by a scripted Python stand-in (``ABICHECK_GH``) that serves
one release; the archive's digest is computed by ``hashlib`` here, never by
the module under test.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "action" / "release_baseline.py"
_spec = importlib.util.spec_from_file_location("release_baseline", SCRIPT)
assert _spec and _spec.loader
rb = importlib.util.module_from_spec(_spec)
sys.modules["release_baseline"] = rb
_spec.loader.exec_module(rb)

ASSET = "abicheck-baseline-linux-x86_64-icx-avx2-gen7.zip"
PAYLOAD = b"PK\x05\x06" + b"\0" * 18  # an empty ZIP
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()

# Serves releases/tags/<TAG> from $RELEASE_JSON and assets/<id> from $ASSET_BYTES.
_FAKE_GH = r"""
import json, os, sys
args = sys.argv[1:]
with open(os.environ["GH_CALLS"], "a") as f:
    f.write(json.dumps(args) + "\n")
url = args[-1]
if url.endswith("/releases/tags/" + os.environ["RELEASE_TAG"]):
    sys.stdout.write(open(os.environ["RELEASE_JSON"]).read()); sys.exit(0)
if "/releases/assets/" in url and args[1:3] == ["-H", "Accept: application/octet-stream"]:
    sys.stdout.buffer.write(open(os.environ["ASSET_BYTES"], "rb").read()); sys.exit(0)
sys.stderr.write("HTTP 404: Not Found"); sys.exit(1)
"""


def _manifest(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "baseline.sha256"
    path.write_text(text)
    return path


def _good(digest: str = DIGEST, name: str = ASSET) -> str:
    return f"# release_tag=2026.0.0\n\n# comment\n{digest}  {name}\n"


@pytest.fixture
def release(tmp_path, monkeypatch):
    gh = tmp_path / "fake_gh.py"
    gh.write_text(_FAKE_GH)
    calls = tmp_path / "gh_calls"
    calls.write_text("")
    payload = tmp_path / "served.bin"
    payload.write_bytes(PAYLOAD)
    rel = tmp_path / "release.json"
    rel.write_text(
        json.dumps(
            {"assets": [{"id": 7, "name": ASSET}, {"id": 8, "name": "other.zip"}]}
        )
    )
    env = {
        "ABICHECK_GH": shlex.join([sys.executable, str(gh)]),
        "GH_CALLS": str(calls),
        "RELEASE_TAG": "2026.0.0",
        "RELEASE_JSON": str(rel),
        "ASSET_BYTES": str(payload),
        "GITHUB_REPOSITORY": "uxlfoundation/oneDAL",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    (tmp_path / "abi").mkdir()
    (tmp_path / "abi" / "shared.yml").write_text("release: {libraries: {}}\n")
    matrix = tmp_path / "abi" / "clients.yml"
    matrix.write_text(
        "config: shared.yml\nclients:\n"
        "  gcc: {baseline: release-baseline.zip, baseline-member: gcc.bundlefacts.zip}\n"
        "  clang: {baseline: release-baseline.zip, baseline-member: clang.bundlefacts.zip}\n"
    )
    return {"matrix": matrix, "payload": payload, "release": rel, "calls": calls}


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_parse_reads_tag_asset_and_digest(tmp_path):
    result = _run_cli("parse", str(_manifest(tmp_path, _good(DIGEST.upper()))))
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "tag=2026.0.0",
        f"asset={ASSET}",
        f"sha256={DIGEST}",
    ]


def test_parse_accepts_sha256sum_binary_marker():
    assert rb.parse_manifest(f"# release_tag=v1\n{DIGEST} *{ASSET}\n").asset == ASSET


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (f"{DIGEST}  {ASSET}\n", "missing '# release_tag"),
        (
            f"# release_tag=a\n# release_tag=b\n{DIGEST}  {ASSET}\n",
            "2 release_tag lines",
        ),
        ("# release_tag=a\n", "no '<sha256>  <file>' entry"),
        (f"# release_tag=a\n{DIGEST}  a.zip\n{DIGEST}  b.zip\n", "2 checksum entries"),
        (
            f"# release_tag=a\n{DIGEST}  {ASSET}\n{DIGEST}  {ASSET}\n",
            "2 checksum entries",
        ),
        (f"# release_tag=a\n{DIGEST[:-1]}  {ASSET}\n", "not a 64-digit"),
        (f"# release_tag=a\n{'g' * 64}  {ASSET}\n", "not a 64-digit"),
        (f"# release_tag=a\n{DIGEST}  dir/{ASSET}\n", "without path components"),
        (f"# release_tag=a\n{DIGEST}  ..\\{ASSET}\n", "without path components"),
        (f"# release_tag=a\n{DIGEST}  ..\n", "without path components"),
        (f"# release_tag=a\n{DIGEST}\n", "expected '<sha256>  <file>'"),
        (f"# release_tag=../x\n{DIGEST}  {ASSET}\n", "invalid release tag"),
        (f"# release_tag=\n{DIGEST}  {ASSET}\n", "invalid release tag"),
    ],
)
def test_parse_rejects_each_malformed_manifest(tmp_path, text, message):
    result = _run_cli("parse", str(_manifest(tmp_path, text)))
    assert result.returncode == 1
    assert message in result.stderr
    assert result.stderr.startswith("::error::release-manifest:")
    assert result.stdout == ""


def test_fetch_writes_verified_archive_once_to_the_shared_baseline(tmp_path, release):
    out = _run_cli("fetch", str(_manifest(tmp_path, _good())), str(release["matrix"]))
    assert out.returncode == 0, out.stderr
    dest = tmp_path / "abi" / "release-baseline.zip"
    assert dest.read_bytes() == PAYLOAD
    assert f"archive={dest.resolve()}" in out.stdout.splitlines()
    assert "tag=2026.0.0" in out.stdout.splitlines()
    calls = [json.loads(line) for line in release["calls"].read_text().splitlines()]
    # One release lookup and one asset download for both clients.
    assert [c[-1] for c in calls] == [
        "repos/uxlfoundation/oneDAL/releases/tags/2026.0.0",
        "repos/uxlfoundation/oneDAL/releases/assets/7",
    ]


def _fetch_fails(tmp_path, release, manifest_text: str) -> str:
    out = _run_cli(
        "fetch", str(_manifest(tmp_path, manifest_text)), str(release["matrix"])
    )
    assert out.returncode == 1
    assert out.stdout == ""
    dest = tmp_path / "abi" / "release-baseline.zip"
    assert not dest.exists()
    assert not [
        p for p in dest.parent.iterdir() if p.name.startswith(".release-baseline-")
    ]
    return out.stderr


def test_fetch_rejects_wrong_digest_before_writing(tmp_path, release):
    wrong = hashlib.sha256(b"something else").hexdigest()
    err = _fetch_fails(tmp_path, release, _good(wrong))
    assert f"SHA-256 {DIGEST} does not match the manifest's {wrong}" in err


def test_fetch_rejects_tampered_asset(tmp_path, release):
    release["payload"].write_bytes(PAYLOAD + b"x")
    assert "does not match" in _fetch_fails(tmp_path, release, _good())


def test_fetch_rejects_missing_asset(tmp_path, release):
    err = _fetch_fails(tmp_path, release, _good(name="absent.zip"))
    assert "has no asset named 'absent.zip'" in err


def test_fetch_never_substitutes_a_glob_match(tmp_path, release):
    # 'abicheck-baseline-*.zip' would match ASSET under gh's --pattern glob.
    err = _fetch_fails(tmp_path, release, _good(name="abicheck-baseline-*.zip"))
    assert "has no asset named" in err


def test_fetch_rejects_missing_release(tmp_path, release):
    err = _fetch_fails(tmp_path, release, _good().replace("2026.0.0", "2025.9.0"))
    assert "release '2025.9.0' not found" in err


def test_fetch_rejects_ambiguous_manifest_without_calling_gh(tmp_path, release):
    err = _fetch_fails(tmp_path, release, _good() + f"{DIGEST}  second.zip\n")
    assert "2 checksum entries" in err
    assert release["calls"].read_text() == ""


def test_fetch_requires_one_shared_baseline_path(tmp_path, release):
    release["matrix"].write_text(
        "config: shared.yml\nclients:\n"
        "  gcc: {baseline: gcc.zip}\n  clang: {baseline: clang.zip}\n"
    )
    assert "share one baseline archive" in _fetch_fails(tmp_path, release, _good())


def test_fetch_never_overwrites_a_local_baseline(tmp_path, release):
    dest = tmp_path / "abi" / "release-baseline.zip"
    dest.write_bytes(b"local")
    out = _run_cli("fetch", str(_manifest(tmp_path, _good())), str(release["matrix"]))
    assert out.returncode == 1
    assert "already exists" in out.stderr
    assert dest.read_bytes() == b"local"


@pytest.mark.parametrize(
    ("line", "name"),
    [
        (f"{DIGEST}  {ASSET}", ASSET),  # text mode
        (f"{DIGEST} *{ASSET}", ASSET),  # binary mode
        (f"{DIGEST}  *{ASSET}", f"*{ASSET}"),  # text mode, name starts with '*'
        (f"{DIGEST} **{ASSET}", f"*{ASSET}"),  # binary mode, name starts with '*'
    ],
)
def test_parse_reads_the_mode_marker_at_its_fixed_position(line, name):
    assert rb.parse_manifest(f"# release_tag=v1\n{line}\n").asset == name


def test_error_annotation_cannot_start_another_workflow_command(tmp_path):
    hostile = tmp_path / "missing\n::notice::forged%"
    result = _run_cli("parse", str(hostile))
    assert result.returncode == 1
    lines = result.stderr.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("::error::release-manifest:")
    assert "%0A::notice::forged%25" in lines[0]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file names only")
def test_fetch_rejects_a_baseline_path_with_a_line_break(tmp_path, release):
    release["matrix"].write_text(
        'config: shared.yml\nclients:\n  gcc: {baseline: "base.zip\\ntag=other"}\n'
    )
    out = _run_cli("fetch", str(_manifest(tmp_path, _good())), str(release["matrix"]))
    assert out.returncode == 1
    assert out.stdout == ""
    assert "must not contain a line break" in out.stderr
    assert release["calls"].read_text() == ""
