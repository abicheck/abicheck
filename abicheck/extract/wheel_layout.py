# SPDX-License-Identifier: Apache-2.0
"""Include roots shipped in a wheel's PEP 427 installation schemes."""

from __future__ import annotations

from pathlib import Path

from ..header_utils import iter_directory_headers


def find_wheel_include_roots(root: Path) -> list[Path]:
    """Find C/C++ headers in matching wheel data and headers schemes.

    Match the distribution stem against its metadata directory. An
    unrelated directory ending in `.data` does not declare a wheel scheme.
    The data scheme represents the installation prefix for native SDK
    wheels that ship an `include/` tree under it.
    """
    roots = []
    for info in sorted(root.glob("*.dist-info")):
        if info.is_symlink() or not (info / "WHEEL").is_file():
            continue
        scheme = info.with_suffix(".data")
        if scheme.is_symlink():
            continue
        for parts in (
            ("data", "include"),
            ("data", "Library", "include"),
            ("headers",),
        ):
            candidate = scheme.joinpath(*parts)
            if any(
                scheme.joinpath(*parts[:length]).is_symlink()
                for length in range(1, len(parts) + 1)
            ):
                continue
            if candidate.is_dir() and iter_directory_headers(candidate):
                roots.append(candidate)
    return roots
