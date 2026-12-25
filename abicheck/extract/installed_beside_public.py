# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""System origin withheld from headers installed beside a declared public one.

``/usr/include/foo/types.h`` lies under a system prefix, and so does
``<stdint.h>``. With ``-H /usr/include/foo/api.h`` the first is this library's own
header, which nothing but its place beside ``api.h`` says. Calling it a system
header is a confident answer that scoping and presence comparison drop
findings on (``compare.dependency_presence``), so it reads ``UNKNOWN`` instead,
the state the scope design has for "cannot place" (see
``extract.public_root_ownership.compile_only_roots``).

A public header installed flat in a system directory (``/usr/include/zlib.h``)
places only its direct neighbours (``zconf.h``) in doubt. The directories
below it are the platform's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from itertools import chain
from typing import TYPE_CHECKING

from ..model.vocabulary import ScopeOrigin
from .path_aliases import source_header_alias_segments

if TYPE_CHECKING:
    from ..model import AbiSnapshot, EnumType, Function, RecordType, Variable

__all__ = ["in_doubt_beside_public", "withhold_system_origin"]

_Segments = tuple[str, ...]
Classify = Callable[[str | None], ScopeOrigin]


def in_doubt_beside_public(
    classify: Classify,
    public_headers: Iterable[_Segments],
    is_bare_system_dir: Callable[[_Segments], bool],
) -> Classify:
    """*classify*, answering ``UNKNOWN`` for a system header *public_headers*
    place beside themselves."""
    parents = {segments[:-1] for segments in public_headers if len(segments) > 1}
    flat = {parent for parent in parents if is_bare_system_dir(parent)}
    trees = parents - flat

    def beside(header: str) -> bool:
        return any(
            spelling[:-1] in flat
            or any(spelling[: len(tree)] == tree for tree in trees)
            for spelling in source_header_alias_segments(header)
        )

    def answer(header: str | None) -> ScopeOrigin:
        origin = classify(header)
        if origin is ScopeOrigin.SYSTEM_HEADER and header and beside(header):
            return ScopeOrigin.UNKNOWN
        return origin

    return answer


def withhold_system_origin(
    snapshot: AbiSnapshot, classify: Classify, public_headers: Iterable[_Segments]
) -> Classify:
    """Reclassify *snapshot*'s ``SYSTEM_HEADER`` declarations under
    :func:`in_doubt_beside_public`, and return that classifier."""
    from .declaration_provenance import _is_bare_system_dir

    answer = in_doubt_beside_public(classify, public_headers, _is_bare_system_dir)
    answers: dict[str | None, ScopeOrigin] = {}
    declared = snapshot.declarations
    located: Iterable[Function | Variable | RecordType | EnumType] = chain(
        declared.functions, declared.variables, declared.types, declared.enums
    )
    for declaration in located:
        if declaration.origin is ScopeOrigin.SYSTEM_HEADER:
            header = declaration.source_header
            if header not in answers:
                answers[header] = answer(header)
            declaration.origin = answers[header]
    return answer
