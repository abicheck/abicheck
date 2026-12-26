# SPDX-License-Identifier: Apache-2.0
"""Public root and dependency scope shared by inline-reach producers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ....model.inline_reach import InlineReach
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import _is_bare_system_dir, classify_origin
from ...path_aliases import source_header_alias_segments
from .inline_reach import collect_inline_reach
from .private_access import collect_private_access


def scoped_inline_reach(
    root: dict[str, Any],
    headers: list[tuple[str, ...]],
    directories: list[tuple[str, ...]],
    *,
    collector: Callable[
        [dict[str, Any], Callable[[str], bool], Callable[[str], bool]], InlineReach
    ] = collect_inline_reach,
) -> InlineReach:
    """Collect reachability against the supplied public header scope."""
    # The library's own tree: a public header's directory or a public
    # directory. A sibling there is the library's even under /usr/include,
    # but a header installed flat in a bare system directory
    # (``/usr/include/api.h``) does not make that directory the library's.
    own_roots = [
        segs[:-1]
        for segs in headers
        if len(segs) > 1 and not _is_bare_system_dir(tuple(segs[:-1]))
    ] + list(directories)

    def origin(file: str) -> ScopeOrigin:
        return classify_origin(file, headers, directories, have_public_set=True)

    def is_dependency(file: str) -> bool:
        return origin(file) is ScopeOrigin.SYSTEM_HEADER and not any(
            alias[: len(root)] == root
            for alias in source_header_alias_segments(file)
            for root in own_roots
        )

    try:
        reach = collector(
            root, lambda file: origin(file) is ScopeOrigin.PUBLIC_HEADER, is_dependency
        )
        return replace(
            reach, private_access=collect_private_access(root, is_dependency)
        )
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        # A failed collection is an explicit partial fact, never an empty
        # complete one, and never aborts the header parse it rides on.
        return InlineReach(unresolved=(f"<inline-reach collection failed: {exc!r}>",))
