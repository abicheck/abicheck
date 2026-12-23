# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Extraction operations a frontend asks the engine to perform on an input.

ADR-061 Phase 4 item 2 -- "make workflows the sole operation owners". A
frontend may not import the ``extract`` ring directly, and that rule is doing
real work here rather than shuffling names: every function below *does*
something to an input (expands a header directory, seeds an include search,
folds L3 build evidence into an L2 compile context, embeds a build-source
pack, resolves a source extractor's clang binary). Those are operations, and
an operation the CLI performs by reaching past the engine is an operation the
typed API has no way to perform identically.

Re-export only, deliberately: the point is that there is one owner per
operation and the frontend reaches it through the workflow layer, not that a
new implementation appears here. Each name's own module remains the one to
read and to change.

One consequence worth stating, because it is not obvious and it bit the test
suite: ``from ..x import y`` **binds** ``y`` here at import time. Patching
``abicheck.x.y`` afterwards does not change what a caller reaching it through
this module sees. That is ordinary Python import semantics rather than anything
this module invents, but the indirection makes it easy to miss -- so a test
that needs to substitute one of these must patch it *here*, where the call
actually resolves.
"""

from __future__ import annotations

from .._compiler_options import has_explicit_std
from ..binary_utils import (
    _canonical_library_key,
    _version_sort_key,
    build_match_map,
    detect_binary_format,
    follow_linker_script,
    linker_script_note,
    normalize_binary_input,
    resolve_linker_script,
    resolve_linker_script_chain,
    strip_vendor_hash,
)
from ..buildsource.build_config_io import (
    load_build_config_with_digest,
    validate_config_overrides,
)
from ..buildsource.build_config_overrides import ConfigOverrideError
from ..buildsource.build_dir_discovery import (
    autodiscover_compile_db as _autodiscover_compile_db,
    compile_db_at as _compile_db_at,
)
from ..buildsource.build_query import (
    PRUNED_HEADER_DIR_SEGMENTS,
    drain_build_dir_cleanups,
)
from ..buildsource.compiler_record import extract_compiler_record
from ..buildsource.embed import embed_build_source
from ..buildsource.extractor import CollectionAction, CollectionContext, CollectionMode
from ..buildsource.extractor_manifest import (
    ManifestError,
    load_extractor_manifest,
    run_external_extractor,
)
from ..buildsource.graph_backends import (
    ingest_codeql_call_results,
    ingest_codeql_extends_results,
    ingest_kythe_entries,
)
from ..buildsource.inline import (
    BuildConfig,
    build_inline_coverage,
    discover_build_config,
    is_pack_dir,
    load_build_config,
    sniff_build_info_format,
)
from ..buildsource.inline_graph_fold import fold_archive_graph
from ..buildsource.inputs_pack import (
    _load_build_evidence,
    ingest_inputs_pack,
    is_inputs_pack,
    is_inputs_pack_dir,
    load_inputs_manifest,
)
from ..buildsource.inputs_validate import validate_inputs_pack
from ..buildsource.l2_seed import seed_includes_and_fold_compile_context
from ..buildsource.l5_ast_pass import fold_semantic_graphs
from ..buildsource.pack_io import (
    content_hash as pack_content_hash,
    to_ref as pack_to_ref,
)
from ..buildsource.pack_load import load_inputs_pack_or_raise, load_pack_or_raise
from ..buildsource.pack_shape import purge_external_outputs
from ..buildsource.pattern_facts import find_pattern_facts
from ..buildsource.preprocessor_facts import collect_preprocessor_facts
from ..buildsource.raw_evidence import any_raw_evidence_input, is_raw_evidence_input
from ..buildsource.redaction import DEFAULT_REDACTION
from ..buildsource.snapshot_exports import exported_symbols_from_snapshot
from ..buildsource.source_graph_build import build_source_graph
from ..buildsource.source_graph_build_source_abi import (
    mark_source_edges_extractor_coverage,
)
from ..buildsource.source_link import relink_surface_exports
from ..buildsource.source_replay import collection_for_ci_mode
from ..buildsource.toolchain_bindings import (
    BindingsFile,
    BindingsFileError,
    check_profile_bindings_resolve,
    load_bindings_file,
)
from ..buildsource.toolchain_probe import check_profile_toolchain_constraints
from ..classify import is_supported_compare_input
from ..debug_resolver import DebugArtifact, resolve_debug_info
from ..dump_manifest import DumpManifest, load_manifest
from ..dumper_contract import _manifest_declared_includes
from ..dwarf_snapshot import show_data_sources
from ..dwarf_unified import parse_dwarf
from ..elf_metadata import parse_elf_metadata
from ..extract.compiler_driver import (
    resolve_source_frontend_clang_bin as _resolve_source_frontend_clang_bin,
)
from ..extract.declaration_provenance import apply_provenance
from ..extract.dependency_exclusion import dependency_exclusion_scope
from ..extract.dump_manifest_roots import dump_manifest_header_roots
from ..extract.header_text import non_text_header_message
from ..extract.headers.clang.layout_tool import attach_clang_layout
from ..extract.headers.clang.streaming import suppress_streaming_prune
from ..extract.packages import (
    _ELF_MAGIC,
    _ET_DYN,
    PackageExtractor,
    _has_interp_segment,
    _has_shared_object_name,
    _is_elf_shared_object,
    detect_extractor,
    discover_shared_libraries,
    is_package,
    package_component_inventory,
    resolve_debug_info as resolve_package_debug_info,
)
from ..header_conditionals import attach_build_context_for_parsed_headers
from ..header_utils import (
    dedup_paths_preserve_order,
    deferred_token_dirs,
    include_operand_dirs,
    iter_directory_headers,
    resolve_inferred_header_roots,
    split_public_header_inputs,
)
from ..numpy_capi import extract_numpy_capi_surface
from ..python_api import detect_python_api
from ..python_ext import detect_python_extension
from ..storage.header_ast_cache import ast_acquisition_scope, ast_memoize_scope
from ..symvers_metadata import looks_like_symvers
from .dump.dependency_scope import resolve_dependency_scope


def resolve_l4_replay_clang_bin(gcc_path: str | None, gcc_prefix: str | None) -> str:
    """The clang driver an L4 source-ABI replay runs for a dump's
    ``--compiler``/``--compiler-prefix``.

    Replay keeps CL-mode drivers eligible (``exclude_cl_style=False``): it
    re-drives the same binary with ``--driver-mode=cl`` itself, so excluding
    them here would silently fall back to a plain ``clang`` that cannot parse
    the real build context.
    """
    return _resolve_source_frontend_clang_bin(
        gcc_path, gcc_prefix, exclude_cl_style=False
    )


__all__ = [
    "BindingsFile",
    "BindingsFileError",
    "BuildConfig",
    "CollectionAction",
    "CollectionContext",
    "CollectionMode",
    "DEFAULT_REDACTION",
    "DebugArtifact",
    "DumpManifest",
    "ManifestError",
    "PRUNED_HEADER_DIR_SEGMENTS",
    "PackageExtractor",
    "_ELF_MAGIC",
    "_ET_DYN",
    "_autodiscover_compile_db",
    "_canonical_library_key",
    "_compile_db_at",
    "_has_interp_segment",
    "_has_shared_object_name",
    "_is_elf_shared_object",
    "_load_build_evidence",
    "_manifest_declared_includes",
    "_version_sort_key",
    "apply_provenance",
    "ast_memoize_scope",
    "ast_acquisition_scope",
    "attach_build_context_for_parsed_headers",
    "attach_clang_layout",
    "build_inline_coverage",
    "build_match_map",
    "build_source_graph",
    "check_profile_bindings_resolve",
    "check_profile_toolchain_constraints",
    "collection_for_ci_mode",
    "dedup_paths_preserve_order",
    "deferred_token_dirs",
    "detect_binary_format",
    "detect_extractor",
    "detect_python_api",
    "detect_python_extension",
    "discover_build_config",
    "discover_shared_libraries",
    "package_component_inventory",
    "drain_build_dir_cleanups",
    "dump_manifest_header_roots",
    "embed_build_source",
    "exported_symbols_from_snapshot",
    "extract_compiler_record",
    "extract_numpy_capi_surface",
    "fold_archive_graph",
    "fold_semantic_graphs",
    "has_explicit_std",
    "include_operand_dirs",
    "ingest_codeql_call_results",
    "ingest_codeql_extends_results",
    "ingest_inputs_pack",
    "ingest_kythe_entries",
    "is_inputs_pack",
    "is_inputs_pack_dir",
    "is_pack_dir",
    "is_package",
    "is_supported_compare_input",
    "iter_directory_headers",
    "non_text_header_message",
    "load_bindings_file",
    "ConfigOverrideError",
    "load_build_config",
    "load_build_config_with_digest",
    "validate_config_overrides",
    "load_extractor_manifest",
    "load_inputs_manifest",
    "load_inputs_pack_or_raise",
    "load_manifest",
    "load_pack_or_raise",
    "looks_like_symvers",
    "mark_source_edges_extractor_coverage",
    "follow_linker_script",
    "linker_script_note",
    "normalize_binary_input",
    "pack_content_hash",
    "pack_to_ref",
    "parse_dwarf",
    "parse_elf_metadata",
    "purge_external_outputs",
    "any_raw_evidence_input",
    "is_raw_evidence_input",
    "relink_surface_exports",
    "resolve_debug_info",
    "resolve_l4_replay_clang_bin",
    "resolve_dependency_scope",
    "resolve_inferred_header_roots",
    "resolve_linker_script",
    "resolve_linker_script_chain",
    "resolve_package_debug_info",
    "run_external_extractor",
    "collect_preprocessor_facts",
    "find_pattern_facts",
    "seed_includes_and_fold_compile_context",
    "show_data_sources",
    "sniff_build_info_format",
    "split_public_header_inputs",
    "strip_vendor_hash",
    "suppress_streaming_prune",
    "dependency_exclusion_scope",
    "validate_inputs_pack",
]
