# SPDX-License-Identifier: Apache-2.0
"""Join clang's vector spellings onto a castxml root, cached as a sidecar.

castxml's XML cannot say what a vector type is (see
:mod:`.vector_spellings`), so the castxml dump is joined with the clang AST of
the same header. The joined mapping is a *sidecar* stored in the AST cache
under the castxml cache key -- the same inputs that select the XML -- so a
cache hit does not run clang again.

A sidecar that is missing or malformed is a miss: the clang pass runs again and
the fresh mapping replaces the entry. It is never read as "no vector data".
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from ....errors import SnapshotError
from ....storage.ast_cache_location import ast_cache_store
from ... import cache_dep_manifest
from ...dependency_header_roots import dependency_header_predicate
from ...extraction_limitations import with_join_gap
from ..clang.backend import clang_header_dump
from ..clang.c_target_vector_probe import (
    c_target_vector_metadata,
    c_target_vector_widths,
)
from ..clang.c_union_transport_probe import c_union_argument_metadata
from ..clang.pack_index_callback_returns import clang_pack_callback_returns
from ..specialization_nesting import CompletedNames
from .context import PACK_CALLBACK_RETURNS_ATTR
from .function_type_cc import (
    files_mention_calling_convention,
    has_function_type_nodes,
    resolve_function_type_cc,
    with_function_type_cc,
)
from .shared_clang_tree import SharedClangTree
from .vector_spellings import (
    has_owned_unary_transforms,
    has_vector_nodes,
    is_pack_index_node,
    resolve_vector_spellings,
    with_vector_spellings,
)

log = logging.getLogger(__name__)

#: The AST-cache namespace of the sidecar, distinct from the castxml XML entry.
VECTOR_SIDECAR_BACKEND = "castxml-vectors-v19"
_C_ABI_METADATA_ATTR = "abicheck-c-abi-metadata"

#: The limitation a failed join leaves on the castxml root.
VECTOR_JOIN_GAP = (
    "vector, complex, _BitInt, typeof and pack-index type spellings and function-type "
    "calling conventions: castxml could not record them and its clang join failed"
)


def _string_map(payload: Any) -> dict[str, str] | None:
    if not isinstance(payload, dict):
        return None
    if not all(
        isinstance(node, str) and isinstance(text, str)
        for node, text in payload.items()
    ):
        return None
    return payload


def _valid_sidecar(
    payload: Any,
) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]] | None:
    """The joined type maps, or ``None`` if any map is missing or invalid."""
    if not isinstance(payload, dict):
        return None
    spellings = _string_map(payload.get("spellings"))
    conventions = _string_map(payload.get("function_cc"))
    callback_returns = _string_map(payload.get("pack_callback_returns"))
    metadata = _string_map(payload.get("c_abi_metadata"))
    if (
        spellings is None
        or conventions is None
        or callback_returns is None
        or metadata is None
    ):
        return None
    return spellings, conventions, callback_returns, metadata


def _with_joined_types(
    root: Element,
    spellings: dict[str, str],
    conventions: dict[str, str],
    callback_returns: dict[str, str],
    metadata: dict[str, str],
) -> Element:
    carried = with_function_type_cc(with_vector_spellings(root, spellings), conventions)
    if callback_returns:
        carried.set(
            PACK_CALLBACK_RETURNS_ATTR, json.dumps(callback_returns, sort_keys=True)
        )
    if metadata:
        carried.set(_C_ABI_METADATA_ATTR, json.dumps(metadata, sort_keys=True))
    return carried


def castxml_c_abi_metadata(root: Element) -> dict[str, str]:
    raw = root.get(_C_ABI_METADATA_ATTR, "{}")
    return _string_map(json.loads(raw)) or {}


def _has_union_arguments(root: Element) -> bool:
    index = {node.get("id"): node for node in root}
    for function in root.iter("Function"):
        for argument in function.iter("Argument"):
            node = index.get(argument.get("type"))
            seen: set[str | None] = set()
            while node is not None and node.get("id") not in seen:
                if node.tag == "Union":
                    return True
                if node.tag not in {"Typedef", "CvQualifiedType", "ElaboratedType"}:
                    break
                seen.add(node.get("id"))
                node = index.get(node.get("type"))
    return False


def join_vector_spellings(
    root: Element,
    key: str,
    *,
    headers: list[Path],
    extra_includes: list[Path],
    compiler: str,
    gcc_path: str | None,
    gcc_prefix: str | None,
    gcc_options: str | None,
    gcc_option_tokens: tuple[str, ...],
    sysroot: Path | None,
    nostdinc: bool,
    lang: str | None,
    extra_hash_dirs: tuple[Path, ...],
    resolved_lang_mode: str | None = None,
    completed_names: CompletedNames | None = None,
    clang_tree: SharedClangTree | None = None,
) -> Element:
    """Return *root* carrying the clang-derived type spellings and function-type
    calling conventions, using the sidecar.

    A root without relevant unimplemented nodes or function-type conventions
    is returned untouched. A clang failure leaves those nodes
    as castxml wrote them, is logged, and is recorded on the returned root
    (:data:`VECTOR_JOIN_GAP`) so the snapshot names the gap; nothing is
    published for it, so the next run tries again.
    """
    # Dependency-only unary traits are recovered by the semantic join if a
    # Clang AST is already needed. They do not trigger a second frontend alone.
    if not (
        has_vector_nodes(root, include_unary=False)
        or has_owned_unary_transforms(root, dependency_header_predicate(headers))
        or (has_function_type_nodes(root) and files_mention_calling_convention(root))
        or (resolved_lang_mode == "c" and _has_union_arguments(root))
    ):
        return root
    store = ast_cache_store(key, VECTOR_SIDECAR_BACKEND)
    # The sidecar is derived from a clang parse: valid only while the system
    # headers that parse read are unchanged (ADR-062 D11).
    entry = store.path(key)
    cached = (
        _valid_sidecar(store.lookup(key))
        if cache_dep_manifest.entry_valid(entry)
        else None
    )
    if cached is not None:
        cache_dep_manifest.note(cache_dep_manifest.recall(str(entry), entry))
        return _with_joined_types(root, *cached)
    try:
        with cache_dep_manifest.recording() as clang_parse:
            clang_root, _kind, _force_cpp = (clang_tree or SharedClangTree()).acquire(
                clang_header_dump,
                headers,
                extra_includes,
                compiler,
                gcc_path=gcc_path,
                gcc_prefix=gcc_prefix,
                gcc_options=gcc_options,
                gcc_option_tokens=gcc_option_tokens,
                sysroot=sysroot,
                nostdinc=nostdinc,
                lang=lang,
                resolved_lang_mode=resolved_lang_mode,
                extra_hash_dirs=extra_hash_dirs,
                completed_names=completed_names,
            )
    except (SnapshotError, OSError) as exc:
        log.warning(
            "clang could not parse the header(s) for vector spellings and "
            "function-type calling conventions (%s); those types stay as castxml "
            "wrote them",
            exc,
        )
        cache_dep_manifest.note_uncacheable()
        return with_join_gap(root, VECTOR_JOIN_GAP)
    metadata = {
        **c_target_vector_metadata(c_target_vector_widths(clang_root)),
        **c_union_argument_metadata(clang_root),
    }
    resolved = resolve_vector_spellings(root, clang_root)
    conventions = resolve_function_type_cc(root, clang_root)
    callback_returns = (
        clang_pack_callback_returns(clang_root)
        if any(is_pack_index_node(el) for el in root)
        else {}
    )
    deps = clang_parse.manifest()
    if deps is not None and cache_dep_manifest.write_sidecar(entry, deps):
        store.publish(
            key,
            {
                "spellings": resolved,
                "function_cc": conventions,
                "pack_callback_returns": callback_returns,
                "c_abi_metadata": metadata,
            },
            (),
        )
    return _with_joined_types(root, resolved, conventions, callback_returns, metadata)
