# SPDX-License-Identifier: Apache-2.0
"""Read a release-baseline checksum manifest and fetch the verified archive.

The manifest is ``sha256sum -c`` compatible plus one tag comment::

    # release_tag=2026.0.0
    bd53...a3a2  abicheck-baseline-linux-x86_64.zip

``parse MANIFEST`` prints ``tag=``, ``asset=`` and ``sha256=`` lines (for
``$GITHUB_OUTPUT``). ``fetch MANIFEST MATRIX`` downloads the asset with that
exact name from the tagged release of ``$GITHUB_REPOSITORY`` once, checks its
SHA-256 before anything reads it, and places it at the one baseline path the
compare-clients matrix declares for every client. Every failure exits 1 with
an ``::error::`` line. Stdlib only, except ``fetch``'s matrix loader.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

_TAG = re.compile(r"#\s*release_tag\s*=\s*(\S*)\s*")
# GNU coreutils: "<digest> <mode><name>", mode " " (text) or "*" (binary).
_ENTRY = re.compile(r"(\S+) ([ *])(.*)")
_SAFE_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")


class ManifestError(ValueError):
    """The manifest, release or download does not establish one verified archive."""


@dataclass(frozen=True)
class ReleaseBaseline:
    tag: str
    asset: str
    sha256: str


def parse_manifest(text: str) -> ReleaseBaseline:
    tags: list[str] = []
    entries: list[tuple[str, str]] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            match = _TAG.fullmatch(line)
            if match:
                tags.append(match.group(1))
            continue
        match = _ENTRY.fullmatch(line)
        if not match or not match.group(3):
            raise ManifestError(f"line {number}: expected '<sha256>  <file>'")
        digest, name = match.group(1).lower(), match.group(3)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ManifestError(
                f"line {number}: {digest!r} is not a 64-digit SHA-256 digest"
            )
        if (
            "/" in name
            or "\\" in name
            or name in {".", ".."}
            or any(ord(c) < 32 for c in name)
        ):
            raise ManifestError(
                f"line {number}: {name!r} must be a bare file name, without path components"
            )
        entries.append((digest, name))
    if not tags:
        raise ManifestError("missing '# release_tag=<tag>' line")
    if len(tags) > 1:
        raise ManifestError(f"{len(tags)} release_tag lines; expected exactly one")
    if not _SAFE_TAG.fullmatch(tags[0]):
        raise ManifestError(f"invalid release tag {tags[0]!r}")
    if not entries:
        raise ManifestError("no '<sha256>  <file>' entry")
    if len(entries) > 1:
        names = ", ".join(name for _, name in entries)
        raise ManifestError(
            f"{len(entries)} checksum entries ({names}); expected exactly one"
        )
    digest, name = entries[0]
    return ReleaseBaseline(tags[0], name, digest)


def read_manifest(path: Path) -> ReleaseBaseline:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ManifestError(f"cannot read {path}: {exc}") from exc
    try:
        return parse_manifest(text)
    except ManifestError as exc:
        raise ManifestError(f"{path}: {exc}") from exc


def _gh(args: list[str], *, stdout=subprocess.PIPE) -> subprocess.CompletedProcess:
    command = [*shlex.split(os.environ.get("ABICHECK_GH", "gh")), *args]
    try:
        return subprocess.run(
            command, stdout=stdout, stderr=subprocess.PIPE, check=False
        )
    except OSError as exc:
        raise ManifestError(f"cannot run {command[0]}: {exc}") from exc


def download(baseline: ReleaseBaseline, repo: str, dest: Path) -> None:
    """Download *baseline*'s asset to *dest*, only once its digest matches."""
    view = _gh(["api", f"repos/{repo}/releases/tags/{baseline.tag}"])
    if view.returncode:
        detail = view.stderr.decode(errors="replace").strip()
        raise ManifestError(f"release {baseline.tag!r} not found in {repo}: {detail}")
    try:
        assets = json.loads(view.stdout)["assets"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ManifestError(f"unreadable release {baseline.tag!r}: {exc}") from exc
    ids = [a.get("id") for a in assets if a.get("name") == baseline.asset]
    if len(ids) != 1:
        raise ManifestError(
            f"release {baseline.tag!r} has no asset named {baseline.asset!r}"
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".release-baseline-")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            got = _gh(
                [
                    "api",
                    "-H",
                    "Accept: application/octet-stream",
                    f"repos/{repo}/releases/assets/{ids[0]}",
                ],
                stdout=out,
            )
        if got.returncode:
            detail = got.stderr.decode(errors="replace").strip()
            raise ManifestError(f"download of {baseline.asset!r} failed: {detail}")
        actual = hashlib.sha256(tmp.read_bytes()).hexdigest()
        if actual != baseline.sha256:
            raise ManifestError(
                f"{baseline.asset}: SHA-256 {actual} does not match the manifest's {baseline.sha256}"
            )
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def matrix_baseline(matrix: Path) -> Path:
    """The single baseline path every client of *matrix* reads."""
    from abicheck.workflows.client_matrix_spec import (  # noqa: PLC0415
        ClientMatrixError,
        load_client_matrix,
    )

    try:
        spec = load_client_matrix(matrix, require_baselines=False)
    except ClientMatrixError as exc:
        raise ManifestError(f"{matrix}: {exc}") from exc
    paths = {client.baseline.resolve() for client in spec.clients}
    if len(paths) != 1:
        raise ManifestError(
            "release-manifest needs every client to share one baseline archive "
            "(select profiles with baseline-member); the matrix names "
            + ", ".join(sorted(str(p) for p in paths))
        )
    return paths.pop()


def fetch(manifest: Path, matrix: Path, repo: str) -> tuple[ReleaseBaseline, Path]:
    baseline = read_manifest(manifest)
    dest = matrix_baseline(matrix)
    if any(c in str(dest) for c in "\r\n"):
        raise ManifestError("the matrix baseline path must not contain a line break")
    if dest.exists():
        raise ManifestError(
            f"{dest} already exists; release-manifest writes the baseline itself"
        )
    download(baseline, repo, dest)
    return baseline, dest


def _outputs(baseline: ReleaseBaseline, archive: Path | None = None) -> str:
    lines = [
        f"tag={baseline.tag}",
        f"asset={baseline.asset}",
        f"sha256={baseline.sha256}",
    ]
    if archive is not None:
        lines.append(f"archive={archive}")
    return "\n".join(lines) + "\n"


def _annotation(text: str) -> str:
    """Escape a workflow-command message so it cannot start another command."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[0] == "parse":
            sys.stdout.write(_outputs(read_manifest(Path(argv[1]))))
            return 0
        if len(argv) == 3 and argv[0] == "fetch":
            repo = os.environ.get("GITHUB_REPOSITORY", "")
            if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
                raise ManifestError("GITHUB_REPOSITORY must name owner/repo")
            baseline, dest = fetch(Path(argv[1]), Path(argv[2]), repo)
            sys.stdout.write(_outputs(baseline, dest))
            return 0
    except ManifestError as exc:
        print(f"::error::release-manifest: {_annotation(str(exc))}", file=sys.stderr)
        return 1
    print(
        "usage: release_baseline.py parse MANIFEST | fetch MANIFEST MATRIX",
        file=sys.stderr,
    )
    return 64


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
