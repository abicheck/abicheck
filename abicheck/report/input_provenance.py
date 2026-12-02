# SPDX-License-Identifier: Apache-2.0
"""Markdown projection of the comparison operands' recorded provenance."""

from __future__ import annotations

from collections.abc import Mapping

from .markdown_text import md_text


def input_provenance_lines(block: object) -> list[str]:
    if not isinstance(block, Mapping):
        return []
    lines = [f"- Analyzer {md_text(block.get('analyzer_version'), code=True)}"]
    for name in ("old", "new"):
        side = block[name]
        revision = side.get("revision_label") or "unrecorded"
        identity = side.get("binary_sha256") or "unrecorded"
        frontend = side.get("frontend") or "unrecorded"
        toolchain = side.get("toolchain") or {}
        profile = side.get("profile_fields") or {}
        version = toolchain.get("compiler_version") or toolchain.get("version")
        compiler = (
            version.splitlines()[0]
            if version
            else profile.get("compiler_family") or "unrecorded"
        )
        if bundled := toolchain.get("castxml_bundled_clang_version"):
            frontend = f"{frontend} (bundled Clang {bundled})"
        lines.append(
            f"- {name.capitalize()} revision label {md_text(revision, code=True)}, "
            f"binary SHA-256 {md_text(identity, code=True)}, "
            f"frontend {md_text(frontend, code=True)}, "
            f"compiler {md_text(compiler, code=True)}"
        )
        if args := side.get("compiler_arguments"):
            lines.append(f"  - Compiler arguments {md_text(' '.join(args), code=True)}")
        if fingerprint := side.get("profile_fingerprint"):
            lines.append(f"  - Profile fingerprint {md_text(fingerprint, code=True)}")
        if headers := profile.get("header_sequence"):
            lines.append(f"  - Header sequence {md_text(headers, code=True)}")
    return lines
