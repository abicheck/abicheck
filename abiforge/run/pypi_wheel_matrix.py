# SPDX-License-Identifier: Apache-2.0
"""Discover wheel release pairs from explicit PyPI maintainer profiles."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.utils import (
    InvalidWheelFilename,
    canonicalize_name,
    parse_wheel_filename,
)
from packaging.version import Version


class _PyPIRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        origin = urlsplit(newurl)
        if origin.scheme != "https" or origin.netloc != "pypi.org":
            raise ValueError(
                f"PyPI index redirected outside https://pypi.org: {newurl!r}"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Projects(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith("/project/"):
                self.names.add(canonicalize_name(href.split("/")[2]))


def _read(path: str, accept: str) -> bytes:
    request = Request(f"https://pypi.org/{path}", headers={"Accept": accept})
    with build_opener(_PyPIRedirects).open(request, timeout=60) as response:
        return response.read()


def _projects(profile: str) -> list[str]:
    parser = Projects()
    parser.feed(_read(f"user/{quote(profile, safe='')}/", "text/html").decode())
    if not parser.names:
        raise ValueError(f"no projects found for PyPI profile {profile!r}")
    return sorted(parser.names)


def _wheel_pairs(project: str) -> dict[str, object]:
    index = json.loads(
        _read(f"simple/{project}/", "application/vnd.pypi.simple.v1+json")
    )
    tags: dict[str, dict[Version, list[dict[str, str]]]] = {}
    for wheel in index["files"]:
        if wheel["yanked"] is not False or not wheel["filename"].endswith(".whl"):
            continue
        try:
            _, version, _, wheel_tags = parse_wheel_filename(wheel["filename"])
        except InvalidWheelFilename:
            continue
        if version.is_prerelease:
            continue
        artifact = {
            "filename": wheel["filename"],
            "url": wheel["url"],
            "sha256": wheel["hashes"]["sha256"],
        }
        for tag in wheel_tags:
            tags.setdefault(str(tag), {}).setdefault(version, []).append(artifact)
    return {
        "status": (
            "has_pairs"
            if any(len(versions) > 1 for versions in tags.values())
            else "no_same_tag_pair"
        ),
        "tags": {
            tag: {
                str(version): sorted(
                    versions[version], key=lambda item: item["filename"]
                )
                for version in sorted(versions)[-2:]
            }
            for tag, versions in sorted(tags.items())
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    profiles = {profile: _projects(profile) for profile in args.profile}
    names = sorted({name for projects in profiles.values() for name in projects})
    with ThreadPoolExecutor(max_workers=8) as pool:
        projects = dict(zip(names, pool.map(_wheel_pairs, names), strict=True))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"profiles": profiles, "projects": projects}, indent=2) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
