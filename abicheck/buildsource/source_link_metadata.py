# SPDX-License-Identifier: Apache-2.0
"""Fold source facts whose meaning spans translation units."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .source_abi import VARIADIC_HELPER_PREFIX, SourceAbiTu


def _valid_source_edge(edge: Any) -> tuple[str, str, str, str] | None:
    """``(edge, src, dst)`` for a well-formed source-edge record, else ``None``."""
    if not isinstance(edge, dict):
        return None
    name, src, dst = edge.get("edge"), edge.get("src"), edge.get("dst")
    if not (
        isinstance(name, str)
        and name
        and isinstance(src, str)
        and src
        and isinstance(dst, str)
        and dst
    ):
        return None
    attrs = edge.get("attrs")
    role = attrs.get("role", "") if isinstance(attrs, dict) else ""
    return (name, src, dst, str(role))


def _merge_dst_file(existing: dict[str, Any], edge: dict[str, Any]) -> None:
    """Fill a missing ``attrs.dst_file`` on the surviving duplicate edge.

    A later TU's copy of the same logical ``(edge, src, dst)`` may resolve a
    ``dst_file`` the first-seen copy couldn't (e.g. only this TU's AST carries
    the callee/type's declaring file) -- fill it into the surviving row rather
    than silently keeping the poorer one (Codex review): otherwise the
    surviving row's missing ``dst_file`` means ``fold_source_edges()`` can
    never mark that endpoint ``defined_in_project``, and
    ``PUBLIC_API_INTERNAL_DEPENDENCY_ADDED`` is skipped for a dependency the
    graph otherwise has full evidence for.
    """
    new_attrs = edge.get("attrs")
    new_dst_file = new_attrs.get("dst_file") if isinstance(new_attrs, dict) else None
    if not new_dst_file:
        return
    existing_attrs = existing.get("attrs")
    if not isinstance(existing_attrs, dict):
        existing_attrs = {}
        existing["attrs"] = existing_attrs
    if not existing_attrs.get("dst_file"):
        existing_attrs["dst_file"] = new_dst_file


def fold_tu_source_edges(tus: list[SourceAbiTu]) -> list[dict[str, Any]]:
    """Every TU's graph-edge facts, deduplicated on ``(edge, src, dst, role)``.

    TUs that share a public header re-emit the same edges, hence the dedup.
    """
    edge_by_key: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    source_edges: list[dict[str, Any]] = []
    for tu in tus:
        for edge in tu.source_edges:
            edge_key = _valid_source_edge(edge)
            if edge_key is None:
                continue
            existing = edge_by_key.get(edge_key)
            if existing is not None:
                _merge_dst_file(existing, edge)
                continue
            edge_by_key[edge_key] = edge
            source_edges.append(edge)
    return source_edges


def fold_variadic_reads(
    tus: list[SourceAbiTu],
    exported: set[str],
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Keep a read only when the observed definitions of its symbol agree."""
    helpers: dict[str, str] = {}
    for tu in tus:
        for symbol, read in tu.variadic_reads.items():
            if symbol.startswith(VARIADIC_HELPER_PREFIX):
                if helpers.setdefault(symbol, read) != read:
                    helpers[symbol] = ""

    def resolve(read: str) -> str:
        if not read.startswith(VARIADIC_HELPER_PREFIX):
            return read
        symbol = read.removeprefix(VARIADIC_HELPER_PREFIX)
        if symbol in exported:
            return ""
        return helpers.get(read, "")

    reads: dict[str, str] = {}
    cases: dict[str, dict[str, str]] = {}
    for tu in tus:
        for symbol, read in tu.variadic_reads.items():
            if symbol.startswith(VARIADIC_HELPER_PREFIX):
                continue
            read = resolve(read)
            if reads.setdefault(symbol, read) != read:
                reads[symbol] = ""
            branches = {
                tag: resolve(ty)
                for tag, ty in tu.variadic_cases.get(symbol, {}).items()
            }
            if cases.setdefault(symbol, branches) != branches:
                cases[symbol] = {}
    return reads, {symbol: branches for symbol, branches in cases.items() if branches}


def fold_function_observations(
    per_tu: Iterable[dict[str, dict[str, str]]], exported: set[str]
) -> dict[str, dict[str, str]]:
    observations: dict[str, dict[str, str]] = {}
    for functions in per_tu:
        for symbol, cases in functions.items():
            if symbol in exported and observations.setdefault(symbol, cases) != cases:
                observations[symbol] = {}
    return {symbol: cases for symbol, cases in observations.items() if cases}
