# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The ``-I`` roots a header parse must treat as public directories.

``apply_provenance`` classifies declaration origins with every ``-I`` root
that owns a declared public header folded into the public-directory set
(``extract.public_root_ownership``). The header parsers build their own
public set before that pass and read it for parse-time tables (class
template arities and definitions, template defaults, constants). Built from
``-H``/public dirs alone, that set disagreed with the declarations' origins
whenever the public surface is one umbrella header plus its ``-I`` root: on
oneDAL (``-H oneapi/dal.hpp -I include``) every declaration classified
public while every class-template table came out empty.

:func:`public_include_roots` returns those owning roots as paths, so the
parse request carries the same public set the provenance pass uses.
"""

from __future__ import annotations

from pathlib import Path

from .declaration_provenance import build_public_set, split_include_roots
from .path_aliases import include_root_alias_segments


def public_include_roots(
    public_header_paths: list[str],
    public_dir_paths: list[str],
    include_search_dirs: list[Path] | list[str] | None,
) -> list[str]:
    """The *include_search_dirs* that own a declared public header or
    directory, in input order; none when no public set is declared."""
    header_segs, dir_segs, have_set = build_public_set(
        public_header_paths, public_dir_paths
    )
    if not have_set or not include_search_dirs:
        return []
    widened, _ = split_include_roots(header_segs, dir_segs, include_search_dirs)
    owning = set(widened) - set(dir_segs)
    return [
        str(d)
        for d in include_search_dirs
        if any(alias in owning for alias in include_root_alias_segments(d))
    ]
