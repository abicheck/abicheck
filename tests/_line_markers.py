# SPDX-License-Identifier: Apache-2.0
"""Preprocessor line markers as a compiler writes them."""

from __future__ import annotations

from pathlib import Path


def in_marker(path: Path) -> str:
    """*path* inside the quotes of a line marker, where a backslash is escaped."""
    return str(path).replace("\\", "\\\\")
